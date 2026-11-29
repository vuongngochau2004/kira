# KIRA: Định vị lại và thiết kế lại cho production

> Trạng thái: **Đề xuất** · Ngày: 2026-11-22 · Nhánh khảo sát: `refactor/restructure` (commit `8839d79`)
>
> Rebuild đã được merge vào `main`. Xem [kiến trúc hệ thống hiện hành](kira-architecture.md) để theo dõi
> luồng xử lý tài liệu, truy xuất và hỏi đáp đang chạy.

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

- Hiệu lực theo thời gian, knowledge graph pháp lý. (Kho văn bản pháp luật dùng chung, nạp từ vbpl.vn, đã được
  đưa lại vào phạm vi từ 2026-11-29: xem `legal-corpus.md`.)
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
    S --> P[Parse: PyMuPDF + OCR theo trang]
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

> **Đã triển khai ở giai đoạn 2** (`backend/kira/documents/ingestion/`, `documents/ingest.py`). Phần dưới mô tả
> đúng code hiện tại; chỗ nào khác bản đề xuất ban đầu thì có ghi lý do.

**Mô hình tài liệu (`DocumentModel`, `ingestion/model.py`)**, lưu thành JSON trong MinIO ở `<file gốc>.model.json`:

```text
DocumentModel: parser, version, paginated (False với DOCX/TXT)
  pages[]:  number, width, height, ocr_used, ocr_confidence, error
  blocks[]: id, page, kind (heading|paragraph|list_item|table|header|footer), level, text, bbox
```

**Parser (`ingestion/pdf.py`, `office.py`)**:

1. **PyMuPDF + PaddleOCR là parser PDF duy nhất; không dùng Docling.** Lý do: Docling kéo theo torch (khoảng
   2–3 GB) và chưa được đo trên scan tiếng Việt; PaddleOCR tiếng Việt đã được triển khai sẵn và trả về toạ độ từng
   dòng; PyMuPDF đã có bbox, cỡ chữ và `find_tables()`. Chỉ thêm Docling hoặc VLM khi eval cho thấy cần.
2. **Định tuyến theo từng trang**: một trang đi qua OCR khi (a) có ảnh phủ từ 70% diện tích trang trở lên (bản scan,
   kể cả khi máy scan đã nhúng sẵn text layer), hoặc (b) text layer hỏng theo `ingestion/quality.py`. Khảo sát
   33 PDF hành chính thật trong lịch sử repo: **24/33 file không có trang nào có text layer dùng được**, và nhiều
   file "có text" thực ra mang text layer OCR rác từ phần mềm máy scan. OCR là đường chính, không phải dự phòng.
3. **Gom dòng thành block (`ingestion/layout.py`)** dùng chung cho text layer và OCR: ghép mảnh cùng hàng, tách cột
   khi khoảng cách ngang lớn, tách đoạn theo khoảng cách dọc, nhận mục liệt kê.
4. **Heading (`ingestion/headings.py`)**: Phần/Phụ lục, Chương, Mục, Điều, số La Mã + tiêu đề viết hoa; với text layer
   thêm tín hiệu cỡ chữ. Loại quốc hiệu, tiêu ngữ và khối chữ ký (KT./TM./TL., "PHÓ …").
5. **Header/footer và số trang**: block ở 7% trên/dưới trang lặp lại trên ít nhất nửa số trang, hoặc là số trang.
6. **OCR lỗi không làm hỏng cả tài liệu**: trang đó ghi `error`, dùng tạm text layer nếu có.
7. **Không ghi text của người dùng ra đĩa local**; file tạm nằm trong `TemporaryDirectory` và bị xóa ngay.

**Chunking (`ingestion/chunk.py`)**:

- Mỗi heading mở một section; các block trong section được gói vào chunk tối đa `CHUNK_SIZE` (mặc định 400) token
  ước lượng, không cắt giữa block. Chỉ block tự nó vượt ngưỡng mới bị cắt: đoạn văn theo câu, bảng theo hàng và
  lặp lại dòng tiêu đề bảng.
- Chunk đầu của section bắt đầu bằng dòng heading (văn bản hành chính hay viết "Điều 1." liền với câu nội dung).
  Section "Mục"/"Điều" không có thân vẫn thành chunk (ví dụ điều khoản thi hành một dòng).
- Mỗi chunk mang `heading_path`, `section`, `page_start`, `page_end` và `boxes` (trang + bbox để tô sáng).
  `section` cho phép giai đoạn 4 mở rộng sang cả section (parent) khi đưa vào LLM.
- Văn bản để embed = tên tài liệu + heading path + nội dung; không gọi LLM.
- Đếm token bằng ước lượng (từ/âm tiết + dấu câu), bỏ `tiktoken` vì nó tải file encoding từ Internet ở lần đầu.

**Hai task Celery (`documents/tasks.py`)**: `documents.parse` (file gốc → `DocumentModel`) rồi `documents.index`
(`DocumentModel` → chunk → TEI → Qdrant + bảng `document_chunks`). Đổi chiến lược chunk hay model embedding chỉ cần
chạy lại `index`. Cả hai idempotent và dừng khi người dùng huỷ tài liệu. Tài liệu có `stage`
(`parsing`/`indexing`), `page_count`, `ocr_page_count` (migration `0002`).

### 4.3 Retrieval

> **Đã triển khai ở giai đoạn 3** (`backend/kira/search/`, `providers/vector_store.py`, `providers/rerank.py`).

- **Hybrid ngay trong Qdrant**: collection có hai named vector, `dense` (bge-m3, 1024 chiều, cosine) và `sparse`
  (modifier `idf`). Truy vấn bằng Query API: hai `prefetch` (40 ứng viên mỗi nhánh) + `fusion: rrf`, lọc `user_id`
  phía server; payload index trên `user_id` và `document_id`.
- **BM25 không cần bộ tách từ** (`search/sparse.py`): term là âm tiết + cặp âm tiết liền nhau, nên từ ghép
  ("văn bằng") và số hiệu văn bản ("1280/QĐ-ĐHĐN") vẫn khớp. Văn bản lưu phần TF của BM25 (k1 = 1.2, b = 0.75),
  Qdrant cộng IDF lúc truy vấn. Không thêm lại `pyvi` (kéo theo scikit-learn và crfsuite).
- **Rerank** qua `/rerank` của gateway TEI (`bge-reranker-v2-m3`) trên "heading path + nội dung"; rerank lỗi thì giữ
  thứ tự RRF và đánh dấu `reranked: false`.
- `POST /api/v1/search` trả về chunk kèm `filename`, `page_start/end`, `heading_path`, `section`, điểm rerank.
- `python -m kira.documents.cli reindex [--recreate] [--document ID]` index lại từ `DocumentModel` đã lưu; kiểm tra
  layout collection trước khi đụng vào trạng thái tài liệu.
- Qdrant ghim `v1.19.0` (khớp `qdrant-client` 1.19).

### 4.4 Đường hỏi đáp: một workflow, không có "agent"

> **Đã triển khai ở giai đoạn 4** (`backend/kira/chat/answer.py`, `citations.py`, `sse.py`). Khác bản đề xuất: chưa
> mở rộng sang section cha (chunk đã gần trùng section); LLM được gọi với thinking tắt.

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
| Parser | PyMuPDF (text layer, bảng) | Đã có |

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

> **Đã triển khai ở giai đoạn 5.** Không dùng pdf.js: backend render trang PDF thành PNG bằng PyMuPDF
> (`GET /documents/{id}/pages/{n}/image?zoom=`), frontend (`CitationPagePreview`) vẽ khung tô sáng theo
> `bbox × zoom / kích thước ảnh`. Toạ độ và ảnh cùng do PyMuPDF sinh ra nên luôn khớp; frontend không thêm
> dependency. Bấm `[n]` mở panel nguồn với ảnh trang và khung tô sáng (DOCX/TXT chỉ hiện đoạn trích). Trang
> tài liệu hiển thị giai đoạn (đang đọc / đang lập chỉ mục), số trang và số trang cần OCR, chi tiết OCR từng trang
> (`GET /documents/{id}/pages`) và nút "Xử lý lại" (`POST /process`, cho phép cả tài liệu đã xong).
> `POST /documents/{id}/reindex` chỉ chạy lại bước index. Khối "Nơi nhận" và chữ ký không còn được đưa vào chunk.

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
| `pdf_progressive`, `pdf_vlm`, `pdf_docling`, `pptx`, `image_ocr`, `chunking/legal.py` | **Xóa hẳn** | `documents/ingestion/`: PyMuPDF + PaddleOCR |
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

> **Đã triển khai ở giai đoạn 6** (`backend/kira/evaluation/`, `eval/`). Recall, citation precision, tỉ lệ
> "không tìm thấy" đúng và độ trễ được tính tất định; độ đúng của câu trả lời do LLM tự host chấm. Golden set v0
> mới có 21 câu trên 3 tài liệu; CER và tỉ lệ giữ cấu trúc bảng chưa đo được vì chưa có OCR.

---

## 7. Lộ trình

| Giai đoạn | Nội dung | Tiêu chí xong |
|---|---|---|
| **0. Dọn và đo** (1 tuần) | Sửa D5 (bỏ ghi OCR ra đĩa); tắt legal, drafting và Neo4j mặc định; mặc định embedding on-prem; dựng golden set v1; chạy baseline với code hiện tại | Có bảng baseline; compose mặc định không còn Neo4j và không gọi API ngoài |
| **1. Query path đơn giản** (1 tuần) | Workflow 5 bước §4.4; xóa intent chain, quality loop và `content_replace`; cập nhật SSE ở cả hai phía | Eval không tệ hơn baseline; số lần gọi LLM ≤ 2; test SSE xanh |
| **2. Ingestion có cấu trúc** (2–3 tuần) | `DocumentModel`, PyMuPDF + PaddleOCR, OCR theo trang, chunk theo cấu trúc + parent-child, tách task parse / index, lưu trang + bbox | Recall@8 và citation precision tăng so với giai đoạn 1; trích dẫn có trang ở 100% chunk |
| **3. Hybrid trong Qdrant** (1 tuần) | Sparse vector + RRF phía server; xóa BM25 in-memory; script reindex | Eval giữ nguyên hoặc tốt hơn; RAM backend không tăng theo số tài liệu |
| **4. Trải nghiệm trích dẫn và admin** (1–2 tuần) | PDF viewer tô sáng bbox; trang admin hiển thị OCR confidence và nút xử lý lại; kiểm tra cấu hình production | Kịch bản demo chạy hết mà không cần can thiệp tay |
| **5. (Có điều kiện) Agentic** | Chỉ khi thỏa §4.4 "Khi nào mới thêm tính agentic" | Eval lớp multi-hop tăng mà các lớp khác không giảm |

### 7.1 Trạng thái rebuild (nhánh `rebuild/v2`, cập nhật 2026-11-23)

Đánh số theo plan rebuild: 0 chuẩn bị · 1 đập · 2 ingestion · 3 hybrid search · 4 workflow trả lời · 5 frontend
trích dẫn · 6 eval và vận hành on-prem · 7 quét dọn và review.

| Giai đoạn | Trạng thái | Ghi chú |
|---|---|---|
| 0. Chuẩn bị | Xong | Tag `pre-rebuild`, `docs/rebuild/keep.txt` |
| 1. Đập | Xong (`c1201fb`) | 308 file bị xóa; `POST /chat/stream` trả 501 |
| 2. Ingestion có cấu trúc | Xong (`510c9d5`) | Đã chạy thật end-to-end (xem bên dưới) |
| 3. Hybrid search | Xong | Đã chạy thật (xem bên dưới) |
| 4. Workflow trả lời | Xong | Đã chạy thật với LLM tự host (xem bên dưới) |
| 5. Frontend trích dẫn | Xong | Kiểm tra toạ độ tô sáng trên PDF thật (xem bên dưới) |
| 6. Eval và vận hành on-prem | Xong | Baseline đầu tiên (xem bên dưới) |
| 7. Quét dọn và review | Xong | Xem bên dưới |

**Kết quả chạy thật giai đoạn 2** (API → Celery `documents.parse` → `documents.index` → TEI thật → Qdrant + Postgres):

| Tài liệu | Loại | Kết quả |
|---|---|---|
| doc13 (QĐ 1280/QĐ-ĐHĐN, 1 trang) | PDF số | completed, 5 chunk |
| quy-trinh-mot-cua.docx (tự tạo) | DOCX có bảng | completed, 3 chunk |
| doc04 (QĐ 1189-2140, 4 trang) | Scan có text layer rác | completed, 12 chunk, **nhưng là text rác** (xem bên dưới) |

**Ghi chú chuẩn bị giai đoạn 3:**

- **Hạ tầng model đều tự host**: gateway TEI của đơn vị (`TEI_BASE_URL`) phục vụ cả `/embed` lẫn `/rerank`, health ở
  `/health/embedding` và `/health/rerank`. LLM cũng tự host (`BK_LLM_*` trong `.env`, giai đoạn 4 sẽ đọc lại).
  Không còn coi các URL này là dịch vụ bên ngoài.
- **Chưa có OCR.** Quyết định: làm luồng hệ thống chạy hết trước, OCR cải thiện sau. Hệ quả cần nhớ:
  - Bản scan không có text layer: tài liệu FAILED với thông báo "… N page(s) need OCR (…)".
  - Bản scan có text layer rác do máy scan nhúng (rất phổ biến, ví dụ doc04): OCR lỗi thì parser dùng tạm text
    layer, nên tài liệu vẫn completed nhưng chunk là rác (kiểu "thirc hin Chi thj"). Khi có OCR, chạy lại
    `documents.parse` cho các tài liệu có `ocr_page_count > 0`.
  - Khảo sát 33 PDF thật: 24/33 cần OCR hoàn toàn, nên chất lượng thật chỉ đo được sau khi có OCR.
**Kết quả chạy thật giai đoạn 3** (`reindex --recreate` 3/3 tài liệu, rồi `POST /api/v1/search`, top 3):

| Câu hỏi | Kết quả đứng đầu | Điểm rerank #1 / #2 |
|---|---|---|
| "thời hạn cấp bản sao văn bằng" | Bảng "Thời hạn giải quyết" trong DOCX | 0.675 / 0.038 |
| "quyết định số hóa văn bằng có hiệu lực từ khi nào" | doc13, Điều 2 "có hiệu lực kể từ ngày ký" | 0.982 / 0.305 |
| "1280/QĐ-ĐHĐN" | doc13, phần đầu văn bản chứa số hiệu | 0.401 / 0.246 |
| "ai chịu trách nhiệm thi hành quy trình một cửa" | DOCX, Điều 3 "Trưởng phòng Tổ chức …" | 0.993 / 0.216 |

Kết quả không liên quan có điểm rerank dưới 0.05, nên ngưỡng "không tìm thấy" ở giai đoạn 4 có thể đặt quanh
0.1–0.2 (chốt bằng eval). Bài học: lần reindex đầu chạy trên collection cũ đã đánh FAILED cả 3 tài liệu; CLI giờ
kiểm tra layout trước và chọn mọi tài liệu đã parse (completed hoặc failed).

**Kết quả chạy thật giai đoạn 4** (`POST /api/v1/chat/stream`, LLM Gemma 4 E4B qua llama.cpp, TEI gateway):

| Câu hỏi | Trả lời | Trích dẫn |
|---|---|---|
| "Quyết định số hóa văn bằng có hiệu lực từ khi nào?" | "… có hiệu lực kể từ ngày ký [1]." | doc13 tr.1, Điều 2 |
| (tiếp) "Nó thay thế quyết định nào?" | "… thay thế Quyết định số 882/QĐ-ĐHĐN ngày 05/3/2026 … [1]." | doc13 tr.1, Điều 2 |
| "Còn xác nhận sinh viên thì sao?" (sau câu về bản sao) | viết lại thành "Thời gian để xác nhận sinh viên là bao lâu?" → "1 ngày làm việc [1]" | DOCX, bảng thời hạn |
| "Học phí năm 2026 là bao nhiêu?" | câu "không tìm thấy" cố định, không gọi LLM | — |

Phát hiện khi chạy thật:

- **Model "thinking"**: mặc định Gemma 4 dùng hết token cho `reasoning_content` (400 token suy luận, 0 token trả lời).
  Gửi `chat_template_kwargs.enable_thinking=false` (`LLM_DISABLE_THINKING=true`): token đầu sau 0.3 s.
- **Reranker là điểm nghẽn**: gateway TEI rerank 20 đoạn khoảng 390 ký tự mất khoảng 14 s (khoảng 0.7 s/đoạn,
  có vẻ chạy CPU). Giới hạn `SEARCH_RERANK_TOP=12`: mỗi câu trả lời còn 8–14 s, phần lớn vẫn là rerank. Muốn dưới
  3 s cần reranker chạy GPU (hạ tầng), hoặc giảm `SEARCH_RERANK_TOP`.
- Metadata câu trả lời từng bị một allowlist cũ (`router`, `legal`, …) lọc mất; đã sửa.

**Kết quả kiểm tra giai đoạn 5**: hỏi "Quyết định này thay thế quyết định nào?", lấy `boxes` của trích dẫn [1],
tải ảnh trang qua API rồi vẽ khung theo đúng công thức của frontend: khung trùng khít đoạn Điều 2 trên doc13.
Lần đầu khung kéo cả khối "Nơi nhận" và chữ ký vào (section Điều 2 chạy tới hết trang); đã loại vùng này khỏi
chunk. Giao diện chưa được mở trên trình duyệt (máy đang báo thiếu tài nguyên cho `next dev`).

**Baseline giai đoạn 6** (`make eval-docs`, golden set v0: 21 câu trên doc13, DOCX, doc04; hai lần chạy cho cùng
kết quả):

| Chỉ số | Tất cả | Chỉ tài liệu số (q01–q11) | Mục tiêu |
|---|---|---|---|
| Retrieval recall | 59% | 86% | ≥ 90% |
| Citation precision | 83% | 100% | ≥ 90% |
| Đúng hoặc đúng một phần (LLM judge) | 69% | 91% | ≥ 85% |
| "Không tìm thấy" đúng (q17–q21) | 100% | | ≥ 90% |
| Token đầu tiên, p95 | 13.7 s | | ≤ 3 s |

Đọc kết quả:

- **Bản scan (q12–q16) trượt hết** vì doc04 chỉ có text layer rác. Đây là phần việc của OCR, đúng như dự kiến.
- **Ngưỡng `ANSWER_MIN_SCORE` đang ở sát ranh giới.** Ở q11, retrieval xếp đúng đoạn lên đầu nhưng điểm rerank
  chỉ 0.13, dưới ngưỡng 0.15, nên câu trả lời thành "không tìm thấy". Câu bẫy q20 ("bản chính" so với "bản sao"
  trong bảng) có điểm 0.125. Hạ ngưỡng xuống 0.1 thì q11 đúng nhưng q20 bị tính sai, vì LLM nói "không có thông
  tin" mà vẫn trích dẫn [1]. Giữ 0.15 cho tới khi golden set đủ lớn để chỉnh ngưỡng.
- **Câu hỏi gộp hai ý (q10)** chỉ lấy được ý thứ nhất: reranker chấm đoạn trong bảng DOCX dưới ngưỡng khi câu hỏi
  còn chứa ý khác.
- **Độ trễ**: gần như toàn bộ là rerank trên gateway (khoảng 8–12 s cho 12 đoạn, kể cả câu không có đáp án).
  Muốn đạt ≤ 3 s cần reranker chạy GPU; LLM ra token đầu sau khoảng 0.3 s.
- Golden set v0 còn quá nhỏ (mục tiêu §6 là 100–150 câu trên 30–50 tài liệu), nên các số trên chỉ để so sánh
  giữa các lần thay đổi, chưa nói lên chất lượng thật.

**Vận hành on-prem (giai đoạn 6)**: một file `docker-compose.yml`; `make deploy` chạy app, kho dữ liệu và OCR server
(`ocr/`, PaddleOCR tìm dòng + VietOCR đọc chữ, chạy GPU: khoảng 1,5 s/trang, so với khoảng 11 s trên CPU). TEI embedding, TEI rerank và LLM là server riêng của đơn vị,
gọi qua URL trong `.env` (bản `docker-compose.onprem.yml` chạy TEI + vLLM trên máy GPU đã bỏ, 2026-11-25).
`APP_ENV=production` từ chối khởi động nếu Postgres, Qdrant, MinIO, Redis, TEI, LLM hoặc OCR trỏ ra host ngoài
mạng nội bộ mà không có trong `EGRESS_ALLOWED_HOSTS` (`kira/core/egress.py`). Gateway TEI tự host hiện tại (tên miền công khai)
cần được khai báo ở biến này khi chạy production. Compose đã được kiểm tra bằng `docker compose config`, chưa
chạy thật trên máy GPU.

**Giai đoạn 7 (quét dọn và review)**:

- Backend giảm từ khoảng 7.970 xuống 6.500 dòng, không còn file nào vượt 400 dòng. Feature `documents/` được làm
  phẳng: repository chỉ còn một class, service nhận tham số trực tiếp và báo lỗi bằng exception, bỏ
  `queries.py` và các DTO. Bỏ `db/queries.py`, các hằng số và dependency auth không dùng, các endpoint
  readiness giả và 3 dependency dev. Gọi MinIO giờ chạy trong thread thay vì chặn event loop.
- Frontend: bỏ 8 component UI, `authAPI`, các type/reducer chết và 8 package không dùng; bỏ `<style jsx>`.
- Review (`/code-review`) tìm ra 10 vấn đề, đã sửa 9:
  - Với DOCX, mọi nội dung sau "Nơi nhận" bị bỏ khỏi index.
  - Lỗi MinIO hoặc DB giữa các bước làm tài liệu kẹt ở "đang xử lý".
  - Trích dẫn dạng `[1, 3]` không bấm được khi đang stream.
  - Bấm "Xử lý lại" hai lần chạy hai pipeline song song (giờ dùng một UPDATE có điều kiện).
  - Xem trang hoặc tải file của tài liệu đã hủy trả 500.
  - Tài liệu xử lý lại thất bại vẫn được tìm kiếm.
  - Id task index không được lưu nên hủy không dừng được.
  - Cấu hình retry của Celery không bao giờ có tác dụng (đã bỏ).
  - OCR không có toạ độ thì tô sáng sai chỗ.
  - Ngoài ra còn sửa: id sai định dạng gây 500, tên file tiếng Việt làm hỏng header tải file.
- Không sửa: review chỉ ra baseline migration bị sửa tại chỗ. Đây là quyết định đã chốt (reset DB dev, Q1);
  DB nào migrate trước nhánh này phải reset.
- Sau giai đoạn 7, các file frontend lớn đã được tách: `uploads/page.tsx` 877 → 197 dòng, `ChatView.tsx`
  717 → khoảng 210, `use-chat.ts` 635 → 285, `SidebarExpanded.tsx` 404 → 265. Không còn file nào vượt 300 dòng.
  Lỗi có sẵn phát hiện khi tách: trang upload cho chọn DOC/PPT/ảnh và file tới 50 MB, trong khi backend chỉ nhận
  PDF/DOCX/TXT/MD tối đa 20 MiB; nút "Thử lại" không bao giờ hiện; lỗi tạo hội thoại bị xóa ngay sau khi hiện. Giao
  diện vẫn chưa được mở trên trình duyệt (máy báo thiếu tài nguyên), chỉ được kiểm tra bằng test.

- **Dữ liệu dev**: user `tester@example.org`, 3 tài liệu trên, đã index theo layout hybrid; hạ tầng (Postgres,
  Qdrant 1.19, MinIO, Redis) đang chạy, backend và worker đã tắt.

---

## 8. Rủi ro và câu hỏi mở

- **GPU**: vLLM + TEI (2 model) + PaddleOCR trên cùng một máy có thể vượt VRAM. Cần chốt cấu hình phần cứng để
  chọn kích thước LLM và chạy OCR theo batch ở worker riêng.
- **Chất lượng OCR scan tiếng Việt chưa được đo**: phần lớn tài liệu thật là bản scan, nên CER của PaddleOCR quyết
  định chất lượng cả hệ thống. Bảng trong bản scan hiện bị đọc thành đoạn văn. Cần đo CER trên khoảng 20 trang thật
  ngay khi có server OCR, và cân nhắc VLM tự host cho trang có bảng.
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
