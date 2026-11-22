# KIRA: Định vị lại và thiết kế lại cho production

> Trạng thái: **Đề xuất** · Ngày: 2026-11-22 · Nhánh khảo sát: `refactor/restructure` (commit `8839d79`)

## 0. Tóm tắt

KIRA đang cố làm bốn sản phẩm cùng lúc: hỏi đáp tài liệu upload, kho luật + knowledge graph (Neo4j),
soạn văn bản hành chính và nền tảng đánh giá RAG. Mỗi phần đều có code, nhưng không phần nào được đo
chất lượng, nên không phần nào "ra hồn". Phần quan trọng nhất là xử lý tài liệu người dùng upload lên,
và đó lại là phần yếu nhất: tài liệu bị dàn phẳng thành text, mất số trang và mất cấu trúc trước khi chunk.

Đề xuất:

1. **Định vị lại**: KIRA là *trợ lý hỏi đáp tài liệu nội bộ, chạy hoàn toàn on-prem, cho tài liệu tiếng Việt
   (PDF scan và PDF số / DOCX), mỗi câu trả lời đều trích dẫn tới đúng trang và đúng đoạn*.
2. **Cắt scope**: tắt và tách legal / Neo4j, drafting và chuỗi intent classifier ra khỏi đường chính.
3. **Thay "multi-agent" bằng một workflow RAG tất định** (2 lần gọi LLM, không vòng tự chấm điểm), chỉ thêm
   tính agentic khi eval chứng minh cần.
4. **Viết lại ingestion quanh một mô hình tài liệu có cấu trúc** (block + trang + bbox + heading), chunk theo cấu
   trúc, hybrid search ngay trong Qdrant (bỏ BM25 in-memory).
5. **Eval trước, tính năng sau**: một golden set lấy từ tài liệu thật, có ngưỡng chặn trước khi merge.

---

## 1. Định vị

### 1.1 Câu định vị

> **KIRA** giúp nhân viên cơ quan / doanh nghiệp Việt Nam *tìm và trích dẫn chính xác* thông tin trong kho tài liệu
> nội bộ của họ (công văn scan, quyết định, quy trình, báo cáo), **mà dữ liệu không bao giờ rời khỏi máy chủ của tổ chức**.

### 1.2 Người dùng và công việc cần làm

| Người dùng | Việc cần làm | Định nghĩa "làm tốt" |
|---|---|---|
| Chuyên viên | "Quy định X nằm ở văn bản nào, trang mấy?" | Trả lời đúng, kèm trích dẫn bấm vào là mở đúng trang và tô sáng đúng đoạn |
| Chuyên viên | "Tóm tắt / so sánh các văn bản về chủ đề Y" | Chỉ dùng nội dung trong kho, nói rõ khi không tìm thấy |
| Quản trị viên | Nạp tài liệu, xem tài liệu nào đọc lỗi | Biết trang nào OCR kém, xử lý lại được từng tài liệu |

### 1.3 Ràng buộc đã chốt

- **On-prem bắt buộc**: LLM, embedding, reranker và OCR đều tự host. Không có API ngoài trên đường xử lý dữ liệu.
- **Tài liệu**: PDF scan tiếng Việt (con dấu, chữ ký, chất lượng scan không đều) cùng với PDF số và DOCX.
- **Quy mô**: demo ổn định, một tổ chức, vài user, vài trăm đến vài nghìn tài liệu, một máy chủ GPU.

### 1.4 Ngoài phạm vi (non-goals)

- Kho văn bản pháp luật quốc gia, hiệu lực theo thời gian, knowledge graph pháp lý.
- Soạn văn bản hành chính (Nghị định 30).
- Multi-tenant SaaS, billing, quota.
- Swarm "multi-agent" tự lập kế hoạch.

Những phần này bị **xóa hẳn** (xem §5). Code cũ chỉ còn nằm trong git tag `pre-rebuild`; nếu sau này cần, chúng
được viết lại như một module riêng khi lõi đã đạt chất lượng đo được, chứ không khôi phục nguyên trạng.

---

## 2. Chẩn đoán hiện trạng

### 2.1 "Multi-agent" thực chất là một workflow cố định nhiều tầng

Luồng hiện tại ([chat/graph.py](../backend/kira/chat/graph.py) → [chat/rag/graph.py](../backend/kira/chat/rag/graph.py)):

```text
classify (keyword -> cached LLM [-> legal keywords])
  -> dispatch: conversational | rag | drafting | legal_qa
     rag: orchestrator -> retrieval -> generation -> quality --(điểm thấp)--> generation (regenerate)
```

Vấn đề:

| # | Vấn đề | Bằng chứng | Hậu quả |
|---|---|---|---|
| A1 | Các "Agent" không tự quyết định gì: đường đi cố định, tức là workflow chứ không phải agent | `OrchestratorAgent`, `RetrievalAgent`, `GenerationAgent`, `QualityAgent` trong `chat/rag/nodes/` | Gánh độ phức tạp của agent (state 781 dòng, cờ bật tắt cho từng agent) nhưng không được lợi ích nào của agent |
| A2 | Một câu hỏi có thể tốn 4–6 lần gọi LLM: classify (khi keyword miss), generate, critique, grounding, cộng thêm một vòng regenerate + critique + grounding | `quality.py`: `_llm_structured_critique`, `_llm_grounding_score`; `graph.py`: cạnh `quality -> generation` | Trên GPU on-prem, độ trễ và thông lượng tăng gấp 2–3 lần. LLM tự chấm LLM cùng model chỉ là tín hiệu yếu |
| A3 | Stream câu trả lời tạm, rồi có thể **thay toàn bộ** bằng `content_replace` | `chat/sse.py:203-227, 336-345` | Người dùng thấy câu trả lời bị đổi giữa chừng; hợp đồng SSE phức tạp, khó test |
| A4 | Cờ cấu hình chưa có code đằng sau | `use_llm_expansion` (TODO ở `nodes/retrieval.py:300`), `enable_adaptive_routing`, `enable_flow_control`, `max_pipeline_iterations` | Cấu hình gây hiểu lầm; số tổ hợp cần test bùng nổ |
| A5 | Rerank hai lần khi `reranking_mode=llm`: một lần ở `retrieval/search`, một lần trong `RetrievalAgent._llm_reranking` | `nodes/retrieval.py:490-540` | Logic trùng lặp, tốn thêm một lần gọi LLM |
| A6 | Định tuyến intent bằng keyword: các từ "điều", "về" đẩy câu hỏi sang legal | Comment trong `deps.get_classifier` | Định tuyến sai thì handler sai, và lỗi không nhìn thấy được |

### 2.2 Xử lý tài liệu upload: mất cấu trúc ngay từ bước đầu

Pipeline ([documents/processing/pipeline.py](../backend/kira/documents/processing/pipeline.py)):
`extract -> clean -> chunk -> embed -> Qdrant`, trong đó mọi extractor trả về **một chuỗi text**.

| # | Vấn đề | Bằng chứng | Hậu quả |
|---|---|---|---|
| D1 | Đầu ra extract là text phẳng; heading, bảng và thứ tự đọc chỉ còn lại dưới dạng ký tự | `ExtractionResult.text`, `clean_document(text)` | Không chunk theo cấu trúc được; bảng bị cắt giữa hàng |
| D2 | Nhánh Docling làm **mất toàn bộ số trang** | `extraction/pdf_docling.py`: `page_texts=[(0, text)]` | Trích dẫn không trỏ được tới trang, mà trích dẫn đúng trang lại là giá trị cốt lõi |
| D3 | Có 4 chiến lược PDF (`progressive`, `vlm`, `docling`, `pymupdf`), mỗi cái có nhánh fallback và quality gate riêng | `extractor.py`, `pdf_vlm.py` (504 dòng) | Không biết chiến lược nào tốt hơn vì không có số đo; bảo trì 4 đường |
| D4 | `legal_chunking_enabled=True` là mặc định: mọi tài liệu đều bị thử cắt theo Chương / Điều trước | `config.py:278`, `chunker.py` | Báo cáo hay quy trình có chữ "Điều" bị chunk sai kiểu |
| D5 | Văn bản OCR của người dùng bị **ghi ra đĩa** ở `REPO_ROOT/data/output/<id>.txt` mỗi khi dùng OCR | `pipeline.py` (bước "Export OCR text for inspection") | Rò rỉ dữ liệu nội bộ, không bị xóa khi xóa tài liệu; trái với cam kết on-prem / bảo mật |
| D6 | Không lưu kết quả trung gian (bản parse có cấu trúc) | Chỉ có file gốc trong MinIO và chunk trong DB / Qdrant | Đổi cách chunk hoặc đổi embedding là phải OCR lại từ đầu |
| D7 | Code sync chạy trong thread và gọi `asyncio.run()` bên trong | `_process_sync` | Khó hủy, khó timeout từng bước, khó retry từng bước |

### 2.3 Retrieval

| # | Vấn đề | Bằng chứng | Hậu quả |
|---|---|---|---|
| R1 | BM25 là index **in-memory theo từng user, trong từng process**, rebuild từ Postgres khi cần | `retrieval/bm25.py` (`BM25IndexManager`) | Mỗi worker hay replica giữ một bản riêng; tốn RAM; lần truy vấn đầu sau khi restart bị chậm |
| R2 | Dense ở Qdrant, sparse ở Python, fusion ở Python | `hybrid_search.py` | Qdrant ≥ 1.10 đã có sẵn sparse vector (modifier IDF) và fusion RRF phía server |

### 2.4 Scope và vận hành

| # | Vấn đề | Bằng chứng |
|---|---|---|
| S1 | Legal (≈25 file, scraper, Neo4j, temporal) và drafting nằm trên đường chat chính | `deps.get_chat_use_case`, `legal/` |
| S2 | Mặc định không on-prem: `embedding_provider=AIVN` là API embedding bên ngoài | `config.py:154` |
| S3 | Không có số đo baseline nào cho tài liệu upload; golden set hiện có chỉ dành cho legal | `docs/evaluation/legal-golden-dataset.md` |
| S4 | Tài liệu đã lỗi thời và tự nhận "Production-ready": `project-overview.md` vẫn mô tả `modules/`, `shared/`, DI container | `docs/project-overview.md`, `docs/project-roadmap.md` |

**Kết luận**: thiết kế module ở mức code (feature-first, router là lá, `deps.py`) đã ổn sau đợt restructure.
Vấn đề nằm ở **kiến trúc sản phẩm và kiến trúc AI**: quá nhiều đường đi, không có mô hình tài liệu, không có số đo.

---

## 3. Các hệ thống AI tốt hiện nay được thiết kế thế nào

Tổng hợp từ các nguồn ở §9. Đây là những điểm các nguồn này **đồng thuận**:

1. **Bắt đầu bằng giải pháp đơn giản nhất; workflow trước, agent sau.** Anthropic phân biệt *workflow* (LLM và tool
   đi theo đường code định sẵn) với *agent* (LLM tự điều hướng), và khuyên chỉ tăng độ phức tạp khi đo được lợi ích.
   OpenAI cũng khuyên tận dụng tối đa *một* agent trước khi tách ra nhiều agent.
2. **Multi-agent đắt và chỉ hợp với một số bài toán.** Hệ thống research multi-agent của Anthropic tốt hơn rõ rệt
   với câu hỏi *rộng, song song hóa được*, nhưng tốn khoảng 3–10 lần token. Nhiều đội đã mất hàng tháng xây
   multi-agent rồi mới thấy chỉ cần prompt tốt hơn cho một agent là đạt kết quả tương đương.
3. **Chia sẻ context quan trọng hơn chia agent.** Cognition: các agent con không thấy được quyết định ngầm của nhau
   nên sinh ra kết quả mâu thuẫn. Kiểu multi-agent hiệu quả là để agent con chỉ *đọc / tìm kiếm*, còn việc *ghi /
   quyết định* đi qua một luồng duy nhất.
4. **Với RAG, phần lớn lỗi bắt nguồn từ khâu parse.** Parser hiểu layout, chunk theo cấu trúc (heading, bảng,
   parent-child), thêm ngữ cảnh cho chunk (contextual retrieval) và hybrid dense + sparse là các thực hành phổ biến.
   Prompt hay model không sửa được lỗi phát sinh ở khâu parse.
5. **Eval là hạ tầng chứ không phải tính năng.** Mọi thay đổi về chunking, model hay prompt phải được đo trên golden
   set của chính corpus mình. Benchmark của vendor chỉ để tham khảo.

**Áp vào KIRA**: hỏi đáp tài liệu nội bộ là bài toán *sâu và hẹp* (tìm đúng đoạn, trả lời có trích dẫn), không phải
bài toán *rộng, song song*. Vì vậy cấu trúc đúng là **một workflow RAG tất định, đầu tư mạnh vào ingestion**, chứ
không phải thêm agent.

---

## 4. Kiến trúc đề xuất

### 4.1 Tổng thể

```mermaid
flowchart LR
  subgraph Ingestion["Ingestion (Celery, tất định)"]
    U[Upload] --> S[(MinIO: file gốc)]
    S --> P[Parse: Docling + OCR theo trang]
    P --> DM[(DocumentModel JSON<br/>blocks, trang, bbox)]
    DM --> C[Chunk theo cấu trúc<br/>heading path, parent-child]
    C --> E[Embed dense + sparse]
    E --> Q[(Qdrant: dense + sparse)]
    C --> PG[(Postgres: chunks, metadata)]
  end
  subgraph Query["Query (một workflow, 2 lần gọi LLM)"]
    M[Tin nhắn + lịch sử] --> RW[Viết lại câu hỏi<br/>LLM #1, chỉ khi có lịch sử]
    RW --> H[Hybrid search<br/>Qdrant RRF, lọc user_id]
    H --> RR[Rerank: TEI bge-reranker-v2-m3]
    RR --> G[Sinh câu trả lời có <br/>LLM #2, stream]
    G --> V[Kiểm tra trích dẫn tất định]
    V --> OUT[SSE: token + citations trang/bbox]
  end
  Q --> H
  PG --> H
```

### 4.2 Ingestion: phần đáng đầu tư nhất

**Mô hình tài liệu chuẩn (`DocumentModel`)**, lưu thành JSON trong MinIO cạnh file gốc:

```text
DocumentModel
  document_id, source_sha256, parser_version
  pages[]: page_no, width, height, ocr_used, ocr_confidence
  blocks[]: id, page_no, bbox, type (heading|paragraph|table|list|caption|header|footer),
            level, text, table_cells?, reading_order
```

Quy tắc:

1. **Một parser chính: Docling** cho cả PDF số, PDF scan và DOCX. Lấy cấu trúc từ `DoclingDocument`
   (giữ provenance trang và bbox) thay vì `export_to_markdown()`. Bỏ `pdf_progressive`, `pdf_vlm` và `pdf_pymupdf`
   khỏi đường chính; giữ PyMuPDF làm fallback khi Docling lỗi hẳn.
2. **OCR theo trang chứ không theo tài liệu**: trang nào có text layer đạt chất lượng thì dùng luôn; trang không
   có text hoặc chất lượng kém (`quality_checker.py` đã có) thì đưa qua OCR (PaddleOCR tự host, đã có).
   Lưu `ocr_confidence` cho từng trang để admin thấy trang nào đọc kém.
3. **VLM cho trang khó là tùy chọn ở giai đoạn sau**: chỉ bật khi eval cho thấy OCR không đủ, và phải là VLM tự host.
4. **Bỏ header / footer, số trang, con dấu** theo `type` của block thay vì dùng regex trên text.
5. **Không ghi text của người dùng ra đĩa local** (sửa D5). Bản debug, nếu cần, nằm trong `DocumentModel`
   ở MinIO và bị xóa cùng tài liệu.

**Chunking theo cấu trúc**:

- Ranh giới chunk là ranh giới block / section; không bao giờ cắt giữa bảng hay giữa hàng.
- Mỗi chunk mang `heading_path` (ví dụ "Quy chế chi tiêu > Chương II > Điều 5"), `page_start`, `page_end`
  và `block_ids`, dùng để tô sáng.
- **Parent-child**: tìm kiếm trên chunk nhỏ (khoảng 200–400 token), đưa vào LLM section cha (tối đa khoảng
  1.500 token) để đủ ngữ cảnh.
- Chunk kiểu legal (Chương / Điều) không còn là mặc định. Nó trở thành một *heuristic nhận heading*: dòng
  "Điều N." được coi là heading, áp dụng chung cho mọi tài liệu.
- Contextual prefix (tiêu đề tài liệu + heading path) được ghép vào chunk trước khi embed, không cần gọi LLM.
  Contextual retrieval bằng LLM để giai đoạn sau, và chỉ bật nếu eval có lợi.

**Lưu trữ và khả năng xử lý lại**: `parse` và `chunk + embed` là hai task Celery tách biệt. Đổi chiến lược chunk
hay đổi model embedding thì chỉ cần chạy lại bước sau từ `DocumentModel`, không phải OCR lại.

### 4.3 Retrieval

- **Hybrid ngay trong Qdrant**: collection có hai named vector, `dense` (bge-m3, 1024 chiều) và `sparse`
  (BM25 dùng tokenizer tiếng Việt PyVi đang có, modifier `idf`). Truy vấn bằng Query API với hai `prefetch` và
  `fusion: rrf`, lọc `user_id` (sau này là `org_id`, `acl`) ở phía server.
- Xóa `BM25IndexManager` in-memory và fusion bằng Python (sửa R1, R2).
- Rerank bằng TEI `bge-reranker-v2-m3` (đã có, đã là mặc định). Xóa nhánh rerank bằng LLM.

### 4.4 Đường hỏi đáp: một workflow, không có "agent"

```text
1. (nếu có lịch sử hội thoại) viết lại câu hỏi thành câu độc lập    LLM #1, ngắn, không stream
2. hybrid search (top 40) -> rerank (top 8) -> mở rộng sang section cha
3. nếu điểm rerank cao nhất < ngưỡng: trả "Không tìm thấy trong tài liệu", không gọi LLM
4. sinh câu trả lời, bắt buộc gắn [n] cho mỗi ý                      LLM #2, stream
5. kiểm tra tất định: mỗi [n] phải trỏ tới một nguồn đã đưa vào; bỏ [n] lạ;
   gắn (document, page, bbox) cho từng citation; ghi log tỉ lệ câu không có trích dẫn
```

- **Bỏ chuỗi intent classifier.** Câu chào hỏi xã giao do prompt sinh câu trả lời xử lý ("nếu câu hỏi không cần tài
  liệu thì trả lời ngắn"). Câu hỏi ngoài phạm vi được bước 3 chặn. Phải đo được nhu cầu thì mới thêm router.
- **Bỏ QualityAgent và vòng regenerate**: không còn `content_replace` giữa chừng (sửa A2, A3). Chất lượng được
  đảm bảo bằng retrieval tốt, prompt chặt, bước kiểm tra trích dẫn tất định và eval offline.
- LangGraph không còn cần thiết cho một chuỗi 5 bước tuyến tính. Dùng async Python thuần, dễ test và dễ stream.
  Chỉ đưa LangGraph trở lại nếu sang giai đoạn agentic.

**Khi nào mới thêm tính agentic** (cần cả hai điều kiện):

1. Eval cho thấy lớp câu hỏi multi-hop hoặc so sánh nhiều tài liệu chiếm hơn 15% và workflow trả lời sai.
2. Khi đó chuyển sang **một agent duy nhất có tool** (`search_documents`, `open_section`, `list_documents`), với
   giới hạn số bước và ngân sách token. Nếu cần song song thì dùng agent con *chỉ đọc*, một luồng tổng hợp
   (đúng kiểu multi-agent mà Cognition và Anthropic báo là hiệu quả). Không dùng swarm.

### 4.5 Stack model on-prem (một máy GPU)

| Vai trò | Đề xuất | Ghi chú |
|---|---|---|
| LLM | Model instruct mã nguồn mở đa ngôn ngữ, chạy qua **vLLM** (OpenAI-compatible, đã có provider `openai_compatible`) | Chọn kích thước theo VRAM; chốt bằng eval tiếng Việt, không theo leaderboard |
| Embedding | `BAAI/bge-m3` qua **TEI** | Đổi mặc định khỏi `AIVN` (sửa S2) |
| Reranker | `BAAI/bge-reranker-v2-m3` qua TEI | Đã có |
| OCR | PaddleOCR tự host (đã có) | Đo CER trên mẫu scan thật |
| Parser | Docling (chạy local) | Đã có |

Ràng buộc kỹ thuật: khi `APP_ENV=production`, kiểm tra cấu hình lúc khởi động và **từ chối chạy** nếu bất kỳ
provider nào trỏ ra host ngoài danh sách cho phép.

### 4.6 Vận hành ở mức "demo ổn định"

- Một `docker compose` profile `onprem`: postgres, qdrant, minio, redis, backend, worker, tei-embed, tei-rerank,
  vllm, ocr, frontend. **Không có Neo4j.**
- Task Celery idempotent (khóa theo `document_id + stage`), timeout và retry riêng cho từng stage, nút "xử lý lại"
  cho admin.
- Health check sẵn sàng (readiness) chặn upload khi embedding, OCR hoặc vLLM đang down, thay vì để lỗi xuất hiện
  lúc xử lý.
- Trace mỗi request (đã có `core/request_trace`): ghi số token, độ trễ từng bước, các chunk đã dùng. Lưu nội bộ,
  không gửi ra ngoài.
- Backup Postgres và MinIO; Qdrant có thể dựng lại từ `DocumentModel` + chunk.

### 4.7 Frontend

Giá trị khác biệt nằm ở **trích dẫn kiểm chứng được**: bấm `[n]` là mở PDF viewer đúng trang và tô sáng bbox.
Trang admin hiển thị trạng thái từng tài liệu, các trang OCR có độ tin cậy thấp và nút xử lý lại.

---

## 5. Cắt giảm scope

| Thành phần | Quyết định | Cách làm |
|---|---|---|
Nguyên tắc: **giữ theo danh sách cho phép**. Chỉ những file có tên trong [`docs/rebuild/keep.txt`](rebuild/keep.txt)
được giữ; mọi file khác bị `git rm`. Lịch sử nằm ở tag `pre-rebuild`.

| Thành phần | Quyết định | Thay bằng |
|---|---|---|
| `legal/`, Neo4j, scrapers, `LEGAL_ENABLED` | **Xóa hẳn** | Không có |
| `drafting/`, `AdministrativeDraftingHandler` | **Xóa hẳn** | Không có |
| `admin/`, `pipeline_lab/` (backend + frontend) | **Xóa hẳn** | Trang tài liệu hiển thị trạng thái theo stage và OCR theo trang (§4.7) |
| `chat/intent/`, `chat/handlers/`, `chat/graph.py`, `chat/service.py` | **Xóa hẳn** | Bước 3 ở §4.4 |
| `chat/rag/` (LangGraph, 4 "agent"), vòng regenerate, `content_replace`, `PipelineTrace` | **Xóa hẳn** | `chat/answer.py` + kiểm tra trích dẫn tất định |
| `retrieval/` (BM25 in-memory, fusion Python, rerank LLM) | **Xóa hẳn** | `search/` dùng Qdrant hybrid + rerank TEI |
| `pdf_progressive`, `pdf_vlm`, `pptx`, `image_ocr`, `chunking/legal.py` | **Xóa hẳn** | `documents/ingestion/` dùng Docling, PyMuPDF làm fallback |
| Provider LLM GLM, Gemini, Anthropic; embedding AIVN, Ollama | **Xóa hẳn** | Một client OpenAI-compatible cho vLLM; embedding TEI |
| `evaluation/` (DeepEval, legal dataset, router) | **Xóa hẳn** | `evaluation/` mới, chỉ có CLI (§6) |
| `backend/scripts/`, `docs/` cũ | **Xóa hẳn** | Viết lại khi cần |
| Cờ cấu hình chưa có code đằng sau (A4) | **Xóa hẳn** | Mỗi cờ còn lại phải có test |

Ước tính: số file được track giảm từ 497 xuống 193 trước khi viết phần mới; số lần gọi LLM cho mỗi câu hỏi giảm
từ 4–6 xuống 1–2.

---

## 6. Eval trước, tính năng sau

**Golden set v1** (làm *trước* mọi thay đổi ở §4, để có baseline):

- 30–50 tài liệu thật, đã ẩn danh nếu cần: khoảng 50% scan, 50% PDF số / DOCX, trong đó có tài liệu nhiều bảng.
- 100–150 câu hỏi: tra cứu một đoạn, câu hỏi về bảng, câu hỏi cần 2 đoạn, câu hỏi **không có đáp án**,
  câu hỏi tiếp nối trong hội thoại.
- Mỗi câu ghi `document_id`, `page` và đoạn chứa đáp án.

**Chỉ số và ngưỡng mục tiêu cho demo** (chốt lại sau khi có baseline):

| Tầng | Chỉ số | Mục tiêu |
|---|---|---|
| Parse / OCR | CER trên 20 trang scan có đáp án gõ tay | ≤ 5% |
| Parse | Tỉ lệ bảng giữ nguyên cấu trúc hàng / cột | ≥ 90% |
| Retrieval | Recall@8 (đoạn đúng nằm trong 8 nguồn đưa vào LLM) | ≥ 90% |
| Trích dẫn | Citation precision (trích dẫn trỏ đúng đoạn chứa ý) | ≥ 90% |
| Trả lời | Đúng hoặc đúng một phần (chấm tay + LLM-judge tự host) | ≥ 85% |
| Không có đáp án | Tỉ lệ trả lời "không tìm thấy" đúng | ≥ 90% |
| Vận hành | Độ trễ tới token đầu tiên, p95 | ≤ 3 s |

Chạy bằng `make eval-docs` trên máy dev. Mọi PR đụng tới ingestion, retrieval hay prompt phải đính kèm bảng so
sánh với baseline.

---

## 7. Lộ trình

| Giai đoạn | Nội dung | Tiêu chí xong |
|---|---|---|
| **0. Dọn và đo** (1 tuần) | Sửa D5 (bỏ ghi OCR ra đĩa); tắt legal, drafting và Neo4j mặc định; mặc định embedding on-prem; dựng golden set v1; chạy baseline với code hiện tại | Có bảng baseline; compose mặc định không còn Neo4j và không gọi API ngoài |
| **1. Query path đơn giản** (1 tuần) | Workflow 5 bước §4.4; xóa intent chain, quality loop và `content_replace`; cập nhật SSE ở cả hai phía | Eval không tệ hơn baseline; số lần gọi LLM ≤ 2; test SSE xanh |
| **2. Ingestion có cấu trúc** (2–3 tuần) | `DocumentModel`, Docling làm parser chính, OCR theo trang, chunk theo cấu trúc + parent-child, tách task parse / index, lưu trang + bbox | Recall@8 và citation precision tăng so với giai đoạn 1; trích dẫn có trang ở 100% chunk |
| **3. Hybrid trong Qdrant** (1 tuần) | Sparse vector + RRF phía server; xóa BM25 in-memory; script reindex | Eval giữ nguyên hoặc tốt hơn; RAM backend không tăng theo số tài liệu |
| **4. Trải nghiệm trích dẫn và admin** (1–2 tuần) | PDF viewer tô sáng bbox; trang admin hiển thị OCR confidence và nút xử lý lại; kiểm tra cấu hình production | Kịch bản demo chạy hết mà không cần can thiệp tay |
| **5. (Có điều kiện) Agentic** | Chỉ khi thỏa §4.4 "Khi nào mới thêm tính agentic" | Eval lớp multi-hop tăng mà các lớp khác không giảm |

---

## 8. Rủi ro và câu hỏi mở

- **GPU**: vLLM + TEI (2 model) + OCR + Docling trên cùng một máy có thể vượt VRAM. Cần chốt cấu hình phần cứng để
  chọn kích thước LLM và chạy OCR / Docling theo batch ở worker riêng.
- **Docling với chữ Việt scan**: chất lượng phụ thuộc engine OCR bên dưới. Phải đo CER ở giai đoạn 0 trước khi bỏ
  các extractor khác.
- **Phân quyền**: hiện chỉ cách ly theo `user_id`. Tài liệu nội bộ thường được chia sẻ theo phòng ban; nếu cần thì
  thêm `org_id` / `acl` vào payload Qdrant ngay ở giai đoạn 3, vì thêm sau sẽ phải reindex.
- **Dữ liệu cho golden set**: cần tài liệu thật, hoặc tài liệu tương tự đã ẩn danh, từ đơn vị mục tiêu.

---

## 9. Nguồn tham khảo

- Anthropic: [Building effective agents](https://www.anthropic.com/research/building-effective-agents) (workflow
  và agent, bắt đầu từ giải pháp đơn giản nhất)
- Anthropic: [How we built our multi-agent research system](https://www.anthropic.com/engineering/multi-agent-research-system)
  (orchestrator-worker, hợp với câu hỏi rộng, chi phí token cao)
- Claude blog: [Building multi-agent systems: when and how to use them](https://www.claude.com/blog/building-multi-agent-systems-when-and-how-to-use-them)
  (3–10 lần token; nhiều trường hợp một agent với prompt tốt là đủ)
- Cognition: [Don't Build Multi-Agents](https://cognition.ai/blog/dont-build-multi-agents) và
  [Multi-Agents: What's Actually Working](https://cognition.ai/blog/multi-agents-working) (chia sẻ context;
  agent con chỉ đọc, việc ghi đi qua một luồng)
- LangChain: [How and when to build multi-agent systems](https://blog.langchain.com/how-and-when-to-build-multi-agent-systems)
  (hệ thống chủ yếu "đọc" dễ hơn hệ thống "ghi")
- OpenAI: [A practical guide to building agents](https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf)
  (tận dụng tối đa một agent trước khi tách)
- AWS Builder Center: [Why your enterprise RAG pipeline is failing before the first query runs](https://builder.aws.com/content/3JAl6LFaAnz37GjPzoQyns3guvu/why-your-enterprise-rag-pipeline-is-failing-before-the-first-query-runs)
  (lỗi parse và layout)
- Unstructured: [RAG pipeline challenges: from data ingestion to retrieval](https://unstructured.io/insights/rag-pipeline-challenges-from-data-ingestion-to-retrieval)
  (chunk theo cấu trúc tài liệu)
- Anthropic: Contextual Retrieval (2024), kỹ thuật thêm ngữ cảnh cho chunk trước khi embed
- Tài liệu Qdrant: hybrid queries (Query API, `prefetch` + `fusion: rrf`, sparse vector với modifier `idf`)

> Ghi chú: các con số từ blog hay vendor (ví dụ mức cải thiện nhờ chunk theo layout) chỉ để định hướng.
> Số liệu dùng để ra quyết định cho KIRA phải lấy từ golden set ở §6.
