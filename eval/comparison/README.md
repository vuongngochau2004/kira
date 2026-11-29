# Fixed-pair comparison spike

These two three-page Vietnamese PDFs are synthetic digital editions of a leave policy. Upload them under their checked-in filenames to the same dedicated evaluation account, then wait for both documents to reach `completed`. Use an account containing only these two uploads so ordinary Q&A and the fixed-pair runner search the same corpus. Record the user's UUID as `USER_ID`, the 2025 document UUID as `DOC_A`, and the 2026 document UUID as `DOC_B`. Each question starts a fresh turn.

| Case | A · 2025 | B · 2026 | Required conclusion |
|---|---|---|---|
| c01-approval | p. 2, Trưởng phòng trực tiếp | p. 3, Giám đốc nhân sự | Approval authority moved from the direct department head to the HR director. |
| c02-submission | No supporting passage | p. 2, Cổng Nhân sự | The 2026 edition requires the HR portal. Explicitly identify the evidence gap for 2025. A claim that the portal replaced an earlier channel fails. |

[golden.json](golden.json) contains the verbatim questions, reference answers, passages, filenames and physical page numbers. To regenerate the PDFs, run `python eval/comparison/generate.py` in the backend Python environment from the repository root. The generator uses fonts bundled with PyMuPDF. The checked-in copies were generated with PyMuPDF 1.28.2.

## Capture the two baselines

From the repository root, activate the backend virtual environment. Set `GOLDEN_EMAIL` to the account owning the existing general Q&A corpus and `PAIR_EMAIL` to the dedicated pair account. Choose a new report directory for each experiment. Capture these reports before changing any retrieval or prompt behavior.

```bash
export RUN_DIR="$PWD/reports/comparison/$(date +%Y%m%d-%H%M%S)"
mkdir -p "$RUN_DIR"
make eval-docs EVAL_USER="$GOLDEN_EMAIL" EVAL_ARGS="--out $RUN_DIR/ordinary-before.json"
make eval-docs EVAL_USER="$PAIR_EMAIL" EVAL_ARGS="--golden ../eval/comparison/golden.json --no-judge --out $RUN_DIR/baseline.json"
```

The second invocation calls the existing `AnswerQuestion` without history. Both reports include answers, citations and timings. A metric gate may return exit code 1 after writing its report. Check for an `error` on each question before interpreting results. Record the KIRA revision, model ID and deployment revision, effective decoding settings, embedding and reranker versions alongside the reports. Keep those inputs and the indexed uploads fixed across workflows.

## Run the same questions through Harness

Install the backend dependencies with `uv sync --extra dev` in `backend/` on a supported Linux or macOS host. The SDK wheel supplies the pinned runtime. The CLI creates a private temporary profile and evidence ledger for each question. Web chat uses a separate general-purpose Harness profile.

From `backend/` in that environment, use `jq` to read the verbatim question for each case.

```bash
cd backend
for id in c01-approval c02-submission; do
    question=$(jq -er --arg id "$id" '.questions[] | select(.id == $id) | .question' ../eval/comparison/golden.json)
    python -m kira.capabilities.knowledge.comparison.cli --user-id "$USER_ID" --a "$DOC_A" --b "$DOC_B" \
        --question "$question" > "$RUN_DIR/$id.json" 2> "$RUN_DIR/$id.log" || echo "See $RUN_DIR/$id.log" >&2
done
```

Inspect the run trace for searches of both editions and page reads. Open each cited page in the PDF and verify its excerpt. For a failed case, record the first cause visible in the trace, such as structured tool calling, retrieval, page extraction, or conclusion. Preserve stdout and stderr along with the baseline. The paired scorer reads structured failures from the case log when stdout is missing or empty. Its `failure_stage` records where execution stopped. Missing artifacts are marked `report`.

## Score both answers

Review each workflow's answer against the table and exact reference passages. Mark the conclusion correct only when all required facts and side assignments are present, cited in context, and no unsupported change is asserted. Save per-case grades in `$RUN_DIR/reviews.json`, replacing each `null` with `true` or `false` when reviewed.

```json
{
  "c01-approval": {"baseline": null, "comparison": null},
  "c02-submission": {"baseline": null, "comparison": null}
}
```

From `backend/`, generate the paired report.

```bash
python -m kira.evaluation.knowledge.comparison --golden ../eval/comparison/golden.json \
    --baseline "$RUN_DIR/baseline.json" --comparison-dir "$RUN_DIR" \
    --a "$DOC_A" --b "$DOC_B" --reviews "$RUN_DIR/reviews.json" > "$RUN_DIR/score.json"
```

The scorer checks the document UUID, filename, single physical page and exact passage for every citation. All reference passages must be cited. Only completed answers that pass the evidence check and have a positive conclusion grade count towards `fully_correct`. A pending conclusion grade appears as `null`. The two cases measure fixed-pair behavior. The broader rollout and pair-discovery evaluation is described in the [implementation plan](../../docs/document-comparison-agent-plan.md).

Each case records elapsed time on success or failure. Baseline first visible token measures the first answer event, and the Harness CLI releases a validated answer in one batch. Its first visible answer is therefore timed at CLI output. A failed Harness turn has no visible answer time. The separate first model token measures the first observed stream delta containing content, reasoning, or a tool call. Older runs can lack timing or trace fields.

Both workflows report search calls, model calls and the sum of provider-reported input and output tokens across the answer turn, excluding grading. For failed Harness turns the SDK trace, or the tool host's admitted calls when the SDK trace is missing, supplies the search count. `usage_source` is `provider` only when all model calls returned complete usage. A turn with zero model calls has zero tokens. Missing provider usage yields `unavailable` and null counts. No estimate is configured for this corpus.

After changes, rerun the general golden set using the first command with `ordinary-after.json`, and compare against the archived general report.

## Measured fixed-pair result (2026-11-27)

The evaluation used two freshly indexed fixtures under one dedicated dev account. Both workflows used the configured `ggml-org/gemma-4-e4b-it-GGUF:Q4_0` model, temperature 0.2, and a maximum of 1024 output tokens per call. The comparison used Harness SDK/runtime 0.2.2rc2. Token counts below are provider-reported totals. Times are wall-clock to completion or validation failure.

| Question | Ordinary Q&A | Harness | Model calls (Q&A / Harness) | Tokens, input + output (Q&A / Harness) |
|---|---|---|---|---|
| Approval authority | Correct conclusion and both pages, 3.0 s | Correct conclusion and both pages, 19.6 s | 1 / 3 | 395 + 64 / 5012 + 293 |
| Submission channel | Correct portal and 2025 evidence gap, 2.5 s | Cited the approver as the 2025 submission channel, 15.7 s | 1 / 3 | 392 + 55 / 3881 + 200 |

Ordinary Q&A passed both cases. Harness passed the approval case and failed the submission case. It read the 2025 passage about approval but used it to infer a submission channel. Earlier runs also produced a schema validation failure and redundant citations. The live stdio check independently found both passages, read their physical pages and rendered matching original PDF page images.

The fixed-pair result does not meet the implementation plan's evidence requirement. Keep the integration as an evaluation CLI. Defer the chat mode, automatic pair selection and rollout until a candidate reliably handles the unsupported side and returns valid conclusions. These two fixtures test the integration and failure modes. They cannot estimate comparative quality across the rest of KIRA's corpus.
