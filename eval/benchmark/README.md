# Benchmark hệ thống (NVIDIA NIM)

Báo cáo và bảng điểm: `docs/danh-gia-he-thong-benchmark.md` (mục 6). Kết quả thô: `results/`.

- `rag_eval.py`: retrieval (recall@k, MRR, nDCG@10) trên golden + SQuAD 2.0, sinh câu trả lời, chấm RAGAS bằng prompt của `quality.llm_scores`, so với đáp án vàng, kiểm tra độ ổn định của judge.
- `cefr_eval.py`: placement `grade_writing` trên CEFR-ASAG và ICLE500, `ingest.label` trên ELG-CEFR, kèm heuristic dự phòng.
- `nim.py`: client NIM có cache trên đĩa (`EVAL_CACHE`), retry và giới hạn song song (`NIM_CONC`).
- `stats.py`: QWK, LWK, khớp tuyệt đối/±1, bootstrap 95%.

## Chạy lại

Dữ liệu (tải vào `EVAL_DATA`, mặc định `/tmp/data`, không commit):

```bash
mkdir -p /tmp/data && cd /tmp/data
for p in cefr_asag_en:cefr_asag.json icle500_en:icle500.json elg_cefr_en:elg-cefr-en.json; do
  curl -sL -o "${p##*:}" "https://huggingface.co/datasets/UniversalCEFR/${p%%:*}/resolve/main/${p##*:}"
done
curl -sL -o squad_v2_val.parquet \
  https://huggingface.co/datasets/rajpurkar/squad_v2/resolve/main/squad_v2/validation-00000-of-00001.parquet
```

Chạy (key chỉ để trong biến môi trường, không ghi vào file):

```bash
pip install httpx pyarrow pandas scikit-learn charset-normalizer pyyaml
export NIM_KEY=...   # NVIDIA API key
python eval/benchmark/rag_eval.py
python eval/benchmark/cefr_eval.py nvidia/nemotron-3.5-lightning-30b-a3b,nvidia/nemotron-3.5-super-vl-120b-a12b
```

Giấy phép dữ liệu: CEFR-ASAG, ELG-CEFR (CC BY-NC-SA / CC BY-NC) chỉ dùng để đo nội bộ; ICLE500 CC0; SQuAD 2.0 CC BY-SA 4.0. `results/rag_rows.json` chứa câu hỏi SQuAD (CC BY-SA 4.0) và câu trả lời do model sinh.
