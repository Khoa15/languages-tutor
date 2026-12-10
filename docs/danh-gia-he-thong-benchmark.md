# Đánh giá hệ thống Languages Tutor: phương pháp và benchmark tiếng Anh

Trạng thái: ngày 2026-12-10. **Đã chạy đo thật**, bảng điểm ở mục 6 (đo bằng NVIDIA NIM). Số ở mục 1 là số trích từ nguồn đã đọc; số của hệ thống chỉ nằm ở mục 6.

Mục tiêu: chấm điểm 4 phần của hệ thống bằng phương pháp đã được nghiên cứu kiểm chứng, trên dữ liệu tiếng Anh công khai có giấy phép rõ ràng:

1. RAG của Tutor (tìm đúng đoạn tài liệu của user, trả lời trung thực theo tài liệu).
2. Chấm IELTS Writing (Task 1 đã có trong PR #9, Task 2 sau này).
3. Ước lượng trình độ CEFR (placement test, gắn level cho tài liệu và nội dung sinh ra).
4. Chất lượng sư phạm của câu trả lời (sửa lỗi, gợi ý, không đưa đáp án ngay).

---

## 1. Những gì nghiên cứu nói (đã đọc nguồn gốc)

### 1.1 Đánh giá RAG

| Kỹ thuật | Điều rút ra | Nguồn |
|---|---|---|
| Recall@k, MRR, nDCG@10 | Đo retrieval bằng nhãn đoạn đúng, không cần LLM, chạy được trong CI. BEIR dùng 18 bộ dữ liệu công khai để đo retrieval ngoài miền. | Thakur et al., BEIR, arXiv:2104.08663 (NeurIPS 2021 Datasets & Benchmarks) |
| RAGAS | Faithfulness = số mệnh đề của câu trả lời được ngữ cảnh hỗ trợ / tổng mệnh đề. Answer relevance = độ tương đồng giữa câu hỏi gốc và các câu hỏi LLM sinh ngược từ câu trả lời. Context relevance = tỷ lệ câu trong ngữ cảnh thật sự cần. Trên WikiEval (50 trang, 2 người chấm) độ khớp với người: faithfulness 0,95, answer relevance 0,78, context relevance 0,70. | Es et al., arXiv:2309.15217 |
| ARES | Judge tinh chỉnh + **prediction-powered inference (PPI)**: dùng khoảng 150 nhãn người để sửa sai số của judge và cho khoảng tin cậy 95%. Ít hơn 100–150 nhãn thì không phân biệt được các hệ thống. Xếp hạng hệ thống tốt hơn RAGAS (Kendall τ 0,91 và 0,97 trên hệ RAG thật). | Saad-Falcon et al., arXiv:2311.09476 (NAACL 2024) |
| PPI | Nền tảng thống kê của ARES: kết hợp tập nhỏ có nhãn người với nhiều dự đoán của mô hình để ra khoảng tin cậy hợp lệ. | Angelopoulos et al., arXiv:2301.09633 |
| RAGTruth | Khoảng 18.000 câu trả lời RAG thật, gán nhãn ảo giác ở mức câu và mức từ. Dùng để kiểm tra chính judge faithfulness. | Niu et al., arXiv:2401.00396 (ACL 2024) |

### 1.2 LLM-as-a-judge: độ lệch và cách kiểm soát

| Vấn đề | Số liệu | Nguồn |
|---|---|---|
| Thiên vị vị trí, độ dài, tự khen | GPT-4 làm judge khớp với người trên 80% (ngang mức người với người), nhưng có position bias, verbosity bias, self-enhancement bias. Few-shot nâng độ nhất quán khi đảo vị trí từ 65% lên 77,5%. Với bài toán cần suy luận, lỗi chấm giảm từ 70% (mặc định) xuống 30% (chain-of-thought) và 15% (có đáp án tham chiếu). Chấm từng câu (single-answer) khớp người gần bằng so cặp và tránh được thiên vị vị trí. | Zheng et al., arXiv:2306.05685 (NeurIPS 2023) |
| Judge thích chính câu của mình | Mô hình nhận ra văn bản của chính nó và chấm cao hơn; hai hiện tượng đi cùng nhau. ⇒ Judge phải khác họ mô hình với model sinh câu trả lời. | Panickssery et al., arXiv:2404.13076 (NeurIPS 2024) |
| Không ổn định giữa các lần chạy | Kết luận cặp đổi chiều khoảng 13,6% giữa các lần chạy; ICC(2,1) chỉ 0,58–0,77; nhiệt độ 0 giảm nhưng không hết. Khuyến nghị: chạy lặp, đảo vị trí ngẫu nhiên, báo flip rate, κ, ICC. *Lưu ý: nghiên cứu nhỏ (29 câu hỏi, 1 tác giả độc lập), dùng làm tín hiệu cảnh báo, không làm chuẩn.* | Yagubyan, arXiv:2606.13685 |
| Phải kiểm định judge bằng nhãn người | Judge do LLM tạo thừa hưởng lỗi của LLM; tiêu chí chấm thay đổi khi người chấm xem output (criteria drift). Phải chấm tay một tập con để chọn prompt judge khớp người nhất. | Shankar et al., arXiv:2404.12272 (UIST 2024) |

### 1.3 Chấm bài viết (IELTS, essay)

| Điều rút ra | Nguồn |
|---|---|
| IELTS Writing có 4 tiêu chí công khai: Task Achievement (Task 1) / Task Response (Task 2), Coherence & Cohesion, Lexical Resource, Grammatical Range & Accuracy; thang 0–9; bản cập nhật tháng 5/2023. | [IELTS Writing band descriptors](https://ielts.org/cdn/ielts-downloadable-assets/ielts-guidance-and-support/ielts-guides/ielts-writing-band-descriptors.pdf) |
| Chuẩn chấp nhận phổ biến: QWK máy–người ≥ 0,70 (Williamson et al., 2012). Nhưng QWK có điểm yếu (nghịch lý kappa: 99,8% khớp mà QWK chỉ 0,488; phụ thuộc phân bố điểm). Khuyến nghị: báo kèm ma trận nhầm lẫn, tỷ lệ khớp tuyệt đối/lệch 1, linear weighted kappa; đặt ngưỡng trước khi chạy. | Doewes et al., EDM 2023 |
| GPT-4 chấm theo rubric, zero-shot: QWK 0,567 so với người–người 0,734 trên ASAP set 7/8; rubric càng chi tiết thì càng tốt. | arXiv:2407.05733 (Is GPT-4 Alone Sufficient for AES?) |
| LLM zero-shot "đúng thứ tự, sai thang": trên ASAP 2.0, không model mở nào đạt 0,70 (tốt nhất 0,604; người–người 0,745); điểm bị dồn về giữa (97% dự đoán ở mức 2–4). Hiệu chuẩn bằng 25–100 bài có điểm người (hồi quy + cắt ngưỡng theo phân bố) đưa QWK lên 0,716–0,758. *Cảnh báo của tác giả: hiệu chuẩn theo độ dài có thể thưởng bài dài.* | Rangel & Davalos, arXiv:2611.39949 |
| Bộ IELTS Task 2 trên Hugging Face (10.324 bài) được một nhóm nghiên cứu dùng, nhưng điểm theo tiêu chí là **do Gemini-2.5-Pro sinh lại**, không phải giám khảo; nguồn điểm tổng cũng không rõ. ⇒ Không dùng các bộ này làm "điểm vàng". | Nguyen et al., arXiv:2603.06424 |

### 1.4 CEFR và sư phạm

| Điều rút ra | Nguồn |
|---|---|
| CEFR-SP: khoảng 17.000 câu tiếng Anh được chuyên gia giảng dạy gán level A1–C2. | Arase et al., EMNLP 2022, arXiv:2210.11766 |
| UniversalCEFR gom các corpus CEFR công khai về một định dạng; phần tiếng Anh rất lệch về A1–A2 (C2 chỉ 795 mẫu). | Imperial et al., arXiv:2506.01419 |
| Đánh giá tutor AI: 8 chiều (nhận ra lỗi, chỉ đúng chỗ lỗi, không lộ đáp án, gợi hướng, có thể hành động, mạch lạc, giọng điệu, giống người). Judge LLM (Prometheus2, Llama-3.1-8B) **tương quan rất kém, phần lớn âm** với nhãn người ở các chiều sư phạm. ⇒ Chiều sư phạm cần người chấm. | Maurya et al., NAACL 2025, arXiv:2412.09416 |

---

## 2. Phương pháp đã chọn và lý do

**Nguyên tắc chung**

1. **Đo bằng nhãn thật trước, judge sau.** Phần nào đo được không cần LLM (retrieval, QWK so với điểm người, độ chính xác level) thì không dùng judge.
2. **Judge**: ban đầu chọn `meta/muse-ember-1.1` qua Cloudflare AI Gateway, nhưng tài khoản chưa có credit (Cloudflare trả lỗi 402), nên theo yêu cầu của John đã chuyển sang **NVIDIA NIM**: judge chính `nvidia/nemotron-3-ultra-550b-a55b`, judge thứ hai `nvidia/nemotron-3.5-super-vl-120b-a12b` (xem mục 6). Theo Panickssery et al., model sinh câu trả lời của Tutor khi chạy benchmark phải **khác họ** với judge (không dùng model Meta/Muse cho Tutor trong lượt chấm).
3. **Judge chỉ được tin sau khi kiểm định**: chấm tay 150 mẫu (theo ARES), tính độ khớp judge–người (Cohen's κ cho nhãn nhị phân, QWK cho thang điểm). Nếu κ < 0,6 thì sửa prompt judge, không công bố điểm.
4. **Báo khoảng tin cậy, không báo một con số trơn**: dùng PPI (ARES) cho điểm faithfulness/relevance; bootstrap 95% cho recall/MRR/QWK.
5. **Kiểm tra độ ổn định của judge**: nhiệt độ 0, chấm lặp 3 lần mỗi mẫu, báo tỷ lệ đổi kết luận (flip rate) và ICC; mẫu có flip > 1/3 đánh dấu "không chắc".
6. **Kiểm soát thiên vị**: chấm từng câu (single-answer) thay vì so cặp; khi cần so cặp thì đảo vị trí và chỉ tính thắng khi thắng cả hai chiều (Zheng et al.); judge có đáp án/ngữ cảnh tham chiếu.
7. **Đặt ngưỡng trước khi chạy** (Doewes et al.), ghi vào `eval/thresholds.yaml`.

**Theo từng phần**

| Phần | Chỉ số | Ngưỡng đề xuất | Judge? |
|---|---|---|---|
| Retrieval RAG | recall@1/3/5, MRR, nDCG@10, cross-tenant hits | giữ ngưỡng CI hiện tại (recall@5 ≥ 0,9, MRR ≥ 0,75, cross-tenant = 0); thêm nDCG@10 | Không |
| Câu trả lời RAG | faithfulness, answer relevancy, context precision (cách tính RAGAS, đã có trong `quality.py`), tỷ lệ từ chối đúng khi tài liệu không có đáp án | faithfulness ≥ 0,85 với cận dưới CI ≥ 0,80 | Có, sau kiểm định 150 nhãn người |
| Chấm IELTS | QWK, linear weighted kappa, khớp tuyệt đối, khớp ±1 (thang ±0,5 band với IELTS), ma trận nhầm lẫn, độ lệch trung bình | QWK ≥ 0,70 với điểm người; khớp ±1 ≥ 90% | Grader của hệ thống là đối tượng chấm; không cần judge |
| CEFR | accuracy, accuracy ±1 level, QWK theo thứ tự A1<…<C2, F1 từng level | ±1 level ≥ 90%; báo riêng C1/C2 vì ít dữ liệu | Không (so nhãn chuyên gia) |
| Sư phạm | 8 chiều MRBench, nhãn Có/Không/Một phần | báo cáo mô tả, chưa đặt ngưỡng | **Người chấm** (judge chỉ để tham khảo vì Maurya et al. cho thấy judge tương quan kém) |

---

## 3. Danh sách benchmark tiếng Anh

Chỉ liệt kê dữ liệu có giấy phép công khai rõ. Cột "Dùng được ở đâu" phân biệt dùng nội bộ để đo (không phân phối lại) với dùng trong sản phẩm.

| Tên | Link | Giấy phép | Kích thước | Đo gì | Dùng được ở đâu |
|---|---|---|---|---|---|
| **ELLIPSE** | [zenodo 11217937](https://zenodo.org/records/11217937) | CC BY 4.0 | ~6.500 bài của người học tiếng Anh, 2 người chấm; điểm tổng + 6 tiêu chí (cohesion, syntax, vocabulary, phraseology, grammar, conventions) | Grader bài viết: các tiêu chí gần với CC, LR, GRA của IELTS (proxy, không phải IELTS) | Đo và cả sản phẩm (ghi nguồn) |
| **ASAP 2.0** | [Kaggle lburleigh/asap-2-0](https://www.kaggle.com/datasets/lburleigh/asap-2-0) | CC BY 4.0 | ~24.000 bài nghị luận, điểm tổng 1–6 | Chấm holistic kiểu Task 2; so sánh với kết quả Rangel & Davalos | Đo và sản phẩm |
| **CEFR-SP (en)** | [HF UniversalCEFR/cefr_sp_en](https://huggingface.co/datasets/UniversalCEFR/cefr_sp_en) | CC BY-NC-SA 4.0 | ~17k câu (bản HF 10k) | Ước lượng level câu; kiểm tra nội dung Tutor sinh ra có đúng level yêu cầu | Chỉ đo nội bộ (phi thương mại) |
| **OneStopEnglish** | [HF iastate/onestop_english](https://huggingface.co/datasets/iastate/onestop_english) | CC BY-SA 4.0 | 567 văn bản, 3 mức (sơ/trung/cao cấp) cùng nội dung | Xếp độ khó tài liệu; làm kho tài liệu cho golden RAG | Đo và sản phẩm (share-alike) |
| **CLEAR corpus** | [github scrosseye/CLEAR-Corpus](https://github.com/scrosseye/CLEAR-Corpus) | Bài báo CC BY 4.0; đoạn văn trộn giấy phép (3.194 public domain, 1.253 CC) | 4.724 đoạn, điểm dễ đọc từ ~111.000 phán đoán của giáo viên | Độ khó tài liệu; lấy phần public domain làm kho tài liệu RAG | Chỉ dùng phần public domain/CC tương thích |
| **CEFR-ASAG** | [github anaistack/cefr-asag-corpus](https://github.com/anaistack/cefr-asag-corpus) | CC BY-NC-SA 4.0 | 299 câu trả lời ngắn có nhãn CEFR của 3 giám khảo | Placement test (5 câu, trả lời ngắn) | Chỉ đo nội bộ |
| **CEFR-J Vocabulary Profile + Octanove C1/C2** | [github openlanguageprofiles/olp-en-cefrj](https://github.com/openlanguageprofiles/olp-en-cefrj) | CEFR-J: miễn phí cả thương mại, phải trích dẫn; Octanove: CC BY-SA 4.0 | danh sách từ A1–C2 | Đo tỷ lệ từ vượt level trong nội dung sinh ra | Đo và sản phẩm |
| **SQuAD 2.0** | [HF rajpurkar/squad_v2](https://huggingface.co/datasets/rajpurkar/squad_v2) | CC BY-SA 4.0 | 130k train / 11,9k validation, có câu hỏi **không có đáp án** | Lấy mẫu nhỏ để đo Tutor có từ chối đúng khi tài liệu không chứa đáp án | Đo và sản phẩm |
| **BEIR** | [arXiv 2104.08663](https://arxiv.org/abs/2104.08663) | theo từng bộ con | 18 bộ | Kiểm tra embedding retrieval ngoài miền (chọn bộ con có giấy phép mở) | Đo |
| **RAGTruth** | [arXiv 2401.00396](https://arxiv.org/abs/2401.00396) | cần kiểm tra repo trước khi tải | ~18k câu trả lời RAG có nhãn ảo giác | Kiểm định judge faithfulness (judge có bắt được ảo giác đã gán nhãn không) | Đo, sau khi xác nhận giấy phép |
| **MRBench** | [github kaushal0494/UnifyingAITutorEvaluation](https://github.com/kaushal0494/UnifyingAITutorEvaluation) | chưa thấy giấy phép dữ liệu, cần kiểm tra repo | 192 hội thoại, 1.596 câu trả lời (môn toán) | Dùng **bộ tiêu chí 8 chiều** cho hội thoại tiếng Anh của mình; dữ liệu toán chỉ để tham khảo | Chỉ lấy taxonomy |

**Không tải, hoặc chỉ tải khi John đăng ký và đồng ý điều khoản:**

| Tên | Lý do |
|---|---|
| Write & Improve Corpus 2024 (5.050 bộ bài, CEFR do giám khảo gán) | Chỉ phi thương mại, cấm phân phối lại (cả GitHub/HF), cấm công bố thống kê/mô hình suy ra khi chưa được Cambridge duyệt, **chỉ được dùng LLM chạy local hoặc API không lưu dữ liệu**. Chưa rõ Cloudflare/Muse Ember có lưu dữ liệu hay không ⇒ không gửi qua muse-ember. |
| Cambridge English Readability Dataset (A2–C2) | Cùng điều khoản như trên. |
| Các bộ "IELTS essays + band" trên Hugging Face (chillies/…, nlpatunt/…) | Không ghi giấy phép, không rõ nguồn điểm; một nghiên cứu xác nhận điểm tiêu chí do Gemini sinh. Không dùng làm điểm vàng. |
| TOEFL11, EFCAMDAT, ICNALE | Cần mua hoặc đăng ký có điều kiện; chưa cần ở giai đoạn MVP. |

**Khoảng trống quan trọng:** không có bộ IELTS Task 1 nào công khai, có giấy phép và có điểm giám khảo. Để đo grader Task 1 đúng nghĩa, cần **tự xây tập vàng**: 100–150 bài Task 1 (học viên thật, có đồng ý) trên các biểu đồ trong `ielts/bank.py`, mỗi bài 2 giáo viên có kinh nghiệm IELTS chấm độc lập theo band descriptors công khai; đo người–người trước để biết trần, rồi mới đo máy–người.

---

## 4. Kế hoạch chấm (theo thứ tự)

| Bước | Việc | Đầu ra | Cần gì |
|---|---|---|---|
| 0 | Mở mạng tới `api.cloudflare.com` (và `huggingface.co` để tải dataset); kiểm tra token; gọi thử `meta/muse-ember-1.1` qua endpoint OpenAI-compatible `https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1/chat/completions` (token cần quyền Account › Workers AI › Read, tài khoản cần có credit cho model bên thứ ba) | Xác nhận model chạy, giá, độ trễ | John duyệt mạng; account id |
| 1 | Retrieval: mở rộng golden set hiện tại (50 câu, 5 tài liệu tự viết) thêm khoảng 150 câu trên OneStopEnglish + phần public domain của CLEAR; thêm nDCG@10; thêm 50 câu SQuAD 2.0 không có đáp án | `eval/reports/rag_eval.json` có CI 95% | Không cần judge |
| 2 | Kiểm định judge: lấy 150 câu trả lời thật của Tutor trên bước 1; John (hoặc 2 người) gán nhãn faithful có/không và relevant 1–5; chạy judge muse-ember 3 lần mỗi mẫu | κ judge–người, flip rate, ICC | 2–3 giờ gán nhãn của người |
| 3 | Chấm câu trả lời RAG bằng judge đã kiểm định + PPI | faithfulness/relevancy kèm khoảng tin cậy | Bước 2 đạt κ ≥ 0,6 |
| 4 | Grader bài viết trên ELLIPSE (lấy mẫu phân tầng 300 bài) và ASAP 2.0 (300 bài): chạy grader của hệ thống, ánh xạ thang, hiệu chuẩn bằng 100 bài tách riêng, đo trên phần còn lại | QWK, LWK, khớp ±1, ma trận nhầm lẫn, trước/sau hiệu chuẩn | Không cần judge |
| 5 | Tập vàng IELTS Task 1 tự xây (mục 3) | QWK theo từng tiêu chí so với trần người–người | 2 giáo viên chấm |
| 6 | CEFR: chạy bộ ước lượng level trên CEFR-SP (mẫu phân tầng, đủ C1/C2) và CEFR-ASAG; đo nội dung Tutor sinh ở mỗi level bằng CEFR-J profile | accuracy, ±1, QWK, tỷ lệ từ vượt level | Không cần judge |
| 7 | Sư phạm: 50 hội thoại (createConversation, createShortQuestion), người chấm theo 8 chiều MRBench; judge muse-ember chấm song song chỉ để đo độ khớp | bảng 8 chiều, κ judge–người | Người chấm |

Chi phí judge: theo [models.sulat.com](https://models.sulat.com/models/cloudflare-ai-gateway-metamuse-ember-11-87e358fa), `meta/muse-ember-1.1` giá khoảng 0,07 USD/1M token vào và 0,35 USD/1M token ra (chưa đối chiếu với trang giá chính thức của Cloudflare). Bước 2–3 với 150–500 mẫu × 3 lần là chi phí rất nhỏ.

---

## 5. Giới hạn và độ tin cậy

- **muse-ember-1.1 chưa được kiểm định làm judge cho tiếng Anh giáo dục.** Mọi điểm judge chỉ có giá trị sau bước 2. Model mới ra (tháng 12/2026), chưa có nghiên cứu độc lập về độ khớp với người.
- **Chưa rõ chính sách lưu dữ liệu** của Cloudflare AI Gateway khi gọi model Meta. Chỉ gửi dữ liệu công khai lên judge; không gửi tài liệu hay bài viết của user thật cho tới khi xác nhận.
- ELLIPSE và ASAP 2.0 là bài của học sinh phổ thông Mỹ, **không phải IELTS**; kết quả trên đó chỉ là proxy cho grader IELTS.
- CEFR-SP lệch về level thấp; C1/C2 ít mẫu nên khoảng tin cậy rộng.
- Golden set hiện tại do chính nhóm viết, dễ quá; recall cao trên đó không chứng minh retrieval tốt trên tài liệu thật của user.
- Các dataset phi thương mại (CEFR-SP, CEFR-ASAG) chỉ dùng để đo nội bộ, không đưa vào dữ liệu sản phẩm.

## 6. Bảng điểm đã đo (2026-12-10, NVIDIA NIM)

Mọi số dưới đây là **đo thật**, chạy lại được bằng `eval/benchmark/` (kết quả thô: `eval/benchmark/results/`). Dạng `0,90 [0,82–0,98]` là giá trị và khoảng tin cậy 95% bootstrap (2.000 lần lấy mẫu lại). `n` là cỡ mẫu.

**Cấu hình đo.** Các model của hệ thống mặc định là `mock`, nên khi đo phải chọn model thật trên NIM (chỉ những model key gọi được; `google/gemma-3-12b-it` có trong danh sách nhưng trả 404 nên bỏ):

| Vai trò trong hệ thống | Model NIM dùng khi đo |
|---|---|
| Embedding (`EMBEDDING_MODEL`) | `nvidia/nemotron-3.5-embed-1b` |
| Model sinh câu trả lời của Tutor | `thinkingmachines/inkling-2-small` (khác họ với judge) |
| `LLM_CHEAP` (gán level tài liệu, chấm placement) | `nvidia/nemotron-3.5-lightning-30b-a3b`; model thứ hai để so: `nvidia/nemotron-3.5-super-vl-120b-a12b` |
| Judge RAGAS | chính `nvidia/nemotron-3-ultra-550b-a55b`, thứ hai `nvidia/nemotron-3.5-super-vl-120b-a12b` |

Prompt dùng nguyên văn từ code: `placement.grade_writing`, `ingest/pipeline.label`, `quality.llm_scores`; chunking dùng đúng `tutor.ingest.chunking.chunk`. Heuristic dự phòng (khi không có LLM) chép nguyên văn `placement.heuristic_writing_level`.

### 6.1 Retrieval (không dùng judge)

Kho tài liệu của một user giả lập: 15 tài liệu (5 tài liệu golden + 10 bài Wikipedia lấy từ SQuAD 2.0), 158 chunk. Tìm kiếm cosine top-k trên embedding.

| Tập câu hỏi | n | recall@1 | recall@3 | recall@5 | MRR@10 | nDCG@10 |
|---|---|---|---|---|---|---|
| Golden hiện có (`eval/golden`) | 50 | 0,90 [0,82–0,98] | 1,00 | 1,00 | 0,947 [0,897–0,990] | 0,960 [0,924–0,993] |
| SQuAD 2.0 (có đáp án) | 150 | 0,873 [0,820–0,927] | 0,973 [0,947–0,993] | 0,980 [0,953–1,00] | 0,923 [0,888–0,954] | 0,916 [0,887–0,941] |

Đạt ngưỡng CI hiện tại (recall@5 ≥ 0,9; MRR ≥ 0,75). Lưu ý: mỗi tài liệu golden chỉ ra 1 chunk nên tập golden dễ; SQuAD khó hơn và vẫn đạt.

### 6.2 Câu trả lời RAG (110 câu: 30 golden, 50 SQuAD có đáp án, 30 SQuAD không có đáp án)

Đo bằng **đáp án vàng** (không cần judge) và bằng **judge RAGAS** (prompt của `quality.llm_scores`).

| Chỉ số | Golden (n=30) | SQuAD có đáp án (n=50) | Không có đáp án (n=30) | Tất cả (n=110) |
|---|---|---|---|---|
| Đúng theo đáp án vàng | 0,767 [0,60–0,90] | 0,70 [0,56–0,82] | 0,467 [0,30–0,667] | 0,655 [0,564–0,736] |
| Tỷ lệ từ chối ("không tìm thấy trong tài liệu") | 0,167 (từ chối sai) | 0,10 (từ chối sai) | 0,467 (từ chối đúng) | 0,218 |
| Token F1 với đáp án SQuAD | | 0,28 [0,21–0,35] | | |
| Faithfulness (judge) | 1,00 (n=25) | 0,972 [0,915–1,00] (n=44) | 0,85 [0,66–1,00] (n=16) | 0,957 [0,908–0,992] (n=85) |
| Answer relevancy (judge) | 1,00 (n=25) | 0,969 [0,916–1,00] | 0,963 [0,894–1,00] | 0,977 [0,947–0,998] |
| Context precision (judge) | 0,811 [0,678–0,933] | 0,795 [0,698–0,881] | 0,484 [0,325–0,637] | 0,714 [0,638–0,785] |

"Đúng": golden = câu trả lời chứa chuỗi `expect`; SQuAD = chứa đáp án vàng hoặc token F1 ≥ 0,5; câu không có đáp án = phải từ chối. Faithfulness và relevancy chỉ tính trên câu không từ chối. Token F1 thấp vì Tutor trả lời cả câu, còn đáp án SQuAD là cụm ngắn.

**Độ tin cậy của judge (đo được, không có nhãn người):**

| Kiểm tra | Kết quả |
|---|---|
| Cùng judge chạy 2 lần (nhiệt độ 0,3 như trong code), n=85 | đổi kết luận "hoàn toàn được hỗ trợ": 0%; chênh trung bình 0,007 |
| Hai judge khác nhau, n=84 | khớp 97,6%, Cohen's κ = 0,738 |
| Faithfulness có phân biệt câu đúng/sai không, n=85 | AUC = 0,565 (0,5 là đoán bừa) |

### 6.3 CEFR (so với nhãn chuyên gia/giám khảo)

| Benchmark | Thành phần hệ thống | Bộ chấm | n | QWK | Khớp tuyệt đối | Khớp ±1 level | Lệch TB (level) |
|---|---|---|---|---|---|---|---|
| CEFR-ASAG (câu trả lời ngắn của người học, 3 giám khảo) | placement `grade_writing` | nemotron-3.5-lightning | 296 | 0,314 [0,228–0,391] | 0,375 | 0,834 | −0,47 |
| | | nemotron-3.5-super | 299 | 0,304 [0,235–0,373] | 0,324 | 0,759 | −0,86 |
| | | heuristic dự phòng | 299 | 0,182 [0,109–0,257] | 0,144 | 0,542 | +0,94 |
| ICLE500 (bài luận người học, CC0; mẫu 200) | placement `grade_writing` | nemotron-3.5-lightning | 195 | 0,182 [0,117–0,252] | 0,313 | 0,749 | −0,96 |
| | | heuristic dự phòng | 200 | 0,019 [−0,021–0,056] | 0,145 | 0,445 | +1,47 |
| ELG-CEFR (văn bản đọc; mẫu phân tầng 225) | `ingest.label` gán level tài liệu | nemotron-3.5-lightning | 216 | 0,670 [0,611–0,722] | 0,333 | 0,856 | +0,18 |

**Sau hiệu chuẩn đơn giản** (cộng một độ lệch học từ 50% mẫu, đo trên 50% còn lại, lặp 200 lần chia ngẫu nhiên; khoảng trong ngoặc là 2,5–97,5% qua các lần chia):

| Benchmark / bộ chấm | QWK | Khớp tuyệt đối | Khớp ±1 |
|---|---|---|---|
| CEFR-ASAG / lightning | 0,301 [0,225–0,382] | 0,348 | 0,818 |
| CEFR-ASAG / super | 0,422 [0,345–0,504] | 0,376 | 0,886 |
| ICLE500 / lightning | 0,318 [0,209–0,409] | 0,421 | 0,932 |
| ELG-CEFR / lightning | 0,668 [0,615–0,714] | 0,332 | 0,855 |

### 6.4 Kết luận từ số đo

1. **Retrieval tốt** trên kho nhỏ (recall@5 ≥ 0,98, MRR ≥ 0,92). Chưa đo kho lớn (hàng trăm tài liệu/user).
2. **Điểm yếu lớn nhất của RAG là không biết từ chối**: với câu hỏi tài liệu không có đáp án, Tutor chỉ từ chối 46,7%; còn lại trả lời bằng thông tin lân cận. Ngược lại, với câu golden có đáp án thì 16,7% bị từ chối sai.
3. **Faithfulness kiểu RAGAS không đủ để chấm chất lượng**: judge ổn định (0% đổi kết luận, κ 0,74 giữa hai judge) nhưng gần như luôn cho 1,0, và gần như không phân biệt câu đúng/sai (AUC 0,565). Câu trả lời "lạc đề nhưng bám tài liệu" vẫn được 1,0. ⇒ Phải thêm chỉ số từ chối đúng và đáp án vàng vào bảng chất lượng, không chỉ hiển thị faithfulness cho user.
4. **Chấm level bài viết (placement) chưa đạt**: QWK 0,18–0,31, xa ngưỡng 0,70; LLM chấm thấp hơn giám khảo khoảng 0,5–1 level. Hiệu chuẩn đơn giản nâng lên 0,32–0,42 và khớp ±1 lên 82–93%, vẫn chưa đạt. Heuristic dự phòng gần như không có giá trị (QWK 0,02–0,18).
5. **Gán level tài liệu khá nhất** (QWK 0,67, khớp ±1 86%), gần ngưỡng 0,70.
6. **Chấm IELTS Writing Task 1: chưa có số**, vì không có bộ dữ liệu công khai nào có điểm giám khảo IELTS cho Task 1 (mục 3). ELLIPSE và ASAP 2.0 nằm trên GitHub/Kaggle, môi trường chạy không tải được (GitHub ngoài repo bị chặn, Kaggle cần đăng nhập).

### 6.5 Giới hạn của các số trên

- Đo **thành phần** với prompt và chunker thật, nhưng không chạy toàn bộ stack (không Qdrant/Postgres, không bộ lọc level và điểm cộng topic của `rag.search`, câu trả lời sinh bằng prompt RAG rút gọn chứ không qua agent LangGraph). Model là model NIM được chọn để đo, không phải cấu hình production (chưa chốt).
- **Judge chưa được kiểm định bằng nhãn người** (bước 2 của kế hoạch cần 150 nhãn). Judge chính và judge thứ hai đều thuộc họ NVIDIA, nên κ 0,74 có thể cao hơn thực tế. Judge `mistral-large-4` và model sinh `inkling-2-small` rất chậm trên NIM (25–36 giây/lượt) nên phải đổi judge thứ hai.
- Cỡ mẫu nhỏ: khoảng tin cậy ở nhóm 30 câu rộng khoảng ±0,15–0,2. Phân bố level lệch (CEFR-ASAG chỉ 5 bài C2; ICLE gần như không có A1–A2).
- CEFR-ASAG, ELG-CEFR, CEFR-SP là dữ liệu phi thương mại: chỉ dùng để đo nội bộ.
- `meta/muse-ember-1.1` chưa được dùng: Cloudflare trả 402 "Insufficient unified billing credits".

Chạy lại: xem `eval/benchmark/README.md`.

## Nguồn

- Es et al. Ragas. https://arxiv.org/abs/2309.15217
- Saad-Falcon et al. ARES. https://arxiv.org/abs/2311.09476
- Angelopoulos et al. Prediction-Powered Inference. https://arxiv.org/abs/2301.09633
- Zheng et al. Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena. https://arxiv.org/abs/2306.05685
- Panickssery et al. LLM Evaluators Recognize and Favor Their Own Generations. https://arxiv.org/abs/2404.13076
- Shankar et al. Who Validates the Validators? https://arxiv.org/abs/2404.12272
- Yagubyan. The Coin Flip Judge? https://arxiv.org/abs/2606.13685
- Thakur et al. BEIR. https://arxiv.org/abs/2104.08663
- Niu et al. RAGTruth. https://arxiv.org/abs/2401.00396
- IELTS Writing band descriptors (05/2023). https://ielts.org/cdn/ielts-downloadable-assets/ielts-guidance-and-support/ielts-guides/ielts-writing-band-descriptors.pdf
- Doewes et al. Evaluating QWK as the Standard Performance Metric for AES (EDM 2023). https://educationaldatamining.org/EDM2023/proceedings/2023.EDM-long-papers.9/index.html
- Is GPT-4 Alone Sufficient for AES? https://arxiv.org/abs/2407.05733
- Rangel & Davalos. Close in Order, Off in Scale. https://arxiv.org/abs/2611.39949
- Nguyen et al. From Prompting to Preference Optimization (IELTS Task 2). https://arxiv.org/abs/2603.06424
- Arase et al. CEFR-SP. https://arxiv.org/abs/2210.11766
- Imperial et al. UniversalCEFR. https://arxiv.org/abs/2506.01419
- Maurya et al. Unifying AI Tutor Evaluation (MRBench). https://arxiv.org/abs/2412.09416
- ELLIPSE corpus. https://zenodo.org/records/11217937
- The Learning Agency datasets (ASAP 2.0, PERSUADE). https://the-learning-agency.com/guides-resources/datasets/
- Write & Improve Corpus 2024 (điều khoản). https://researchdatasets.cambridge.org/datasets/write-and-improve-corpus-2024
- Cambridge English Readability Dataset (điều khoản). https://researchdatasets.cambridge.org/cambridge-english-readability-dataset
- CLEAR corpus. https://pmc.ncbi.nlm.nih.gov/articles/PMC10027808
- OneStopEnglish. https://huggingface.co/datasets/iastate/onestop_english
- SQuAD 2.0. https://huggingface.co/datasets/rajpurkar/squad_v2
- CEFR-ASAG. https://github.com/anaistack/cefr-asag-corpus
- Open Language Profiles (CEFR-J). https://github.com/openlanguageprofiles/olp-en-cefrj
