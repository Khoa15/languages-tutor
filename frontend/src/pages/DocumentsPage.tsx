import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { Link } from 'react-router'
import { QualityPanel } from '../components/QualityPanel'
import { Button, Card, ErrorText, Field, Input, Select } from '../components/ui'
import { API_BASE, api, del, patch, post } from '../lib/api'
import { LEVELS, type DocumentItem, type KnowledgeItem, type Level } from '../lib/types'
import { uploadFile, validateFile } from '../lib/upload'

const STATUS_LABEL: Record<DocumentItem['status'], string> = {
  uploading: 'Đang tải lên',
  uploaded: 'Chờ xử lý',
  processing: 'Đang xử lý',
  ready: 'Sẵn sàng',
  failed: 'Lỗi',
  deleting: 'Đang xoá',
}
const STAGE_LABEL: Record<string, string> = {
  queued: 'trong hàng đợi',
  validating: 'kiểm tra file',
  extracting: 'đọc nội dung',
  reading_images: 'đọc ảnh bằng Vision',
  embedding: 'lập chỉ mục',
}
const KIND_LABEL: Record<KnowledgeItem['kind'], string> = {
  style: 'Phong cách dạy',
  role: 'Vai trò của tutor',
  rule: 'Quy tắc',
}

function formatSize(n: number) {
  if (n < 1024) return `${n} B`
  if (n < 1024 ** 2) return `${(n / 1024).toFixed(0)} KB`
  return `${(n / 1024 ** 2).toFixed(1)} MB`
}

interface Pending {
  name: string
  pct: number
  error?: string
}

export function DocumentsPage() {
  const qc = useQueryClient()
  const docs = useQuery({
    queryKey: ['documents'],
    queryFn: () => api<{ documents: DocumentItem[] }>('/me/documents').then((r) => r.documents),
    // Status changes arrive via /events; poll slowly as a fallback while something is in flight.
    refetchInterval: (q) =>
      q.state.data?.some((d) => ['uploaded', 'processing'].includes(d.status)) ? 5000 : false,
  })
  const [pending, setPending] = useState<Pending[]>([])
  const fileInput = useRef<HTMLInputElement>(null)
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['documents'] })
    qc.invalidateQueries({ queryKey: ['documents-quality'] })
  }

  async function onFiles(files: FileList | null) {
    if (!files) return
    for (const file of Array.from(files)) {
      const problem = validateFile(file)
      if (problem) {
        setPending((p) => [...p, { name: file.name, pct: 0, error: problem }])
        continue
      }
      setPending((p) => [...p, { name: file.name, pct: 0 }])
      const set = (patchP: Partial<Pending>) =>
        setPending((p) => p.map((x) => (x.name === file.name ? { ...x, ...patchP } : x)))
      try {
        await uploadFile(file, (pct) => set({ pct }))
        setPending((p) => p.filter((x) => x.name !== file.name))
        refresh()
      } catch (e) {
        set({ error: `${e instanceof Error ? e.message : 'Tải lên thất bại'} (chọn lại file để tiếp tục)` })
      }
    }
    if (fileInput.current) fileInput.current.value = ''
  }

  return (
    <section className="mx-auto max-w-4xl space-y-6 p-6">
      <header>
        <h1 className="text-2xl font-semibold">Tài liệu của bạn</h1>
        <p className="mt-1 text-sm text-slate-500">
          Tutor chỉ dùng tài liệu và ngữ cảnh của riêng bạn. PDF, DOCX, TXT, MD, tối đa 500 MB mỗi file.
        </p>
      </header>

      <QualityPanel />

      <Card
        title="Tải tài liệu lên"
        actions={
          <Button onClick={() => fileInput.current?.click()} aria-label="Chọn file để tải lên">
            Chọn file
          </Button>
        }
      >
        <input
          ref={fileInput}
          type="file"
          multiple
          accept=".pdf,.docx,.txt,.md"
          className="hidden"
          onChange={(e) => onFiles(e.target.files)}
          data-testid="file-input"
        />
        <div
          className="rounded-md border-2 border-dashed border-slate-300 p-6 text-center text-sm text-slate-500"
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault()
            onFiles(e.dataTransfer.files)
          }}
        >
          Kéo thả file vào đây. Nếu mạng bị ngắt, chọn lại cùng file để tải tiếp phần còn thiếu.
        </div>
        {pending.length > 0 && (
          <ul className="mt-4 space-y-2">
            {pending.map((p) => (
              <li key={p.name} className="text-sm">
                <div className="flex justify-between">
                  <span className="truncate">{p.name}</span>
                  <span>{p.error ? '' : `${p.pct}%`}</span>
                </div>
                {p.error ? (
                  <p className="text-rose-600">{p.error}</p>
                ) : (
                  <div className="mt-1 h-1.5 rounded bg-slate-100">
                    <div className="h-1.5 rounded bg-indigo-500" style={{ width: `${p.pct}%` }} />
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </Card>

      <TextDocument onCreated={refresh} />

      <Card title="Danh sách tài liệu">
        {docs.isLoading && <p className="text-sm text-slate-500">Đang tải…</p>}
        <ErrorText error={docs.error} />
        {docs.data?.length === 0 && <p className="text-sm text-slate-500">Bạn chưa có tài liệu nào.</p>}
        <ul className="divide-y divide-slate-100">
          {docs.data?.map((d) => <DocumentRow key={d.id} doc={d} onChange={refresh} />)}
        </ul>
      </Card>

      <KnowledgePanel />
    </section>
  )
}

function DocumentRow({ doc, onChange }: { doc: DocumentItem; onChange: () => void }) {
  const update = useMutation({
    mutationFn: (body: Partial<DocumentItem>) => patch(`/me/documents/${doc.id}`, body),
    onSuccess: onChange,
  })
  const remove = useMutation({ mutationFn: () => del(`/me/documents/${doc.id}`), onSuccess: onChange })
  const retry = useMutation({ mutationFn: () => post(`/me/documents/${doc.id}/retry`), onSuccess: onChange })
  const busy = ['uploaded', 'processing'].includes(doc.status)
  return (
    <li className="py-3">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <p className="truncate font-medium">{doc.title}</p>
          <p className="text-xs text-slate-500">
            {doc.filename} · {formatSize(doc.size_bytes)} · {STATUS_LABEL[doc.status]}
            {busy && doc.stage ? ` (${STAGE_LABEL[doc.stage] ?? doc.stage}, ${doc.progress}%)` : ''}
            {doc.status === 'ready' ? ` · ${doc.chunk_count} đoạn` : ''}
          </p>
          {doc.status === 'failed' && (
            <p className="text-xs text-rose-600">
              {doc.error_code === 'images_not_read' ? (
                <>
                  File không có chữ chọn được và chưa đọc được ảnh. Bật hoặc kiểm tra mục{' '}
                  <Link to="/profile" className="underline">
                    Đọc ảnh trong tài liệu
                  </Link>{' '}
                  ở trang Hồ sơ rồi bấm Thử lại.
                </>
              ) : (
                doc.error_message
              )}
            </p>
          )}
          {doc.topics.length > 0 && (
            <p className="mt-1 flex flex-wrap gap-1">
              {doc.topics.map((t) => (
                <span key={t} className="rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-600">
                  {t}
                </span>
              ))}
            </p>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-2">
          {doc.status === 'failed' && (
            <Button variant="secondary" onClick={() => retry.mutate()} disabled={retry.isPending}>
              Thử lại
            </Button>
          )}
          {doc.status === 'ready' && (
            <a
              className="text-sm text-indigo-600 hover:underline"
              href={`${API_BASE}/me/documents/${doc.id}/download`}
              download
            >
              Tải về
            </a>
          )}
          <Button
            variant="ghost"
            onClick={() => confirm(`Xoá “${doc.title}”?`) && remove.mutate()}
            disabled={remove.isPending}
          >
            Xoá
          </Button>
        </div>
      </div>
      {doc.status === 'ready' && (
        <div className="mt-2 flex flex-wrap items-center gap-4 text-sm">
          <label className="flex items-center gap-1.5">
            <input
              type="checkbox"
              checked={doc.tutor_enabled}
              onChange={(e) => update.mutate({ tutor_enabled: e.target.checked })}
            />
            Tutor được dùng
          </label>
          <label className="flex items-center gap-1.5">
            <input
              type="checkbox"
              checked={doc.required}
              onChange={(e) => update.mutate({ required: e.target.checked })}
            />
            Bắt buộc học
          </label>
          <label className="flex items-center gap-1.5">
            Trình độ
            <select
              className="rounded border border-slate-300 px-1 py-0.5"
              value={doc.level ?? ''}
              onChange={(e) => update.mutate({ level: (e.target.value || null) as Level | null })}
            >
              <option value="">Tự động</option>
              {LEVELS.map((l) => (
                <option key={l}>{l}</option>
              ))}
            </select>
          </label>
        </div>
      )}
      <ErrorText error={update.error ?? remove.error ?? retry.error} />
    </li>
  )
}

function TextDocument({ onCreated }: { onCreated: () => void }) {
  const [open, setOpen] = useState(false)
  const [title, setTitle] = useState('')
  const [content, setContent] = useState('')
  const create = useMutation({
    mutationFn: () => post('/me/documents/text', { title, content }),
    onSuccess: () => {
      setTitle('')
      setContent('')
      setOpen(false)
      onCreated()
    },
  })
  return (
    <Card
      title="Gõ hoặc dán văn bản"
      actions={
        <Button variant="secondary" onClick={() => setOpen((o) => !o)}>
          {open ? 'Đóng' : 'Viết mới'}
        </Button>
      }
    >
      {open ? (
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault()
            create.mutate()
          }}
        >
          <Field label="Tiêu đề">
            <Input value={title} onChange={(e) => setTitle(e.target.value)} required maxLength={200} />
          </Field>
          <Field label="Nội dung" hint="Ví dụ: mô tả công việc, ghi chú cuộc họp, bài thuyết trình.">
            <textarea
              className="h-48 w-full rounded-md border border-slate-300 p-2 text-sm"
              value={content}
              onChange={(e) => setContent(e.target.value)}
              required
              maxLength={200000}
            />
          </Field>
          <ErrorText error={create.error} />
          <Button type="submit" disabled={create.isPending || !title.trim() || !content.trim()}>
            Lưu tài liệu
          </Button>
        </form>
      ) : (
        <p className="text-sm text-slate-500">Lưu một đoạn văn bản như một tài liệu để Tutor dùng khi dạy.</p>
      )}
    </Card>
  )
}

function KnowledgePanel() {
  const qc = useQueryClient()
  const list = useQuery({
    queryKey: ['knowledge'],
    queryFn: () => api<{ knowledge: KnowledgeItem[] }>('/me/knowledge').then((r) => r.knowledge),
  })
  const [form, setForm] = useState({ kind: 'style' as KnowledgeItem['kind'], title: '', content: '' })
  const refresh = () => qc.invalidateQueries({ queryKey: ['knowledge'] })
  const create = useMutation({
    mutationFn: () => post('/me/knowledge', form),
    onSuccess: () => {
      setForm({ ...form, title: '', content: '' })
      refresh()
    },
  })
  const toggle = useMutation({
    mutationFn: (k: KnowledgeItem) => patch(`/me/knowledge/${k.id}`, { enabled: !k.enabled }),
    onSuccess: refresh,
  })
  const remove = useMutation({ mutationFn: (id: string) => del(`/me/knowledge/${id}`), onSuccess: refresh })
  return (
    <Card title="Ngữ cảnh kiến thức">
      <p className="mb-3 text-sm text-slate-500">
        Cho Tutor biết bạn muốn được dạy thế nào: phong cách, vai trò, quy tắc. Đây là dữ liệu tham khảo, không thay
        đổi quy tắc an toàn của Tutor.
      </p>
      <ul className="mb-4 divide-y divide-slate-100">
        {list.data?.map((k) => (
          <li key={k.id} className="flex items-start justify-between gap-3 py-2 text-sm">
            <div>
              <p className="font-medium">
                {k.title} <span className="text-xs text-slate-500">({KIND_LABEL[k.kind]})</span>
              </p>
              <p className="text-slate-600">{k.content}</p>
            </div>
            <div className="flex shrink-0 items-center gap-2">
              <label className="flex items-center gap-1">
                <input type="checkbox" checked={k.enabled} onChange={() => toggle.mutate(k)} />
                Bật
              </label>
              <Button variant="ghost" onClick={() => remove.mutate(k.id)}>
                Xoá
              </Button>
            </div>
          </li>
        ))}
      </ul>
      <form
        className="grid gap-3 sm:grid-cols-[10rem_1fr]"
        onSubmit={(e) => {
          e.preventDefault()
          create.mutate()
        }}
      >
        <Select value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value as KnowledgeItem['kind'] })}>
          {Object.entries(KIND_LABEL).map(([v, l]) => (
            <option key={v} value={v}>
              {l}
            </option>
          ))}
        </Select>
        <Input
          placeholder="Tiêu đề, ví dụ: Sửa lỗi nghiêm khắc"
          value={form.title}
          onChange={(e) => setForm({ ...form, title: e.target.value })}
          maxLength={120}
          required
        />
        <textarea
          className="h-20 rounded-md border border-slate-300 p-2 text-sm sm:col-span-2"
          placeholder="Nội dung, ví dụ: Hãy sửa mọi lỗi ngữ pháp của tôi và giải thích ngắn gọn."
          value={form.content}
          onChange={(e) => setForm({ ...form, content: e.target.value })}
          maxLength={2000}
          required
        />
        <ErrorText error={create.error ?? toggle.error ?? remove.error} />
        <Button type="submit" disabled={create.isPending} className="sm:col-span-2 sm:justify-self-start">
          Thêm ngữ cảnh
        </Button>
      </form>
    </Card>
  )
}
