# Evaluation

`golden.json` holds questions over real documents and the passages that answer them; `make eval-docs` runs
them through the real answer workflow (Qdrant, TEI, LLM) and prints the metrics of
`docs/kira-repositioning.md` §6. Every change to ingestion, retrieval or prompts should be compared against the
last run.

## Run

1. Start the stack (`make infra`, plus the model servers) and the worker (`make dev-worker`).
2. Register an admin account and promote it: `cd backend && python -m kira.auth.cli promote admin@example.org`.
3. On `/admin/legal`, import the corpus below and wait until it is `Sẵn sàng`.
4. Register the account that asks, e.g. `eval@example.org`, and run
   `make eval-docs EVAL_USER=eval@example.org` (add `EVAL_ARGS="--only q01,q02"` or `"--no-judge"`).
   The report is printed and written to `eval/results.json` (git-ignored).

Exit code 1 means a gated metric missed its target.

## Corpus (golden set v1, legal pilot)

| Evidence `file` | Document | Import |
|---|---|---|
| `45/2019/QH14.html` | Bộ luật Lao động 45/2019/QH14 (Hết hiệu lực một phần) | `https://vbpl.vn/van-ban/chi-tiet/139264` |

The evidence `file` is the corpus document's file name: `<số hiệu>.html` for a document imported from vbpl.vn.
The set is a **draft**: the questions and reference answers were written from the vbpl.vn text and must be
reviewed by someone with legal expertise before the metrics gate a release. Add the labour-law guidance
documents (for example Nghị định 145/2020/NĐ-CP) together with their questions.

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
