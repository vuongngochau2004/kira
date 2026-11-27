# Evaluation

`golden.json` holds questions over real documents and the passages that answer them; `make eval-docs` runs
them through the real answer workflow (Qdrant, TEI, LLM) and prints the metrics of
`docs/kira-repositioning.md` §6. Every change to ingestion, retrieval or prompts should be compared against the
last run.

## Run

1. Start the stack (`make infra`, plus the model servers) and register a user, e.g. `eval@example.org`.
2. Upload the documents below as that user and wait until they are processed.
3. `make eval-docs EVAL_USER=eval@example.org` (add `EVAL_ARGS="--only q01,q02"` or `"--no-judge"`).
   The report is printed and written to `eval/results.json` (git-ignored).

Exit code 1 means a gated metric missed its target.

## Documents (golden set v0)

| File (upload under this name) | Kind | Source |
|---|---|---|
| `doc13.pdf` | digital PDF, 1 page | `git show 4fa2b43:"dataset/2026m4_639111767639575014DHDN_CVDi_01.4-Quyet_dinh_so_hoa_VBCC_thay_the.pdf" > eval/documents/doc13.pdf` |
| `quy-trinh-mot-cua.docx` | DOCX with a table | `eval/documents/` (synthetic) |
| `doc04.pdf` | scanned PDF, 4 pages, garbage text layer | `git show 4fa2b43:"dataset/1189-2140 QD cong khai duong day nong, hop thu dien tu tiep nhan thong tin ve hanh vi nhung nhieu, gay phien ha cho dan, DN.PDF" > eval/documents/doc04.pdf` |

The PDFs are public administrative decisions that were removed from the tree as heavy; `eval/documents/` is
git-ignored except for the synthetic DOCX. Questions about `doc04.pdf` (q12–q16) need OCR.

## Writing questions

- `kind`: `lookup`, `table`, `multi` (needs several passages), `followup` (has `history`), `no_answer`.
- `evidence`: every passage that answers the question. A chunk matches when its file is the same, its page range
  covers `page` and its text contains `contains` (case and whitespace are ignored). Pick a `contains` that
  survives chunking and OCR: a distinctive phrase or number, not a whole paragraph.
- `answer`: the reference answer for the LLM judge.
- A citation that points to a passage missing from `evidence` counts as wrong, so list all of them.

## Metrics

| Metric | Definition | Target |
|---|---|---|
| Retrieval recall | evidence items found among the sources given to the LLM, averaged over answerable questions | ≥ 90% |
| Citation precision | citations that point to an evidence passage / all citations | ≥ 90% |
| Answer correctness | LLM judge says `correct` or `partial` | ≥ 85% |
| Correct "not found" | `no_answer` questions answered without a citation; agent chat also requires an explicit missing-evidence result from the documents workflow | ≥ 90% |
| Refused although answerable | answerable questions answered without any citation | reported |
| Time to first token, p95 | from the question to the first streamed token | ≤ 3 s |
