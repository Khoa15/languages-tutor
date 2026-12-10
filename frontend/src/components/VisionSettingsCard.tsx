import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { api, post, put } from '../lib/api'
import type { VisionSettings } from '../lib/types'
import { Button, Card, ErrorText, Field, Input, Select } from './ui'

type Form = {
  enabled: boolean
  provider: VisionSettings['provider']
  model: string
  local_endpoint: string
  api_key: string
  cloud_consent: boolean
}

type TestResult = { ok: boolean; status: string; latency_ms?: number; sample?: string }

const TEST_STATUS: Record<string, string> = {
  disabled: 'Đang tắt đọc ảnh.',
  no_consent: 'Chưa đồng ý gửi ảnh lên dịch vụ cloud.',
  no_key: 'Thiếu API key.',
  not_configured: 'Máy chủ chưa cấu hình endpoint local.',
  unavailable: 'Không kết nối được model (model chưa chạy, sai tên model hoặc sai key).',
  error: 'Model trả lời lỗi, thử lại hoặc chọn model khác.',
}

// Which Vision LLM reads charts, tables and scanned pages in the learner's documents.
// Local is the default: images never leave the server. Cloud needs an explicit consent tick.
export function VisionSettingsCard() {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['vision'], queryFn: () => api<VisionSettings>('/me/vision-settings') })
  const [form, setForm] = useState<Form | null>(null)
  const [test, setTest] = useState<TestResult | null>(null)

  useEffect(() => {
    if (q.data)
      setForm({
        enabled: q.data.enabled,
        provider: q.data.provider,
        model: q.data.model ?? '',
        local_endpoint: q.data.local_endpoint ?? '',
        api_key: '',
        cloud_consent: q.data.cloud_consent,
      })
  }, [q.data])

  const local = form?.provider === 'local'
  const models = useQuery({
    queryKey: ['vision-local-models', form?.local_endpoint],
    queryFn: () =>
      api<{ available: boolean; models: string[] }>(
        `/me/vision-settings/local-models?endpoint=${encodeURIComponent(form?.local_endpoint ?? '')}`,
      ),
    enabled: !!form && local && form.enabled,
    staleTime: 60_000,
  })

  const save = useMutation({
    mutationFn: (f: Form) =>
      put<VisionSettings>('/me/vision-settings', {
        ...f,
        model: f.model.trim() || null,
        local_endpoint: f.local_endpoint || null,
        api_key: f.api_key ? f.api_key : null, // empty: keep the saved key
      }),
    onSuccess: (v) => {
      qc.setQueryData(['vision'], v)
      setTest(null)
    },
  })
  const removeKey = useMutation({
    mutationFn: () => put<VisionSettings>('/me/vision-settings', { ...form!, api_key: '', model: form!.model || null }),
    onSuccess: (v) => qc.setQueryData(['vision'], v),
  })
  const runTest = useMutation({
    mutationFn: () => post<TestResult>('/me/vision-settings/test'),
    onSuccess: setTest,
  })

  if (!q.data || !form) return null
  const provider = q.data.options.providers.find((p) => p.id === form.provider)!
  const cloud = provider.cloud
  const dirty =
    form.enabled !== q.data.enabled ||
    form.provider !== q.data.provider ||
    (form.model || null) !== q.data.model ||
    (form.local_endpoint || null) !== q.data.local_endpoint ||
    form.cloud_consent !== q.data.cloud_consent ||
    form.api_key !== ''

  return (
    <Card title="Đọc ảnh trong tài liệu (Vision)">
      <p className="mb-4 text-sm text-slate-600">
        Biểu đồ, bảng và trang scan trong PDF/DOCX được một Vision LLM mô tả thành chữ để Tutor tìm và trích dẫn
        (ghi “[Mô tả ảnh, trang X]”). Mặc định dùng model <b>local</b> trên máy chủ: ảnh không rời máy chủ. Đổi
        cài đặt chỉ áp dụng cho tài liệu tải lên sau, hoặc bấm “Đọc lại ảnh” ở bảng chất lượng.
      </p>
      <label className="mb-4 flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={form.enabled}
          onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
        />
        Đọc ảnh trong tài liệu
      </label>
      {form.enabled && (
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Nơi chạy model">
            <Select
              value={form.provider}
              onChange={(e) =>
                setForm({ ...form, provider: e.target.value as Form['provider'], model: '', api_key: '' })
              }
            >
              {q.data.options.providers.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.cloud ? `Cloud: ${p.label}` : p.label}
                </option>
              ))}
            </Select>
          </Field>
          {local && q.data.options.local_endpoints.length > 1 && (
            <Field label="Endpoint local" hint="Danh sách do người cài máy chủ cấu hình (VISION_LOCAL_ENDPOINTS).">
              <Select value={form.local_endpoint} onChange={(e) => setForm({ ...form, local_endpoint: e.target.value })}>
                {q.data.options.local_endpoints.map((ep) => (
                  <option key={ep}>{ep}</option>
                ))}
              </Select>
            </Field>
          )}
          <Field
            label="Model"
            hint={
              local
                ? models.data?.available
                  ? 'Chọn từ các model đang có trên máy chủ local, hoặc gõ tên khác.'
                  : 'Chưa kết nối được model local. Ví dụ: qwen2.5vl:7b, llama3.2-vision.'
                : `Để trống để dùng mặc định: ${provider.default_model}`
            }
          >
            <Input
              list="vision-models"
              placeholder={provider.default_model}
              value={form.model}
              onChange={(e) => setForm({ ...form, model: e.target.value })}
            />
            <datalist id="vision-models">
              {(local ? (models.data?.models ?? []) : [provider.default_model]).map((m) => (
                <option key={m} value={m} />
              ))}
            </datalist>
          </Field>
          {cloud && (
            <Field
              label={`API key ${provider.label}`}
              hint={
                q.data.has_api_key && q.data.provider === form.provider
                  ? `Đã lưu key ${q.data.api_key_hint ?? ''} (mã hoá). Để trống để giữ nguyên.`
                  : provider.server_key
                    ? 'Để trống để dùng key chung của máy chủ.'
                    : 'Key được mã hoá khi lưu và không bao giờ hiển thị lại.'
              }
            >
              <Input
                type="password"
                autoComplete="off"
                value={form.api_key}
                onChange={(e) => setForm({ ...form, api_key: e.target.value })}
              />
            </Field>
          )}
          {cloud && (
            <label className="flex items-start gap-2 rounded-md bg-amber-50 p-3 text-sm text-amber-900 sm:col-span-2">
              <input
                type="checkbox"
                className="mt-1"
                checked={form.cloud_consent}
                onChange={(e) => setForm({ ...form, cloud_consent: e.target.checked })}
              />
              Tôi đồng ý gửi ảnh trong tài liệu của tôi (biểu đồ, bảng, trang scan) tới {provider.label} để mô tả thành
              chữ. Chỉ ảnh được gửi, không gửi tên hay email của tôi.
            </label>
          )}
        </div>
      )}
      <div className="mt-4 flex flex-wrap items-center gap-3">
        <Button onClick={() => save.mutate(form)} disabled={save.isPending || !dirty}>
          Lưu
        </Button>
        {form.enabled && (
          <Button variant="secondary" onClick={() => runTest.mutate()} disabled={runTest.isPending || dirty}>
            {runTest.isPending ? 'Đang kiểm tra…' : 'Kiểm tra kết nối'}
          </Button>
        )}
        {q.data.has_api_key && (
          <Button variant="ghost" onClick={() => removeKey.mutate()} disabled={removeKey.isPending}>
            Xoá API key đã lưu
          </Button>
        )}
        {save.isSuccess && !dirty && <span className="text-sm text-emerald-600">Đã lưu</span>}
        <ErrorText error={save.error ?? removeKey.error ?? runTest.error} />
      </div>
      {test && (
        <p className={`mt-3 text-sm ${test.ok ? 'text-emerald-700' : 'text-rose-600'}`} role="status">
          {test.ok
            ? `Model hoạt động (${((test.latency_ms ?? 0) / 1000).toFixed(1)} giây). Mô tả thử: “${test.sample}”`
            : (TEST_STATUS[test.status] ?? 'Không kiểm tra được.')}
        </p>
      )}
    </Card>
  )
}
