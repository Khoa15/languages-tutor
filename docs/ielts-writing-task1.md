# Đặc tả: IELTS Writing Task 1 (biểu đồ)

User story: learner có mục tiêu IELTS muốn AI Tutor ra đề Task 1 có biểu đồ đúng format IELTS và chấm bài theo đúng tiêu chí, trên chính biểu đồ đó.

## Tool của Tutor agent (LangGraph)

| Tool | Khi nào Tutor chọn | Kết quả |
|---|---|---|
| `createIeltsTask1(chart_type, topic?, stacked?, level?)` | Learner luyện IELTS (mục tiêu có chữ "IELTS" hoặc tự yêu cầu) và muốn luyện Writing Task 1 / mô tả biểu đồ | Thẻ `ielts_task1` trong khung chat: đề + biểu đồ + ô viết bài. Là tool tương tác: kết thúc lượt |
| `assessIeltsTask1(essay, task_id?)` | Learner dán bài Task 1 vào chat | Chấm trên biểu đồ mới nhất của phiên chat (hoặc `task_id`), hiện lại thẻ kèm điểm; Tutor giải thích ngắn |

`user_id`, `session_id` lấy từ graph state (InjectedState), LLM không điền được. Task 2 không cần biểu đồ nên Tutor vẫn tự ra đề và chấm (Task Response thay cho Task Achievement).

Loại biểu đồ: `line`, `bar` (nhóm, hoặc `stacked`), `pie` (1 đến 3 hình tròn, cộng đủ 100%), `table`, `mixed` (cột + đường **cùng một trục y**, không dùng hai trục), `process` (sơ đồ quy trình), `map` (hai bản đồ trước/sau).

## Đề bài (đúng format IELTS Academic)

```
The graph below shows <description>.

Summarise the information by selecting and reporting the main features, and make comparisons where relevant.

Write at least 150 words.
```

Danh từ mở đầu theo loại: `The graph` (line), `The bar chart`, `The pie chart(s)`, `The table`, `The chart` (mixed), `The diagram` (process), `The maps`. Thời gian gợi ý 20 phút.

## Chart spec (JSON, v1)

Backend sinh và lưu spec; frontend chỉ vẽ spec; chấm bài dùng đúng spec đó. Trường chính: `chart_type, title, description, unit, x_label, y_label, categories, series[{name, values, mark}], stacked, table{columns, rows[{label, values}]}, stages[{label, detail}], cyclic, maps[{label, features[{name, kind, x, y, w, h}]}], note`. Kiểm tra bằng Pydantic (`tutor/services/ielts/charts.py`): đủ một giá trị cho mỗi category, pie cộng 100%, mixed phải có cả cột và đường, cột không âm, process 4 đến 14 bước, map ít nhất 2 bản.

Nguồn dữ liệu: model rẻ (`LLM_CHEAP`) sinh spec theo chủ đề; spec sai schema thì dùng bộ đề có sẵn (`bank.py`, số liệu sinh ngẫu nhiên có xu hướng, đỉnh và so sánh rõ). Biểu đồ ghi "Số liệu giả lập để luyện tập".

## Chấm bài

- 4 tiêu chí công khai của Task 1: Task Achievement, Coherence and Cohesion, Lexical Resource, Grammatical Range and Accuracy; band từng tiêu chí là số nguyên 0 đến 9, band chung là trung bình làm tròn kiểu IELTS (.25 lên .5, .75 lên band kế).
- Model chấm (`LLM_TUTOR`) nhận: đề, **số liệu chính xác của biểu đồ**, các đặc điểm chính tính bằng code (xu hướng đầu/cuối, đỉnh, cao nhất/thấp nhất, thay đổi lớn nhất, bước quy trình, công trình thêm/bớt trên bản đồ), số từ, bài viết trong thẻ `<essay>` (dữ liệu, không phải lệnh).
- Luật kiểm bằng code luôn áp dụng: dưới 150 từ thì Task Achievement tối đa 5 (dưới 100: 4, dưới 50: 2); số liệu trong bài không có trong biểu đồ bị liệt kê.
- Không có khóa AI hoặc AI trả sai định dạng: chấm ước lượng bằng quy tắc (overview, độ phủ đặc điểm chính, độ khớp số liệu, từ nối, số đoạn, từ vựng mô tả xu hướng, câu phức), tối đa band 8, ghi rõ trên thẻ.

## API

- `GET /api/v1/ielts/task1/{id}`: thẻ + bài nộp gần nhất.
- `POST /api/v1/ielts/task1/{id}/submissions` `{essay}` (20 từ đến 6000 ký tự, 10 lần/phút): chấm, lưu, ghi sự kiện vào transcript và vào state của Tutor để Tutor nhận xét tiếp.

## Dữ liệu và cô lập

Bảng `ielts_task1_tasks` (spec, đề, `session_id`) và `ielts_task1_submissions` (bài, điểm, nhận xét), migration `0008`, RLS theo `user_id`; id của người khác trả 404. Mỗi lần chấm ghi progress event `writing_assessed` qua outbox gửi Planner.
