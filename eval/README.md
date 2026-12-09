# Đánh giá RAG (bước 6)

- `golden/docs/*.md`: 5 tài liệu tự viết (phỏng vấn, họp, pitch, du lịch, email).
- `golden/qa.yaml`: 50 câu hỏi. Một kết quả được tính là đúng khi đến từ đúng tài liệu và chứa chuỗi `expect`.
- `thresholds.yaml`: ngưỡng chặn merge trong CI (recall@5, MRR, số hit chéo user phải bằng 0).

Chạy cục bộ (cần Postgres và Qdrant đang chạy):

```bash
cd backend && pytest -m eval -q
```

Kết quả ghi vào `eval/reports/rag_eval.json` (recall@1/3/5, MRR, latency, các câu trượt).
Canary isolation: user B hỏi đủ 50 câu trên kho của user A (có chuỗi canary) và phải nhận 0 kết quả.

Faithfulness (LLM-as-judge) chỉ chạy khi có API key thật; trong CI dùng mock nên chỉ đo retrieval.
