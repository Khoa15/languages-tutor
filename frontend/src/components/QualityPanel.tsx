import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, post } from "../lib/api";
import type {
  DocumentQuality,
  QualityGrade,
  QualitySummary,
} from "../lib/types";
import { Card } from "./ui";

// Plain-language versions of the RAGAS-style metrics, so learners know what each number means.
const METRICS = {
  retrieval: {
    label: "Tìm đúng nội dung",
    help: "Hệ thống tự đặt câu hỏi từ chính tài liệu của bạn, rồi kiểm tra Tutor có tìm ra đúng đoạn chứa câu trả lời không.",
  },
  faithfulness: {
    label: "Bám sát tài liệu",
    help: "Trong các câu trả lời có dùng tài liệu, bao nhiêu phần nội dung thật sự có trong tài liệu (không bịa thêm).",
  },
  answer_relevancy: {
    label: "Đúng trọng tâm",
    help: "Câu trả lời có đi thẳng vào câu bạn hỏi không.",
  },
  context_precision: {
    label: "Đoạn trích hữu ích",
    help: "Những đoạn Tutor lấy ra từ tài liệu có thật sự giúp trả lời không, đoạn hữu ích xếp trước thì điểm cao.",
  },
} as const;

const GRADE: Record<
  QualityGrade,
  { label: string; icon: string; cls: string }
> = {
  good: {
    label: "Tốt",
    icon: "✓",
    cls: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  },
  fair: {
    label: "Khá",
    icon: "!",
    cls: "bg-amber-50 text-amber-800 ring-amber-200",
  },
  poor: {
    label: "Cần xem lại",
    icon: "✕",
    cls: "bg-rose-50 text-rose-800 ring-rose-200",
  },
  unknown: {
    label: "Chưa đo",
    icon: "·",
    cls: "bg-slate-50 text-slate-600 ring-slate-200",
  },
};

const WARNINGS: Record<DocumentQuality["warnings"][number], string> = {
  scan_suspected:
    "File có vẻ là PDF scan (ít chữ chọn được). Tutor có thể bỏ sót nội dung; nên tải bản có chữ hoặc dán văn bản.",
  empty_pages: "Nhiều trang không đọc được chữ (ảnh, biểu đồ).",
  little_text: "Tài liệu có rất ít chữ nên Tutor ít thông tin để dùng.",
  images_not_read:
    "Chưa đọc được ảnh (biểu đồ, bảng, trang scan) vì không kết nối được model Vision. Kiểm tra model trong Hồ sơ rồi bấm “Đọc lại ảnh”.",
  images_vision_off:
    "Ảnh trong tài liệu chưa được đọc vì tính năng đọc ảnh đang tắt hoặc chưa đồng ý dùng cloud (Hồ sơ → Đọc ảnh trong tài liệu).",
  images_failed: "Một số ảnh model Vision không mô tả được, Tutor sẽ không dùng nội dung của chúng.",
  images_over_limit: "Tài liệu có hơn 50 ảnh, chỉ 50 ảnh đầu tiên được đọc.",
};

const VISION_PROVIDER: Record<string, string> = {
  local: "model local",
  openrouter: "OpenRouter",
  openai: "OpenAI",
  nim: "NVIDIA NIM",
  mock: "mock",
};

function imageSummary(s: DocumentQuality["stats"]): string | null {
  if (!s.images_found) return null;
  const parts = [`${s.images_described ?? 0}/${s.images_kept ?? 0} ảnh đã đọc`];
  if (s.images_failed) parts.push(`${s.images_failed} lỗi`);
  if (s.images_not_read) parts.push(`${s.images_not_read} chưa đọc`);
  const skipped = (s.images_small ?? 0) + (s.images_duplicate ?? 0);
  if (skipped) parts.push(`${skipped} bỏ qua (nhỏ/trùng)`);
  if (s.images_over_limit) parts.push(`${s.images_over_limit} vượt giới hạn`);
  if (s.vision_provider)
    parts.push(`bằng ${VISION_PROVIDER[s.vision_provider] ?? s.vision_provider}${s.vision_model ? ` (${s.vision_model})` : ""}`);
  return parts.join(" · ");
}

const pct = (v: number | null | undefined) =>
  v === null || v === undefined ? "–" : `${Math.round(v * 100)}%`;

function gradeOf(v: number | null): QualityGrade {
  if (v === null) return "unknown";
  return v >= 0.8 ? "good" : v >= 0.5 ? "fair" : "poor";
}

function GradeBadge({ grade }: { grade: QualityGrade }) {
  const g = GRADE[grade];
  return (
    <span
      className={`inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ring-1 ${g.cls}`}
    >
      <span aria-hidden="true">{g.icon}</span>
      {g.label}
    </span>
  );
}

function Tile({
  metric,
  value,
  sub,
}: {
  metric: keyof typeof METRICS;
  value: number | null;
  sub: string;
}) {
  const m = METRICS[metric];
  return (
    <div className="rounded-lg border border-slate-200 p-3" title={m.help}>
      <p className="text-xs font-medium text-slate-500">{m.label}</p>
      <p className="mt-1 text-2xl font-semibold tabular-nums text-slate-900">
        {pct(value)}
      </p>
      <div className="mt-1 flex items-center justify-between gap-2">
        <span className="text-xs text-slate-500">{sub}</span>
        {value !== null && <GradeBadge grade={gradeOf(value)} />}
      </div>
    </div>
  );
}

function Meter({ value, label }: { value: number; label: string }) {
  return (
    <div
      className="h-1.5 w-28 rounded-full bg-slate-100"
      role="meter"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(value * 100)}
      aria-label={label}
    >
      <div
        className="h-1.5 rounded-full bg-indigo-500"
        style={{ width: `${Math.max(4, value * 100)}%` }}
      />
    </div>
  );
}

function DocRow({ d }: { d: DocumentQuality }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const rerun = useMutation({
    mutationFn: () => post(`/me/documents/${d.document_id}/evaluate`),
    onSuccess: () =>
      setTimeout(
        () => qc.invalidateQueries({ queryKey: ["documents-quality"] }),
        2500,
      ),
  });
  const reprocess = useMutation({
    mutationFn: () => post(`/me/documents/${d.document_id}/reprocess`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["documents"] });
      qc.invalidateQueries({ queryKey: ["documents-quality"] });
    },
  });
  const st = d.self_test;
  const images = imageSummary(d.stats);
  const canReread = d.warnings.some((w) => w === "images_not_read" || w === "images_vision_off");
  return (
    <li className="py-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <p className="truncate text-sm font-medium">{d.title}</p>
          <p className="text-xs text-slate-500">
            Được trích dẫn {d.uses_30d} lần (30 ngày)
            {d.answers.count > 0 &&
              ` · bám sát tài liệu ${pct(d.answers.faithfulness)}`}
          </p>
        </div>
        <div className="flex items-center gap-3">
          {st ? (
            <>
              <Meter
                value={st.found / Math.max(1, st.total)}
                label={`Tìm đúng ${st.found} trên ${st.total}`}
              />
              <span className="text-sm tabular-nums text-slate-700">
                Tìm đúng {st.found}/{st.total}
              </span>
              <GradeBadge grade={st.grade} />
            </>
          ) : (
            <span className="text-xs text-slate-500">Đang tự kiểm tra…</span>
          )}
          <button
            className="text-xs text-indigo-600 hover:underline"
            onClick={() => setOpen((o) => !o)}
            aria-expanded={open}
          >
            {open ? "Ẩn" : "Chi tiết"}
          </button>
        </div>
      </div>
      {d.warnings.length > 0 && (
        <ul className="mt-2 space-y-1">
          {d.warnings.map((w) => (
            <li key={w} className="flex gap-1.5 text-xs text-amber-800">
              <span aria-hidden="true">⚠</span>
              {WARNINGS[w]}
            </li>
          ))}
          {canReread && (
            <li>
              <button
                className="text-xs text-indigo-600 hover:underline disabled:opacity-50"
                disabled={reprocess.isPending || reprocess.isSuccess}
                onClick={() => reprocess.mutate()}
              >
                {reprocess.isSuccess ? "Đang xử lý lại…" : "Đọc lại ảnh"}
              </button>
            </li>
          )}
        </ul>
      )}
      {open && (
        <div className="mt-3 rounded-md bg-slate-50 p-3 text-xs text-slate-600">
          <p>
            {d.stats.pages ? `${d.stats.pages} trang · ` : ""}
            {d.stats.chars?.toLocaleString("vi-VN") ?? "–"} ký tự ·{" "}
            {d.stats.chunks} đoạn
            {images ? ` · ${images}` : ""}
            {st
              ? ` · MRR ${st.mrr.toFixed(2)} · kiểm tra bằng ${st.method === "llm" ? "AI" : "quy tắc"}`
              : ""}
          </p>
          {st && (
            <table className="mt-2 w-full text-left">
              <caption className="sr-only">Câu hỏi tự kiểm tra</caption>
              <thead>
                <tr className="text-slate-500">
                  <th className="py-1 font-medium">Câu hỏi tự kiểm tra</th>
                  <th className="py-1 text-right font-medium">Kết quả</th>
                </tr>
              </thead>
              <tbody>
                {st.questions.map((q, i) => (
                  <tr key={i} className="border-t border-slate-200">
                    <td className="py-1 pr-3">{q.q}</td>
                    <td className="py-1 text-right whitespace-nowrap">
                      {q.found
                        ? `✓ tìm thấy (hạng ${q.rank})`
                        : "✕ không tìm thấy"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <button
            className="mt-2 text-indigo-600 hover:underline disabled:opacity-50"
            disabled={rerun.isPending}
            onClick={() => rerun.mutate()}
          >
            Kiểm tra lại
          </button>
        </div>
      )}
    </li>
  );
}

export function QualityPanel() {
  const q = useQuery({
    queryKey: ["documents-quality"],
    queryFn: () => api<QualitySummary>("/me/documents/quality"),
    refetchInterval: (s) =>
      s.state.data?.documents.some((d) => d.self_test_pending) ? 4000 : false,
  });
  if (!q.data || q.data.documents.length === 0) return null;
  const o = q.data.overview;
  const rated = o.ratings.up + o.ratings.down;
  return (
    <Card title="Tutor dùng tài liệu của bạn tốt đến đâu">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Tile
          metric="retrieval"
          value={o.retrieval.rate}
          sub={`${o.retrieval.found}/${o.retrieval.total} câu tự kiểm tra`}
        />
        <Tile
          metric="faithfulness"
          value={o.faithfulness}
          sub={`${o.answers_evaluated} câu trả lời được chấm`}
        />
        <Tile
          metric="answer_relevancy"
          value={o.answer_relevancy}
          sub="30 ngày gần đây"
        />
        <Tile
          metric="context_precision"
          value={o.context_precision}
          sub="30 ngày gần đây"
        />
      </div>
      <p className="mt-2 text-xs text-slate-500">
        {rated > 0 &&
          `Bạn đã chấm các câu trả lời dùng tài liệu: 👍 ${o.ratings.up} · 👎 ${o.ratings.down}. `}
        Rê chuột lên từng ô để xem ý nghĩa. Điểm câu trả lời được chấm tự động
        trên một phần câu trả lời có dùng tài liệu (phương pháp kiểu RAGAS), chỉ
        lưu điểm, không lưu nội dung tài liệu.
      </p>
      {q.data.low_answers.length > 0 && (
        <div className="mt-3 rounded-md border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
          <p className="font-medium">
            ⚠ Câu trả lời nên kiểm tra lại (bám tài liệu thấp)
          </p>
          <ul className="mt-1 list-disc pl-4">
            {q.data.low_answers.map((a) => (
              <li key={a.message_id}>
                “{a.question ?? "…"}” · bám sát {pct(a.faithfulness)}
              </li>
            ))}
          </ul>
        </div>
      )}
      <ul className="mt-4 divide-y divide-slate-100">
        {q.data.documents.map((d) => (
          <DocRow key={d.document_id} d={d} />
        ))}
      </ul>
    </Card>
  );
}
