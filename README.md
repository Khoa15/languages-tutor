# Languages Tutor

Web app học tiếng Anh với gia sư AI: chat và nói chuyện realtime với **Tutor**, học theo roadmap do **Planner** lập, và cho Tutor dùng tài liệu riêng của mình. Bản MVP chạy bằng 5 container Docker trên một máy chủ.

Tài liệu thiết kế (nguồn sự thật khi code): Đặc tả hệ thống, Đặc tả AI Agent, Đặc tả luồng dữ liệu, Đặc tả bảo mật (Claude Docs của dự án).

## Kiến trúc

| Container | Vai trò |
|---|---|
| `caddy` | Phục vụ SPA React + Vite, chuyển `/api/*` và WebSocket voice tới tutor-api, TLS tự động, chặn `/internal/*` |
| `tutor-api` | FastAPI: REST, SSE chat, WebSocket voice, Tutor agent (LangGraph), vòng job nền |
| `planner-api` | FastAPI: Planner agent, job lập roadmap, webhook về tutor-api. Chỉ trong mạng nội bộ |
| `postgres` | Hai database `tutor`, `planner`; mỗi database có user owner (migration) và user app (không BYPASSRLS) |
| `qdrant` | Vector: `tutor_chunks` (lọc theo `tenant_id`), `planner_curriculum` |

Không dùng Redis, Kafka: job, outbox, webhook, LISTEN/NOTIFY đều chạy trên Postgres. `tutor-api` chạy **một** tiến trình uvicorn.

```
frontend/   React + Vite + TypeScript + Tailwind + React Router + TanStack Query
backend/    tutor-api (package `tutor`): api / agent / services / repositories
planner/    planner-api (package `planner`)
shared/     lt_shared: schema API nội bộ, ModelGateway, logging
infra/      script khởi tạo Postgres
```

## Tài liệu

- [IELTS Writing Task 1: tool vẽ biểu đồ và chấm bài](docs/ielts-writing-task1.md)

## Chạy bằng Docker

```bash
cp .env.example .env      # đổi mọi giá trị change-me-*
docker compose up -d --build
# mở https://localhost (Caddy tự cấp chứng chỉ nội bộ cho localhost)
```

Không có khóa AI thì mọi model chạy ở chế độ `mock` (câu trả lời giả lập) để thử luồng. Xem `.env.example` để bật OpenRouter, NVIDIA NIM, OpenAI.

## Phát triển

```bash
# Postgres + Qdrant
cp compose.override.yaml.example compose.override.yaml
docker compose up -d postgres qdrant

# Backend
uv venv && source .venv/bin/activate
uv pip install -e shared -e "backend[dev]" -e "planner[dev]"
cd backend && COOKIE_SECURE=false PUBLIC_ORIGIN=http://localhost:5173 uvicorn tutor.main:app --reload

# Frontend (proxy /api tới :8000)
cd frontend && npm install && npm run dev
```

Voice (bước 7): trình duyệt chạy Silero VAD (file model và WASM được `npm run build` chép vào `dist/vad/`).
Vite dev server không cho nạp module từ `public/`, nên để thử voice cục bộ hãy dùng `npm run build && npx vite preview`
(cùng proxy `/api`). Khi chưa có `OPENAI_API_KEY`, STT trả về một câu cố định và TTS phát một âm báo ngắn,
đủ để thử luồng nói, ngắt lời (barge-in) và đo độ trễ. Âm thanh không được lưu.

Đọc ảnh trong tài liệu (Vision LLM): khi ingest, ảnh trong PDF/DOCX (ảnh nhúng; trang PDF gần như không có chữ
thì render cả trang) được lọc (bỏ ảnh < 150 px, trùng theo hash, tối đa 50 ảnh/file) rồi gửi cho Vision LLM mà
mỗi người dùng chọn ở trang Hồ sơ. Mô tả (biểu đồ: tiêu đề, trục, số liệu, nhận xét; bảng; chữ trong trang scan)
được đưa vào chunk với nhãn `[Mô tả ảnh, trang X]` để Tutor tìm và trích dẫn. Mặc định là model **local**
(endpoint tương thích OpenAI: Ollama/vLLM/LM Studio, `VISION_LOCAL_ENDPOINTS`); bật Ollama kèm stack bằng
`docker compose --profile vision up -d`. Cloud (OpenRouter, OpenAI, NVIDIA NIM) chỉ dùng khi người dùng tự chọn
và tick đồng ý; API key riêng của họ được mã hoá AES-GCM (`SETTINGS_ENCRYPTION_KEY`). Model local không chạy thì
tài liệu vẫn xử lý xong phần chữ, bảng chất lượng báo số ảnh chưa đọc và có nút "Đọc lại ảnh".

Test: `ruff check . && (cd backend && pytest) && (cd planner && pytest) && (cd frontend && npm test)`.
Test backend cần Postgres đã chạy `infra/postgres/init.sh` (mật khẩu role mặc định trong test: `tutor_owner`, `tutor_app`, `planner_owner`, `planner_app`) và Qdrant ở `localhost:6333`.
