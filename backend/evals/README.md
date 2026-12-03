# IntelliClaim evaluation harness

Measures the document pipeline (retrieval, OCR, classification, rule-based
risk scoring, and with a Groq key, field extraction and RAG answers) against
a synthetic, labelled dataset. Every suite runs the application's own code:
`utils.pdf_parser` for text and OCR, `services.rag_index` / `rag_chain` /
`rag_service` for search and answers, `OCRService`, `ValidationService` and
`ExtractionService`. Nothing is re-implemented for the benchmark.

## Running it

From `backend/`, with the development requirements installed
(`pip install -r requirements-dev.txt`):

```bash
python -m evals.run --suite retrieval        # one suite
python -m evals.run --suite offline          # retrieval, ocr, classification, risk
python -m evals.run --suite offline --check-thresholds   # what CI runs
python -m evals.run --suite extraction --limit 20        # LLM suites, first 20 items
python -m evals.run --suite rag-answer --offset 120      # LLM suites, items 121 onward (combines with --limit)
python -m evals.run --suite rag-answer --question q-069 --question q-131   # rag-answer, chosen questions only
python -m evals.run --suite all              # everything (LLM suites skip without a key)
python -m evals.run --dataset heldout --suite retrieval --suite classification   # the held-out set
```

Each run writes `results.json` (metrics, per-item details, command, commit,
package versions) and `summary.md` to `evals/results/<UTC timestamp>/`, or to
`--output-dir`. Both are gitignored.

| Suite | Needs | What it measures |
|---|---|---|
| `retrieval` | nothing (fastembed downloads BAAI/bge-small-en-v1.5 once, about 67 MB) | recall@1/3/5, MRR@10 and answer-in-top-5 for vector and hybrid retrieval, and answer-in-context once neighbouring chunks are added; grid over chunk size and fusion weights |
| `ocr` | the `tesseract` binary; skipped cleanly when missing | character and word error rates of scanned PDFs (Tesseract) and text PDFs (text layer) against the ground truth |
| `classification` | nothing (the LLM path needs `OPENAI_API_KEY`) | accuracy, per-class precision/recall/F1 and confusion matrix |
| `risk` | MongoDB for the duplicate check; skipped when unreachable | PR-AUC, ROC-AUC and precision/recall at score thresholds of the rule-based risk score, including the configured `RISK_FLAG_THRESHOLD` and the threshold with the best F1; per-anomaly rule detection. `--llm` adds the AI review (needs `GROQ_API_KEY`) |
| `extraction` | `GROQ_API_KEY`; skipped with a message when unset | per-field precision/recall/F1 and exact match on text and scanned PDFs, latency p50/p95, tokens and cost per document |
| `rag-answer` | `GROQ_API_KEY`; skipped with a message when unset | answer accuracy, citation hit rate and precision, abstention on unanswerable questions, latency, tokens and cost |

Environment variables (all optional):

| Variable | Used by | Default |
|---|---|---|
| `EVAL_MONGODB_URI` | risk | `TEST_MONGODB_URI`, then `mongodb://localhost:27017`. A throwaway `intelliclaim_eval_<pid>` database is created and dropped |
| `FASTEMBED_CACHE_PATH` | retrieval, rag-answer | the application setting: where the embedding model is cached |
| `GROQ_API_KEY`, `GROQ_MODEL` | extraction, rag-answer, risk `--llm` | the application settings. The LLM suites send requests to Groq only, even when `OPENAI_API_KEY` is also set |
| `EVAL_GROQ_INPUT_USD_PER_MTOK`, `EVAL_GROQ_OUTPUT_USD_PER_MTOK` | cost estimates | 0.15 and 0.60, Groq's list price for openai/gpt-oss-120b, the default `GROQ_MODEL` (https://console.groq.com/docs/models, checked 2026-10-05). Check it before relying on the cost figures |
| `EVAL_RATE_LIMIT_RETRIES`, `EVAL_RATE_LIMIT_BACKOFF_SECONDS` | LLM suites | 6 retries, 10 s times the attempt number, when Groq rate-limits |
| `EVAL_GIT_COMMIT` | run metadata | records the commit when git is unavailable (for example in a container) |

## The dataset

`python -m evals.dataset.generate` builds everything from a fixed seed (`SEED
= 7341` in `evals/dataset/documents.py`), so the same code and package versions
always produce the same data; `--check` exits 1 if the committed JSON differs
from a fresh build, and a unit test does the same check. Both commands cover
the main set described here and the [held-out set](#held-out-set); `--dataset`
picks one.

- **60 documents** from 24 patient episodes: 24 medical invoices, 12
  outpatient medical reports, 12 two-page discharge summaries and 12 policy
  summaries. People come from Faker with a fixed seed; hospitals, insurers and
  plans are invented names; provider IDs use a `PRV-` prefix instead of the
  NPI format; phone numbers use the 555-01xx range; every page says the
  document is synthetic and fictional. Nothing is modelled on insurer portals,
  call transcripts, identity checks or benefits verification.
- **Ground truth** (`data/documents.json`): the class label (policy summaries
  are `policy_document`), the exact page texts, and the eleven extraction
  fields both normalised (ISO dates, numeric cost) and as printed. Fields a
  document does not state are `null`.
- **228 questions** (`data/qa.json`) from templates over the ground truth, each
  tied to one source document: 96 identifier questions ("What is the total
  amount due on invoice INV-2632?"), 72 descriptive ones that name the patient
  and use the document's wording, 48 paraphrases that name the patient but
  avoid the document's labels ("What was the final bill for ...'s care?"), and
  12 unanswerable questions (for example a deductible on an invoice).
- **Risk claims** (`data/risk_claims.json`): a 60-claim history and 206
  incoming claims, 86 with labelled anomalies: duplicates (exact, different
  case or spacing, a typo in the name), cost outliers (above $150,000,
  $55,000-$140,000, or 8-15 times the usual cost but under $50,000), date
  inconsistencies (discharge before admission, stays over 90 days, service
  after discharge) and missing fields (one or two required, three or more,
  optional only). Six claims carry two anomalies. Some variants are ones the
  rules are not designed to catch, and 10 clean claims are legitimately
  expensive or elective procedures.

The JSON is committed. The rendered PDFs are not: text PDFs (480 KB) plus
scanned variants (28 MB) total 29 MB, over the 5 MB limit for committed
binaries, so the suites render them on demand into `data/generated/`
(gitignored, rebuilt when the ground truth or renderer changes). Scans are the
text PDFs rasterised at 200 dpi, rotated by up to 1.5 degrees, lightly blurred,
given Gaussian noise (sigma 10) and saved as JPEG in image-only PDFs; the
application reads them back through OCR at 300 dpi.

## Results

The offline numbers below come from these runs; the extraction and
rag-answer runs against Groq are described in their own sections:

| Run | Command (from `backend/`) | Date (UTC) | Commit | Platform |
|---|---|---|---|---|
| A | `python -m evals.run --suite retrieval --suite classification --suite risk --check-thresholds` with `EVAL_MONGODB_URI=mongodb://localhost:27022` | 2026-10-11 00:35 | `c527d08` | macOS 26.5 arm64, Python 3.13.14 |
| B | `python -m evals.run --suite offline --check-thresholds --output-dir /out/offline` in `python:3.13-slim` with tesseract-ocr | 2026-10-11 00:37 | `c527d08` | Debian 13 arm64 (Docker), Python 3.13.15, tesseract 5.5.0 |
| C | `python -m evals.run --suite ocr --output-dir /out` in `ubuntu:24.04` with tesseract-ocr | 2026-10-11 00:44 | `c527d08` | Ubuntu 24.04 arm64 (Docker), Python 3.12.3, tesseract 5.3.4 |

Run B repeated every offline suite on Linux: classification and risk were
identical to run A, and retrieval differed only in near-ties (10 of 216
questions moved by a rank or so: recall@1, recall@5 and answer-in-top-5
identical, recall@3 within 0.005, MRR within 0.001). Run C, with the tesseract
version of CI's Ubuntu image, gave OCR metrics identical to run B. On one
machine runs are deterministic: repeating a run gives identical metrics.

The first runs, on 2026-09-29, measured the same retrieval, OCR and risk-score
results. Since then the keyword classifier gained a `policy_document` class
(commit `fcb47d1`: accuracy 0.800 to 1.000), the flagged-claims list starts at
a risk score of 15 instead of 30 (`cb19f1f`: recall 0.093 to 0.767), and
langchain-community was replaced by adapters on langchain-core (`296f496`).
Neither that replacement nor the switch of the default Groq model to
`openai/gpt-oss-120b` changed any offline metric or per-question rank: runs on
2026-10-05, before the model switch, gave the same results as runs A to C.

### Retrieval (run A)

216 answerable questions over 60 documents, production settings: 384-token
chunks (72 chunks, one per page), BAAI/bge-small-en-v1.5, hybrid = vector +
BM25 by weighted reciprocal rank fusion (weights 0.5/0.5, k = 60). "Answer in
top 5" means a top-5 chunk from the source document contains the answer as
printed, which is what the model sees with the API's default `top_k=5`.

| Mode | Recall@1 | Recall@3 | Recall@5 | MRR@10 | Answer in top 5 |
|---|---|---|---|---|---|
| vector | 0.449 | 0.616 | 0.653 | 0.553 | 0.625 |
| hybrid | 0.648 | 0.843 | 0.907 | 0.756 | 0.875 |

By question style (recall@1 / recall@5 / MRR):

| Style | Vector | Hybrid |
|---|---|---|
| identifier (96) | 0.083 / 0.240 / 0.186 | 0.500 / 0.792 / 0.608 |
| descriptive (72) | 0.736 / 1.000 / 0.854 | 0.736 / 1.000 / 0.866 |
| paraphrase (48) | 0.750 / 0.958 / 0.835 | 0.813 / 1.000 / 0.887 |

By source document (recall@1 / recall@5 / MRR): invoices 0.202 / 0.476 / 0.349
vector vs 0.321 / 0.833 / 0.534 hybrid; policy summaries 0.500 / 0.667 / 0.595
vs 0.875 / 0.979 / 0.918; medical reports 0.528 / 0.750 / 0.621 vs 0.667 /
0.889 / 0.759; discharge summaries 0.771 / 0.875 / 0.817 vs 0.979 / 0.979 /
0.979. Retrieval latency per question: vector p50 7.1 ms / p95 18.8 ms, hybrid
9.8 / 26.5 ms (run A hardware, shared with other work, so treat these as rough).

Embeddings do not tell invoices apart by number: identifier questions reach a
source chunk in the top five 24% of the time with vector search and 79% with
hybrid.

### How the retrieval default was chosen

Grid from run A. Each cell: recall@1 / recall@5 / MRR / answer-in-top-5 over
all 216 questions, then MRR per style (identifier, descriptive, paraphrase).
512-token chunks give exactly the 384-token results (every page already fits in
one chunk) and are omitted.

| Chunks | Configuration (vector/BM25) | All questions | MRR identifier / descriptive / paraphrase |
|---|---|---|---|
| 128 (147) | vector | 0.435 / 0.634 / 0.527 / 0.380 | 0.166 / 0.852 / 0.761 |
| 128 (147) | hybrid 0.5/0.5 | 0.593 / 0.801 / 0.678 / 0.518 | 0.438 / 0.880 / 0.853 |
| 256 (84) | vector | 0.412 / 0.657 / 0.524 / 0.611 | 0.182 / 0.819 / 0.767 |
| 256 (84) | hybrid 0.5/0.5 | 0.602 / 0.838 / 0.708 / 0.768 | 0.553 / 0.816 / 0.855 |
| 384 (72) | vector | 0.449 / 0.653 / 0.553 / 0.625 | 0.186 / 0.854 / 0.835 |
| 384 (72) | hybrid 0.7/0.3 | 0.546 / 0.796 / 0.654 / 0.755 | 0.382 / 0.855 / 0.898 |
| 384 (72) | **hybrid 0.5/0.5** | **0.648 / 0.907 / 0.756 / 0.875** | **0.608 / 0.866 / 0.887** |
| 384 (72) | hybrid 0.3/0.7 | 0.708 / 0.958 / 0.821 / 0.926 | 0.776 / 0.875 / 0.828 |
| 384 (72) | hybrid 0.2/0.8 | 0.764 / 0.958 / 0.852 / 0.926 | 0.855 / 0.882 / 0.802 |
| 384 (72) | hybrid 0.1/0.9 | 0.778 / 0.963 / 0.865 / 0.963 | 0.915 / 0.882 / 0.740 |

(`summary.md` of a retrieval run has every combination.)

The rule, fixed before choosing:

1. **Chunk size**: the best vector-only answer-in-top-5. 384 tokens (0.625)
   beats 256 (0.611) and 128 (0.380); 512 ties with 384, and 384 is kept
   because it stays inside the embedding model's 512-token input on denser
   pages.
2. **Mode and weights**: at that chunk size, the highest answer-in-top-5 among
   configurations that do not lower any question style's MRR below
   vector-only.

Hybrid 0.5/0.5 is the best configuration that passes: 0.875 answer-in-top-5
against 0.625 for vector search, and every style's MRR improves. BM25-heavier weights
score higher overall on this dataset but rank paraphrased questions below
vector search (paraphrase MRR 0.828 at 0.3/0.7, 0.740 at 0.1/0.9 versus 0.835).
Every question here names a patient or a document number, which favours
keyword matching, so the rule protects the case where the embeddings do the
work. Hence `RAG_RETRIEVAL_MODE=hybrid`, `RAG_CHUNK_SIZE = 384`,
`RAG_CHUNK_OVERLAP = 48` and `HYBRID_WEIGHTS = (0.5, 0.5)` in `config.py`.

### Neighbouring chunks (run D)

| Run | Command (from `backend/`) | Date (UTC) | Commit | Platform |
|---|---|---|---|---|
| D | `python -m evals.run --suite retrieval --check-thresholds --output-dir evals/results/20261108-retrieval-neighbors` | 2026-11-09 04:03 | `ee740c1` | macOS 26.5 arm64, Python 3.13.14 |

Recall and MRR count the source document; the model needs the chunk that holds
the answer. In run A, hybrid retrieval found the source document in the top 5
for 0.907 of the questions, but only 0.875 had the answer in a top-5 chunk. All
7 questions in that gap ask for the discharge date of a two-page discharge
summary. Page 2 matched: its header repeats the summary number, and "Discharge"
starts three of its lines. Page 1, which holds the date, was BM25's first result
for all 7 questions but was not in the vector search's top 20, so reciprocal
rank fusion ranked it below the top 5.

Since `ee740c1`, every ranked chunk brings `RAG_NEIGHBOR_CHUNKS = 1` chunk before
and after it from the same document, in reading order (`NeighborRetriever` in
`services/rag_index.py`). The ranking itself does not change, so run D gives
exactly run A's recall, MRR and grid. What the model is sent at the API's
default `top_k=5`:

| Mode | Answer in top 5 (ranked chunks only) | Answer in top 5 + neighbours | Chunks sent per question (mean) |
|---|---|---|---|
| vector | 0.625 | 0.653 | 5.80 |
| hybrid | 0.875 | **0.907** | 5.76 |

Hybrid gains the 7 discharge-date questions and loses none, so every question
whose source document is in the top 5 now has its answer in context. The
remaining 20 misses were identifier questions whose source document is not
retrieved at all (fixed by exact identifier matches, run E below). The cost is 15% more chunks per question on average (5 for
142 of the 216 questions, up to 10 when several hits come from multi-page
documents). In this dataset only the 12 discharge summaries have more than one
page, so long, many-page documents would add more.

The 12 discharge-date questions, asked again through the API path
(`python -m evals.run --suite rag-answer --question q-020 ... --question q-226`
with all 12 ids, 2026-11-09 04:06 UTC, commit `3fdf96b`, Groq
`openai/gpt-oss-120b`): 11 of 12 correct, each citing the summary, and all 7
that were refusals in the full rag-answer run below are now answered correctly.
The twelfth (`q-122`) is a document-level miss in both runs: its summary is not
retrieved at all. That is one run of 12 questions, not a new full-run accuracy.

### Exact identifier matches (run E)

| Run | Command (from `backend/`) | Date (UTC) | Commit | Platform |
|---|---|---|---|---|
| E | `python -m evals.run --suite retrieval --check-thresholds --output-dir evals/results/20261109-retrieval-exact-ids` | 2026-11-09 20:09 | `6f4061d` | macOS 26.5 arm64, Python 3.13.14 |

After run D, 20 questions still missed their source document in the top 5.
All 20 name an invoice, medical report, discharge summary or policy number
("Which hospital issued invoice INV-3023?"). A diagnostic on the same index
(2026-11-09, `9096194`) showed that BM25 ranked the source document first for
all 20, scoring 1.4 to 2.5 times the next document's chunk, while the vector search
ranked it 11th to 20th or not in its top 20 at all. Reciprocal rank fusion
keeps only ranks: a chunk ranked first by BM25 alone scores 0.5/61, less than
a chunk that both lists rank around 5th (0.5/65 + 0.5/65), so BM25's margin
was lost.

Since `6f4061d`, hybrid retrieval puts the chunks that contain every
document identifier named in the question ahead of the fused ranking
(`RAG_EXACT_IDENTIFIERS`, `KeywordRetriever.identifier_matches` in
`services/rag_index.py`). An identifier is a token that joins letters and
digits with `-`, `.` or `/` (`INV-3023`, `POL-2026-45039`), so dates, amounts
and plain words never count. When more than `top_k` chunks contain the
identifiers, they do not single out a document and nothing is pinned. Vector
mode is unchanged.

The rule for keeping it, written down before run E: no question style may
lose recall@5, MRR or answer-in-context against the same configuration
without the step ("hybrid, fusion only", which the suite now reports next to
it and which reproduces run D exactly).

| Mode | Recall@1 | Recall@3 | Recall@5 | MRR@10 | Answer in top 5 + neighbours |
|---|---|---|---|---|---|
| hybrid, fusion only (run D) | 0.648 | 0.843 | 0.907 | 0.756 | 0.907 |
| hybrid with exact identifiers | 0.870 | 0.995 | **1.000** | 0.930 | **1.000** |

By style (recall@1 / recall@5 / MRR), fusion only → with exact identifiers:
identifier (96) 0.500 / 0.792 / 0.608 → 1.000 / 1.000 / 1.000; descriptive
(72) and paraphrase (48) unchanged (0.736 / 1.000 / 0.866 and 0.812 / 1.000 /
0.887; they name a patient, not a document number). No question ranks lower
than before. Mean chunks sent per question 5.76 → 5.73.

The 20 questions, asked again through the API path against Groq
(`python -m evals.run --suite rag-answer --question q-001 ... --question q-214`
with all 20 ids, 2026-11-09 20:12 UTC, commit `c17b570`,
`openai/gpt-oss-120b`): 20 of 20 correct, each citing its source document
(citation precision 1.000), $0.00024 per question. In the full rag-answer run
below all 20 were refusals. That is one run of 20 questions, not a new
full-run accuracy.

How much this says: the step was designed after looking at these 20
failures, and the dataset is its best case. Every identifier is printed
exactly once per document and is unique to it, and no question names an
identifier of a different document. Real uploads can have OCR errors in
identifiers (no exact match, so ordinary ranking decides) or identifiers
quoted by several documents (more than `top_k` matches, so nothing is
pinned; fewer, and they all go first). Read the 1.000 as "the identifier
path no longer drops what BM25 found", not as production recall.

### OCR (runs B and C, identical)

72 pages from 60 documents.

| Path | CER mean | CER median | CER p90 | CER max | WER mean | Field values recovered verbatim |
|---|---|---|---|---|---|---|
| text layer (PyMuPDF) | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 1.000 |
| scanned (Tesseract 5.5.0 and 5.3.4) | 0.0005 | 0.0000 | 0.0014 | 0.0041 | 0.0039 | 0.966 |

Character errors on these mild scans are rare, but every miss lands on the
diagnosis line: 15 of the 60 scans do not reproduce the printed diagnosis
(description and ICD-10 code) character for character, which matters because
extraction copies that field. OCR took 1.8 s per page in run B and 1.7 s in run C.

### Classification (runs A and B, identical)

Keyword classifier (the path used whenever `OPENAI_API_KEY` is unset,
including the Groq deployment): **accuracy 1.000, macro F1 1.000** on the 60
text-layer documents. Every invoice, medical report, discharge summary and
policy summary gets its own class.

Until commit `fcb47d1` the application had no class for insurance policies:
accuracy was 0.800 and macro F1 0.750, because all 12 policy summaries were
predicted `claim_form` (they share "policyholder" and "coverage" with the
claim-form keywords). The fix adds `policy_document` with policy vocabulary
(deductible, coinsurance, premium, coverage period and similar) and moves those
two terms out of the claim-form list.

Read the 1.000 with care: the keyword lists were revised with these documents
in view, and the documents come from a few fixed templates, so this shows that
the rules separate the classes, not how well they generalise. Unit tests
(`tests/test_services/test_classification.py`) add a differently worded policy
certificate and a claim form that names the policyholder. The dataset has no
claim forms, so `claim_form` precision and recall are not measured. The LLM
classifier was not run: the application only uses it with OpenAI, and no key
was configured.

### Risk (runs A and B, identical)

206 claims (86 anomalous, 120 clean), rules only: **PR-AUC 0.805, ROC-AUC
0.844**; mean score 17.79 for anomalous claims and 2.25 for clean ones.

| Flag when score >= | Precision | Recall | F1 | Flagged (true + false positives) |
|---|---|---|---|---|
| 5 | 0.767 | 0.767 | 0.767 | 86 (66 + 20) |
| **15 (`RISK_FLAG_THRESHOLD`: flagged-claims list, medium risk)** | **0.795** | **0.767** | **0.781** | 83 (66 + 17) |
| 25 | 1.000 | 0.477 | 0.646 | 41 (41 + 0) |
| 30 (the flagged-claims list before commit `cb19f1f`) | 1.000 | 0.093 | 0.170 | 8 (8 + 0) |
| 40 | 1.000 | 0.081 | 0.150 | 7 (7 + 0) |
| 50 | 1.000 | 0.023 | 0.045 | 2 (2 + 0) |
| 60 (high risk) | 0.000 | 0.000 | 0.000 | 0 |

Rule weights are 25 (high severity), 15 (medium) and 5 (low), so rule-only
scores here take just the values 0, 5, 15, 25, 30, 40 and 50; a threshold
between two of them flags the same claims as the next one (`summary.md` also
lists 10 and 20).

The matching rule fired for every exact or case/spacing duplicate, cost above
$55,000, discharge before admission, stay over 90 days and missing required
field, and for none of the name-typo duplicates, cost outliers under $50,000,
services dated after discharge or claims missing only optional fields. 16.7%
of clean claims raise at least one rule flag (the expensive and elective
procedures). At 15, all 17 false positives are clean claims whose only finding
is a cost between $50,000 and $150,000, and all 20 missed anomalies score 0:
no rule covers them (7 cost outliers under $50,000, 6 name-typo duplicates, 5
services after discharge, 2 claims missing only optional fields).

### How the flagged-claims threshold was chosen

The flagged-claims list used to start at 30. A single rule finding scores at
most 25, so on rules alone only claims with two findings reached it, and it
held 8 of the 86 anomalous claims. The rule for the new threshold, fixed before
the sweep: the threshold with the highest F1 over every observed rule-based
score, ties going to the higher threshold (fewer claims to review for the same
F1).

15 wins with F1 0.781; the runner-up, 5, flags 3 more clean claims (the
elective-procedure keyword) and no more anomalies. So `RISK_FLAG_THRESHOLD`
defaults to 15 in `config.py`: medium risk and the flagged-claims list start
at 15, which one medium- or high-severity finding reaches, and high risk stays
at 60, where validation also sets the claim's status to `flagged`. A test
(`tests/test_evals/test_runner.py`) fails if the rule stops picking the
configured default, for example after the rule weights change.

Two caveats: the threshold is chosen and measured on the same 206 claims (with
seven distinct scores there is little room to overfit, but it is still an
in-sample choice), and the threshold was chosen on the rules alone; the AI
review, which adds up to 40 points (ai_risk_score x 0.4 x mean flag
confidence), is measured in the next section.

### Risk with the AI review (run F)

All 206 claims scored again with the AI review on: Groq `openai/gpt-oss-120b`,
production settings, free tier. The first run lost 88 claims, so they were
re-run on the same day; every claim has exactly one AI-review score:

| Slice | Command (from `backend/`) | Date (UTC) | Commit | Scored |
|---|---|---|---|---|
| Claims 1-119 | `python -m evals.run --suite risk --llm --output-dir evals/results/20261112-risk-llm` | 2026-11-12 14:47 | `938ba6c` | 118 (rc-005 failed, see below; the other 87 failed on a dropped network connection from 16:22) |
| Claims 120-206 | `python -m evals.run --suite risk --llm --offset 119 --output-dir evals/results/20261112-risk-llm-b` | 2026-11-12 16:31 | `56b6e21` | 87 |
| Claim rc-005 | `python -m evals.run --suite risk --llm --offset 4 --limit 1 --output-dir evals/results/20261112-risk-llm-c` | 2026-11-12 17:33 | `56b6e21` | 1 |

The combined figures come from the per-claim rows of the three `results.json`
files, scored with the suite's own `evals.suites.risk._evaluate`.

| Metric | Rules only (runs A, B) | Rules + AI review |
|---|---|---|
| PR-AUC | 0.805 | **0.883** |
| ROC-AUC | 0.844 | **0.893** |
| Mean score, anomalous / clean | 17.79 / 2.25 | 37.79 / 13.72 |
| At 15 (`RISK_FLAG_THRESHOLD`): precision / recall / F1 | 0.795 / 0.767 / 0.781 | 0.670 / **0.895** / 0.766 |
| At 15: flagged (true + false positives), missed | 83 (66 + 17), 20 | 115 (77 + 38), 9 |
| At 25: precision / recall / F1 | 1.000 / 0.477 / 0.646 | 0.786 / 0.767 / 0.776 |
| At 40: precision / recall / F1 | 1.000 / 0.081 / 0.150 | 0.977 / 0.488 / 0.651 |
| Highest F1 (ties to the higher threshold) | 0.781 at 15 | 0.787 at 21.3 |

The review ranks claims better (PR-AUC +0.078) and finds 11 of the 20
anomalies no rule covers: all 7 services dated after discharge, 5 of the 7
cost outliers under $50,000, 2 of the 4 claims missing only optional fields
and 1 of the 6 name-typo duplicates (a duplicate needs the claim history,
which the review does not see). The cost is false positives: it scores clean
claims 41.4 out of 100 on average, and 19 clean claims with no rule finding
reach 15 on the review alone, so the flagged list grows from 83 to 115
claims for 11 more true anomalies.

`RISK_FLAG_THRESHOLD` stays at 15. The best-F1 threshold with the review on
(21.3) is only 0.021 F1 better, comes from a single run of a sampled model on
the same claims, and the threshold also applies when no AI provider is
configured, where 15 is the measured best.

Tokens and cost: 315 prompt + 304 completion tokens and $0.00023 per claim
(the 87 claims of the second slice; the first slice's `usage` divides its
totals by all 206 claims, including the 88 that failed), latency p50 1.0 s and p95 5.1 s in the
first slice (the free tier's 8,000 tokens-per-minute limit adds waiting on
top). Prices as in Extraction.

The first run found a product bug: rc-005's review came back from Groq as a
400 `json_validate_failed` (the model wrote `"confidence":0":0.4`). The Groq
SDK never retries a 400, so validating that claim failed for the user.
`56b6e21` retries these replies within `LLM_MAX_RETRIES` (default 1) in JSON
mode, which also covers extraction; in the re-run two replies hit it and both
succeeded on the retry.

Caveats: one run per claim, so the AI scores carry sampling noise; synthetic
claims; the review prompt was not changed for this run.

### Extraction

Text-layer PDFs only (Tesseract was not installed on this machine, so the
scanned variant was skipped), all 60 documents, Groq `openai/gpt-oss-120b`
with the production settings (JSON mode, temperature 0, `GROQ_REASONING_EFFORT`
default), free tier, `python -m evals.run --suite extraction` from `backend/`.
A failed request is scored as a document with no fields.

| Run | Commit | Date (UTC) | Micro P / R / F1 | All 11 fields exact | Failed requests | Latency p50 / p95 | Cost per document |
|---|---|---|---|---|---|---|---|
| Before | `67727d9` | 2026-11-02 18:52 | 1.000 / 0.912 / 0.954 | 0.700 | 10 | 800 ms / 4.6 s | $0.00017 |
| After | `98533fc` | 2026-11-03 20:33 | 1.000 / 0.973 / 0.986 | 0.900 | 1 | 821 ms / 21.4 s | $0.00019 |

The first run found a product bug: 7 of the 12 policy summaries came back as
`{}` (the model's reasoning: "This is policy document, not claim"), so the
upload failed and the policy number and policyholder were lost. The prompt
described every upload as a claim document; `98533fc` names the document types
and says that a policy document's policyholder is the `patient_name`. All 12
policy summaries then succeeded. The other failures were 3 provider errors in
the first run and 1 request timeout in the second, which also accounts for the
second run's p95. Cost uses $0.15 / $0.60 per million input/output tokens
(Groq list price, checked 2026-11-01).

Caveats: the prompt change was written after looking at the failures on this
dataset, so the second run is not an independent test of it; each figure is a
single run on 60 synthetic documents; the machine was under heavy load, so the
latencies are only indicative. On the held-out set, the prompt from
`98533fc` reaches micro F1 0.947 (run I, [Extraction on the held-out
set](#extraction-on-the-held-out-set)).

#### Field descriptions in the Groq prompt (runs P and Q)

| Run | Command (from `backend/`) | Date (UTC) | Commit | Platform |
|---|---|---|---|---|
| P | `python -m evals.run --suite extraction --output-dir evals/results/20261203-extraction-fielddesc` | 2026-12-03 08:04 | `1015fde` | macOS 27.2.1 arm64, Python 3.13.14 |
| Q | `python -m evals.run --suite extraction --output-dir evals/results/20261203-extraction-master` | 2026-12-03 08:13 | `19b96d3` | macOS 27.2.1 arm64, Python 3.13.14 |

Until `1015fde`, the Groq request named the eleven keys without saying what
they mean: the descriptions ("Healthcare provider NPI or ID" for
`provider_id`, for example) were only in the OpenAI tool definition. Run I on
the held-out set brought this up ([Extraction on the held-out
set](#extraction-on-the-held-out-set)). `1015fde` builds the OpenAI tool and
the Groq prompt from one table of descriptions, and the Groq prompt now lists
every key with its description. The descriptions are the existing ones, word
for word, and the OpenAI request is byte for byte the same as before.

P measures the fix. Q runs `master` without it, nine minutes later, as a
same-day baseline: a month separates P from the 11-03 run, and Groq can change
the model behind a name. Both ran on a clean tree with the settings above (60
text-layer PDFs, JSON mode, temperature 0, `GROQ_REASONING_EFFORT` `low`,
free tier).

| Metric | 11-03, `98533fc` | Q, `master` | P, with the descriptions |
|---|---|---|---|
| Micro precision / recall / F1 | 1.000 / 0.973 / 0.986 | 1.000 / 0.996 / 0.998 | 1.000 / 0.996 / **0.998** |
| Expected values missed (of 444) | 12 | 2 | 2 |
| All 11 fields exact | 0.900 | 0.900 (54 / 60) | 0.933 (56 / 60) |
| Failed requests | 1 | 0 | 0 |
| Latency p50 / p95 | 821 ms / 21.4 s | 2.5 s / 6.0 s | 3.7 s / 6.4 s |
| Prompt + completion tokens per document | not recorded | 497 + 194 | 613 + 177 |
| Cost per document | $0.00019 | $0.00019 | $0.00020 |

Per field, where Q and P differ (lenient recall / strict exact match).
Precision is 1.000 for every field in both runs, and the other eight fields
are 1.000 / 1.000 in both:

| Field | Q, `master` | P, with the descriptions | What changed |
|---|---|---|---|
| `diagnosis` | 1.000 / 0.933 | 1.000 / 0.950 | 4 diagnoses gained their ICD-10 code ("Acute appendicitis (K35.80)"); 3 others came back code first ("E11.9 Type 2 diabetes mellitus without complications") |
| `hospital_name` | 1.000 / 1.000 | 0.979 / 0.983 | one medical report (`doc-045`) came back without the clinic's name and address, which its header prints without a label |
| `hospital_address` | 0.958 / 0.967 | 0.979 / 0.967 | the 2 addresses Q missed were found and `doc-045`'s was lost; `doc-005`'s came back as 8605 for 8606 Emily Mews |

What this shows:

- On the main set the descriptions change nothing the lenient comparison
  counts: both runs found 442 of the 444 values and added none, and only
  which 2 were missed moved. Exact match is two documents higher with the
  descriptions, but 12 values on 10 documents changed between the runs, in
  both directions. With one run each of a model that is not deterministic,
  that gain cannot be told apart from sampling.
- The main set cannot show the benefit. Main-set documents print every field
  except the hospital's name and address after a label ("Policy number:",
  "Provider ID:", "Diagnosis:"), so the key names are enough, and none of run
  I's failures (a member ID with no policy label, a diagnosis inside a
  sentence, a letter dated after the stay) happens here. P is a check that
  nothing regressed. The failures the fix targets are on the held-out set,
  where any test of it is now in-sample: in run R below, the descriptions
  remove most of them but leave 19 of 30 policy numbers empty.
- Q sends the same prompt as the 11-03 run and scores higher, with no failed
  request; the 11-03 run lost one document to a request timeout, which counts
  every field of that document as missed. Its per-document results were not
  kept, so its misses cannot be compared one by one.
- The lenient address comparison accepted `doc-005`'s wrong house number
  (8605 for 8606), so P's recall counts one wrong value as found. Q copied it
  correctly. Strict exact match catches it.

Code that differs between the 11-03 run and Q, on the extraction path, its
scoring or its dependencies: JSON-validation retries (`56b6e21`, not
triggered in P or Q), request tracing (`7313eb2`, which wraps the client and
leaves the request as it was), the validation helpers moved into functions
(`c5d8352`, same behaviour), `--offset` (`3082ef1`; without it the suite
takes the same 60 documents) and the held-out set with a render directory
per dataset (`22a2196`, `92f2c96`, `a1128bb`; the main set's ground truth is
unchanged, and its text layer still reads back exactly). `99b6022` changed
the rag-answer matcher only. `groq` 0.37.1, `langchain-groq` 1.1.3 and
PyMuPDF 1.27.2.3 are pinned as they were at `98533fc`; the updates since
(fastembed, Pillow, nltk, OpenTelemetry, `mcp`) are not on this path. P
differs from Q only in `1015fde`.

Caveats: one run each, nine minutes apart; latency includes the Groq SDK's
waits on the free tier's 8,000 tokens-per-minute limit (each run also logged
3 refusals that the harness retried after 10 s), so it is not comparable with
the 11-03 figures; the 116 extra prompt tokens per document are the
descriptions. P used 47,442 tokens and Q 41,472, of the free tier's 200,000
a day; neither met the daily limit.

### RAG answers

All 228 questions (216 answerable, 12 unanswerable), Groq
`openai/gpt-oss-120b` with the production settings, hybrid retrieval, top 5
chunks of 384 tokens, free tier. The free tier's daily token limit does not
cover 228 questions in one day, so the set ran in two slices with the same
application code (the commits between them change only the eval matcher,
docs and the `--offset` flag):

| Slice | Command (from `backend/`) | Date (UTC) | Commit | Failed requests |
|---|---|---|---|---|
| Questions 1-120 | `python -m evals.run --suite rag-answer --limit 120` | 2026-11-05 14:12 | `9724486` | 0 |
| Questions 121-228 | `python -m evals.run --suite rag-answer --offset 120` | 2026-11-07 14:55 | `3082ef1` | 1 (a dropped connection, not scored) |

| Metric | 1-120 | 121-228 | All 227 scored |
|---|---|---|---|
| Answer accuracy | 0.914 (106 / 116) | 0.838 (83 / 99) | **0.879 (189 / 215)** |
| Answer accuracy when the source document was retrieved | 0.991 (106 / 107) | 0.933 (83 / 89) | 0.964 (189 / 196) |
| Source document retrieved (top 5) | 0.922 | 0.899 | 0.912 (196 / 215) |
| Answers that cite a source document | 0.914 | 0.838 | 0.879 (189 / 215) |
| Citation precision | 1.000 | 1.000 | 1.000 |
| Unanswerable questions answered with the refusal, citing nothing | 4 / 4 | 8 / 8 | 12 / 12 |
| Tokens and cost per question | 1,228 + 57, $0.00022 | 1,194 + 57, $0.00021 | |

The "all" column adds up the per-question rows of the two runs'
`results.json` files (written with `--output-dir evals/results/20261105-rag-answer`
and `evals/results/20261107-rag-answer`; gitignored like every run), so each
count is the sum of the two slices' counts. By question style: descriptive
1.000 (72 / 72), paraphrase 1.000 (48 / 48), identifier 0.726 (69 / 95).

The first slice's accuracy is its own figure (0.897) after re-scoring the
recorded answers with the matcher from `99b6022`: the model wrote two
correct discharge dates with non-breaking hyphens (`2026‑06‑15`), which the
date matcher did not read. No other answer changed.

**Where the misses come from.** All 26 misses are refusals ("The indexed
documents do not contain that information"); no answer gave a wrong value.
19 are questions whose source document was not in the top 5 (the
identifier-style retrieval misses the retrieval suite already reports;
exact identifier matches, run E above, fix them). The
other 7 are all "On what date was the patient in discharge summary DS-…
discharged?". A retrieval-only check on the 12 discharge-date questions
(same index and retriever, no model calls, 2026-11-07 at `3082ef1`) showed
that each of the 7 retrieved only the summary's page 2, whose header repeats
the summary number and whose text repeats the word "Discharge", while the
date is on page 1. In all 5 cases where page 1 was retrieved, the model
answered correctly. So "source document retrieved" overstates what the model
saw: retrieval is scored per document, and these failures are chunk-level
retrieval misses, not refusals with the answer in context. Page headers
competing with body chunks is what the neighbouring chunks (run D, above)
fix: the 7 questions are answered correctly once page 1 is sent along with
page 2, and the 19 document-level misses (plus `q-122`, a discharge-date
question whose summary was not retrieved) once exact identifier matches pin
the named document (run E). Both slices were re-run with both fixes on
2026-11-22 and 2026-11-23 (below).

A 10-question probe at `2ce91df`, before `9724486`, found that only 1 of 9
answers carried a citation: gpt-oss cites excerpts as `【1】` instead of the
requested `[1]`, and the parser read only square brackets, so the API and UI
showed answers without sources. `9724486` rewrites those markers to `[n]`.

Caveats: one run per question on synthetic documents, only 12 unanswerable
questions; latency is not reported because the client's own retries on
free-tier rate limits are inside the timed call, and the second slice also
ran over an unreliable Wi-Fi connection.

#### Questions 1-120 again, with neighbouring chunks and identifier matches

| Command (from `backend/`) | Date (UTC) | Commit | Failed requests |
|---|---|---|---|
| `python -m evals.run --suite rag-answer --limit 120 --output-dir evals/results/20261122-rag-answer` | 2026-11-22 23:51 | `200009b` | 0 |

Same questions, model and settings as the 11-05 slice; the application
changes since then are the neighbouring chunks (`ee740c1`), the exact
identifier matches (`6f4061d`) and the retry of JSON-validation failures
(`56b6e21`, which the rag-answer path does not use).

| Metric | 11-05 at `9724486` | 11-22 at `200009b` |
|---|---|---|
| Answer accuracy | 0.914 (106 / 116) | **1.000 (116 / 116)** |
| Source document retrieved (top 5) | 0.922 | 1.000 |
| Answers that cite a source document | 0.914 | 1.000 |
| Citation precision | 1.000 | 1.000 |
| Unanswerable questions answered with the refusal, citing nothing | 4 / 4 | 4 / 4 |
| Tokens and cost per question | 1,228 + 57, $0.00022 | 1,326 + 59, $0.00023 |

Every answer that was a refusal on 11-05 is now correct, and no answer that
was correct became wrong. The answers were checked against the reference
values by hand for the changed questions and a random sample. The extra ~100
prompt tokens per question are the neighbouring chunks (about 5.8 chunks per
question instead of 5).

Caveats: both fixes were designed after looking at failures on this same
dataset, so this is an in-sample result, not an independent test; the
documents are synthetic and every identifier question names a unique,
exactly spelled document number, the best case for identifier matching; one
run per question.

#### Questions 121-228 again, and all 228 with both fixes

| Command (from `backend/`) | Date (UTC) | Commit | Failed requests |
|---|---|---|---|
| `python -m evals.run --suite rag-answer --offset 120 --output-dir evals/results/20261123-rag-answer` | 2026-11-23 15:09 | `33b2bd0` | 1 (`q-215`, an unanswerable question; a dropped connection, not scored) |

`33b2bd0` differs from `200009b` (the 11-22 slice) only in this README, so
both slices ran the same application code. Same model and settings as the
11-07 slice.

| Metric | 121-228, 11-07 at `3082ef1` | 121-228, 11-23 at `33b2bd0` | All 228, fixes (11-22 + 11-23) |
|---|---|---|---|
| Answer accuracy | 0.838 (83 / 99) | **1.000 (100 / 100)** | **1.000 (216 / 216)** |
| Source document retrieved (top 5) | 0.899 | 1.000 | 1.000 (216 / 216) |
| Answers that cite a source document | 0.838 | 1.000 | 1.000 |
| Citation precision | 1.000 | 1.000 | 1.000 |
| Unanswerable questions answered with the refusal, citing nothing | 8 / 8 | 7 / 7 | 11 / 11 |
| Tokens and cost per question | 1,194 + 57, $0.00021 | 1,312 + 60, $0.00023 | |

The 17 questions that changed are all identifier questions: 16 refusals on
11-07 (7 discharge dates, 4 invoice hospitals, 2 examining physicians,
2 invoice totals and 1 policy deductible) plus `q-204`, the request that dropped on 11-07. Each new
answer was checked by hand against its reference value, and no answer that
was correct on 11-07 became wrong. `q-215` was refused correctly on 11-07;
it is the one question with no scored answer under the fixes.

Caveats: the same as for questions 1-120 above. This is an in-sample result
on synthetic documents with exactly spelled identifiers, one run per
question, and only 12 unanswerable questions (11 scored). It shows that the
two retrieval fixes close every gap this dataset exposed; it does not show
the same accuracy on real documents. On the held-out set, 0.898 of the 108
answerable questions are scored correct (runs J to O, [RAG answers on the
held-out set](#rag-answers-on-the-held-out-set)).

The rest, with a key:

```bash
python -m evals.run --suite extraction            # 60 documents x (text PDF, scanned PDF): 120 requests
python -m evals.run --suite rag-answer            # 228 questions: 228 requests (or --limit/--offset slices)
python -m evals.run --suite risk --llm --limit 50 # rules + AI review on 50 claims
```

Groq's free tier limits requests and tokens per minute and per day; the
suites wait and retry when rate-limited, and `--limit` keeps a run small.

## Held-out set

The results above are in-sample for three choices: the keyword lists
(`fcb47d1`), the exact identifier matches (`6f4061d`) and the neighbouring
chunks (`ee740c1`) were all designed after looking at failures on the main
set. The held-out set measures the same suites on documents and questions
that none of them has seen.

For extraction it is no longer held out. The field descriptions in the Groq
prompt (`1015fde`, [runs P and Q](#field-descriptions-in-the-groq-prompt-runs-p-and-q))
were added because of run I's misses on this set, so run I is the last
out-of-sample extraction figure, and it measures the prompt before that fix.
An extraction run on this set with the fix in place is in-sample (run R
below), and measuring extraction out of sample again needs a new held-out
set. Retrieval, classification and the RAG answers are unaffected: nothing
was changed because of their held-out results.

### What it contains

`evals/dataset/heldout.py` builds it with the main generator's helpers and
ground-truth schema from its own seed (`HELDOUT_SEED = 58219`), but everything
a reader sees is new: people, hospitals, insurers, diagnoses, field labels,
section order, the disclaimer and the question wording. A unit test checks
that no person, organisation, field label, heading or question template of
the main set appears in it.

- **30 documents** from 12 patient episodes: the main set's four families,
  each in two layouts, one of them prose.

  | Family (class) | Layouts |
  |---|---|
  | 12 invoices (`invoice`) | itemized statement with the charges first and the patient's details last; billing letter |
  | 6 medical reports (`medical_report`) | SOAP clinic note; specialist's consultation letter to the referring doctor |
  | 6 discharge summaries (`discharge_summary`) | two-page discharge record with the dates and medicines on page 2; one-page letter to the family doctor |
  | 6 policy documents (`policy_document`) | certificate of coverage; plan letter |

- **Document numbers** in the three shapes billing and records systems use:
  digits only (8-digit account numbers on statements, 7-digit encounter
  numbers on discharge letters), letters and digits without a separator
  (visit numbers such as `V72506137` on SOAP notes; member IDs such as
  `LWK84277659`, printed on every document of the patient) and references
  with separators (`HB/2026/32069` on billing letters, `OPD/26/6563` on
  consultation letters, `IP-26-39192` on discharge records). Phone numbers
  use the 555-0100 to 555-0199 range, and no number has the shape of an NPI
  or an SSN.
- **114 questions** (`data/heldout/qa.json`): 48 identifier, 36 descriptive
  and 24 paraphrase questions, with the main set's definitions of the three
  styles, and 6 unanswerable ones about facts no held-out document states (a
  prompt-payment discount, late-payment interest, a weight, a blood type, a
  premium).

The JSON is committed and the PDFs render on demand into
`data/generated/text/heldout/` and `data/generated/scanned/heldout/`;
`python -m evals.dataset.generate --check` covers both sets. The templates
were written with the keyword lists and the retrieval code in view, so the set
is not blind: they were written to differ from the main set, committed in
`92f2c96` before any suite ran on them, and not changed afterwards.

### Runs G and H

| Run | Command (from `backend/`) | Date (UTC) | Commit | Platform |
|---|---|---|---|---|
| G | `python -m evals.run --suite retrieval --suite classification --check-thresholds --output-dir evals/results/20261128-main` | 2026-11-28 08:45 | `a1128bb` | macOS 27.2.1 arm64, Python 3.13.14 |
| H | `python -m evals.run --dataset heldout --suite retrieval --suite classification --output-dir evals/results/20261128-heldout` | 2026-11-28 08:46 | `a1128bb` | macOS 27.2.1 arm64, Python 3.13.14 |

Both runs use the same code, production settings and scoring; only the
documents and questions differ. Run G met the main-set thresholds of both
suites and reproduced run E exactly (every metric, and the rank of each of the 216
questions), with classification as in runs A and B. Run H repeated with
`--check-thresholds` at `fb6491c` (2026-11-28 08:51 UTC) gave the same rank
for every question and the same classification.

### Retrieval on the held-out set

108 answerable questions over 30 documents. Every held-out page fits in one
384-token chunk, so the index has 33 chunks against the main set's 72, and a
top-5 list covers 5 of 33 chunks instead of 5 of 72. That makes recall@5
easier to reach on this set, so the vector-only rows are not comparable
between the sets.

| Mode | Set | Recall@1 | Recall@3 | Recall@5 | MRR@10 | Answer in context |
|---|---|---|---|---|---|---|
| vector | main (G) | 0.449 | 0.616 | 0.653 | 0.553 | 0.653 |
| vector | held-out (H) | 0.389 | 0.611 | 0.704 | 0.524 | 0.704 |
| hybrid, fusion only | main (G) | 0.648 | 0.843 | 0.907 | 0.756 | 0.907 |
| hybrid, fusion only | held-out (H) | 0.630 | 0.880 | 0.889 | 0.749 | 0.889 |
| hybrid, the default | main (G) | 0.870 | 0.995 | **1.000** | 0.930 | **1.000** |
| hybrid, the default | held-out (H) | 0.732 | 0.935 | **0.935** | 0.825 | **0.935** |

"Answer in context" is the answer as printed in the top 5 chunks plus their
neighbours, which is what the model is sent.

By question style (recall@1 / recall@5 / MRR):

| Style (main / held-out questions) | Main, hybrid | Held-out, vector | Held-out, fusion only | Held-out, hybrid |
|---|---|---|---|---|
| identifier (96 / 48) | 1.000 / 1.000 / 1.000 | 0.083 / 0.542 / 0.280 | 0.438 / 0.792 / 0.603 | 0.667 / 0.896 / 0.773 |
| descriptive (72 / 36) | 0.736 / 1.000 / 0.866 | 0.694 / 0.833 / 0.757 | 0.833 / 0.944 / 0.888 | 0.833 / 0.944 / 0.888 |
| paraphrase (48 / 24) | 0.812 / 1.000 / 0.887 | 0.542 / 0.833 / 0.664 | 0.708 / 1.000 / 0.833 | 0.708 / 1.000 / 0.833 |

Identifier questions by the shape of the number they name (questions whose
source document is in the top 5, counted from run H's per-question rows):

| Number | Questions | Vector | Fusion only | Hybrid |
|---|---|---|---|---|
| digits only (account, encounter) | 15 | 11 | 15 | 15 |
| with a separator (`HB/2026/…`, `OPD/26/…`, `IP-26-…`) | 18 | 7 | 13 | **18** |
| letters and digits without a separator (visit number, member ID) | 15 | 8 | 10 | 10 |

The exact identifier step carries over to reference formats the main set
does not have, slashes included: it lifts 5 questions from 6th, 7th or
outside the top 10 to first, and no question ranks lower than without it. It
cannot help with numbers that join letters and digits without a separator,
because `identifier_tokens` only counts tokens with a `-`, `.` or `/`.

**The 7 misses** (source document not in the top 5). The BM25 and vector
ranks come from a diagnostic on the same index and retrievers (2026-11-28,
`a1128bb`); the fused rank is run H's.

| Question | Style, source | BM25 | Vector (top 20) | Fused |
|---|---|---|---|---|
| hq-022 Which clinician saw the patient on visit V98169142? | identifier, SOAP note | 2 | 20 | 7 |
| hq-025 Which clinician saw the patient on visit V72506137? | identifier, SOAP note | 2 | not in top 20 | not in top 10 |
| hq-043 Which clinician saw the patient on visit V91754094? | identifier, SOAP note | 1 | not in top 20 | not in top 10 |
| hq-101 How large is the deductible for member ID LWK67634571? | identifier, plan letter | 1 | 18 | 7 |
| hq-111 How large is the deductible for member ID LWK84277659? | identifier, plan letter | 1 | 17 | 7 |
| hq-012 What out-of-pocket limit does Sarah Mueller's plan letter give? | descriptive, plan letter | 1 | 16 | 7 |
| hq-015 What do the charges in Jacqueline Miller's billing letter come to? | descriptive, billing letter | 1 | 13 | 7 |

All 7 are the failure run E described: BM25 puts the source document first
or second, the vector search 13th or lower, and reciprocal rank fusion, which
keeps only ranks, places it 7th or below. On the main set the exact
identifier step removed this failure because every number had a separator;
here 5 of the misses name a number without one, and 2 name only the patient.
The SOAP notes are the hardest case: the question's "clinician" does not
occur in them (they say "Seen ... by"), so BM25 itself ranks a discharge
record above two of them.

Neighbouring chunks change nothing here (answer in context 0.935 with and
without them): every page is one chunk, and every discharge-record question
has its answer on page 2, which also carries the patient's name and the
admission number. This set does not test that fix.

The grid in `summary.md` agrees with the main set on chunk size and disagrees
on fusion weights. Vector-only answer-in-top-5 is again best at 384 and 512
tokens (0.704, against 0.685 at 256 and 0.518 at 128). But hybrid 0.3/0.7 and
0.2/0.8 reach recall@5 0.982 at 384 tokens without lowering any style's MRR
below vector-only on this set, whereas on the main set 0.3/0.7 lowers
paraphrase MRR to 0.828 (vector-only 0.835), which is why the rule in [How the
retrieval default was chosen](#how-the-retrieval-default-was-chosen) rejected
it. The defaults stay as they are: choosing the weights on this set would
make it in-sample.

### Classification on the held-out set

Keyword classifier on the 30 text-layer documents: **accuracy 0.767 (23 of
30), macro F1 0.771**, against 1.000 and 1.000 on the main set (run G).

| Class | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| medical_report | 0.429 | 0.500 | 0.462 | 6 |
| invoice | 1.000 | 0.917 | 0.957 | 12 |
| discharge_summary | 1.000 | 0.500 | 0.667 | 6 |
| policy_document | 1.000 | 1.000 | 1.000 | 6 |

By layout: itemized statements 6 of 6, billing letters 5 of 6, SOAP notes 0
of 3, consultation letters 3 of 3, discharge records 3 of 3, discharge letters
0 of 3, certificates of coverage 3 of 3 and plan letters 3 of 3. The misses,
with the keyword hits counted on the same text:

- **SOAP notes → `other`** (3): no keyword of any class occurs. The notes say
  "clinic visit note", "assessment", "BP" and "pulse"; the medical-report
  list looks for phrases such as "medical report", "examination", "findings"
  and "physician".
- **Discharge letters → `medical_report`** (3): the only discharge keyword is
  "admitted" (the letters say "went home", not "discharged"), and the
  signature "Attending physician" matches "physician" (one letter also
  mentions an MRI). A tie goes to the first class in the keyword table,
  `medical_report`.
- **One billing letter → `medical_report`**: "charges" (invoice), "claim
  number" (claim form) and "examination", from the line item "Otoscopic
  examination", score one point each, and the tie again goes to
  `medical_report`.

The correct predictions are thinner than the accuracy suggests: 4 of the 5
correct billing letters score one point for invoice and one for claim form and
win only on table order, and each consultation letter matches a single
keyword ("examination"). The policy vocabulary added in `fcb47d1` carries
over: every policy document scores 3 to 7 policy keywords. The keyword lists
were not changed.

### Runs I to O

| Run | Command (from `backend/`) | Date (UTC) | Commit | Platform |
|---|---|---|---|---|
| I | `python -m evals.run --dataset heldout --suite extraction --output-dir evals/results/20261129-heldout-extraction` | 2026-11-29 08:21 | `c5d8352` | macOS 27.2.1 arm64, Python 3.13.14 |
| J | `python -m evals.run --dataset heldout --suite rag-answer --limit 40 --output-dir evals/results/20261129-heldout-rag-answer-001-040` | 2026-11-29 08:23 | `c5d8352` | macOS 27.2.1 arm64, Python 3.13.14 |
| K | `python -m evals.run --dataset heldout --suite rag-answer --offset 40 --limit 40 --output-dir evals/results/20261129-heldout-rag-answer-041-080` | 2026-11-29 08:32 | `c5d8352` | macOS 27.2.1 arm64, Python 3.13.14 |
| L | `python -m evals.run --dataset heldout --suite rag-answer --offset 80 --limit 10 --output-dir evals/results/20261129-heldout-rag-answer-081-090` | 2026-11-29 08:40 | `c5d8352` | macOS 27.2.1 arm64, Python 3.13.14 |
| M | `python -m evals.run --dataset heldout --suite rag-answer --offset 90 --limit 10 --output-dir evals/results/20261129-heldout-rag-answer-091-100` | 2026-11-29 08:42 | `c5d8352` | macOS 27.2.1 arm64, Python 3.13.14 |
| N | `python -m evals.run --dataset heldout --suite rag-answer --offset 100 --limit 2 --output-dir evals/results/20261129-heldout-rag-answer-101-102` | 2026-11-29 08:44 | `c5d8352` | macOS 27.2.1 arm64, Python 3.13.14 |
| O | `python -m evals.run --dataset heldout --suite rag-answer --offset 102 --output-dir evals/results/20261129-heldout-rag-answer-103-114` | 2026-11-29 13:13 | `c5d8352` | macOS 27.2.1 arm64, Python 3.13.14 |

The free tier's daily token limit set the slices. Run I used about 23,500
tokens and each question about 1,700, so the slices shrank as the limit came
closer. A first attempt at questions 103 to 114 (the command of run O) was
stopped at 08:47 UTC before it answered anything: Groq refused its first
question on the daily limit ("Limit 200000, Used 199281"), and the harness
would have retried each of the 12 questions for three and a half minutes
before recording an error. That attempt wrote no results. Run O repeated it
at 13:13 UTC, once the limit had recovered, and logged no rate-limit refusal.

All of them call Groq `openai/gpt-oss-120b` on the free tier with the
production settings, as the main-set runs did: JSON mode at temperature 0 for
extraction, hybrid retrieval with the top 5 chunks of 384 tokens for answers,
and the default `GROQ_REASONING_EFFORT` (`low`). `c5d8352` is the `master`
commit that contains the held-out set, and no code was changed for these
runs. Runs I, J and O ran on a clean tree. K to N record uncommitted changes
because this README was being edited while they ran; it was the only changed
file, and no suite reads it. Since the main-set LLM runs, the extraction path
has gained the retry of JSON-validation failures (`56b6e21`, not triggered in
run I) and request tracing (`7313eb2`); the answer path only the tracing. The
rag-answer runs read the embedding model from a local copy of the same files
(`FASTEMBED_CACHE_PATH`). As for every run, the result files are gitignored.

### Extraction on the held-out set

Run I covers the 30 text-layer PDFs. The scanned variants were skipped, as in
the main-set runs, because Tesseract is not installed here. As in the Groq
deployment, the model is told the keyword classifier's document class, so the
7 documents that classifier gets wrong on this set (above) went out with the
wrong class.

| Metric | Main set, 60 documents (`98533fc`, 2026-11-03) | Held-out, 30 documents (I) |
|---|---|---|
| Micro precision / recall / F1 | 1.000 / 0.973 / 0.986 | 0.952 / 0.943 / **0.947** |
| All 11 fields exact | 0.900 | 0.200 (6 / 30) |
| All 11 fields right with the lenient comparison | not recorded | 0.633 (19 / 30) |
| Failed requests | 1 | 0 |
| Latency p50 / p95 | 821 ms / 21.4 s | 880 ms / 5.5 s |
| Cost per document | $0.00019 | $0.00022 (549 prompt + 235 completion tokens) |

Fields with precision or recall below 1.000 on the held-out set. The other
six (claim number, patient name, treatment cost, hospital name, and the
admission and discharge dates) have both at 1.000; their exact match is 1.000
too, except for patient name (0.733) and hospital name (0.900), where the
differences are formatting (below).

| Field | Precision | Recall | Exact match | Errors |
|---|---|---|---|---|
| `policy_number` | 0.962 | 0.833 | 0.833 | 4 missing, 1 wrong |
| `diagnosis` | 1.000 | 0.833 | 0.367 | 4 missing |
| `hospital_address` | 1.000 | 0.917 | 0.933 | 2 missing |
| `provider_id` | 0.667 | 1.000 | 0.800 | 6 extra |
| `date_of_service` | 0.850 | 0.944 | 0.867 | 3 extra, 1 missing |

**The misses** (10 wrong or extra values and 12 missed ones, on 11 of the 30
documents; from run I's per-document rows):

- *A member ID filed as `provider_id`* (the 6 extra values and 4 of the 5
  policy-number errors). No held-out document prints "policy number": the
  plan's number is a "member ID", "member" or "ID", where every main-set
  document prints "Policy number:". On 5 of the 6 billing letters and 1 of
  the 3 plan letters the model put the member ID into `provider_id`. Two of
  those letters also have it in `policy_number`; two billing letters and the
  plan letter leave `policy_number` empty, and one billing letter (`ho-026`)
  fills it with the hospital's own reference, `HB/2026/86048`. The fifth
  error is an itemized statement (`ho-030`) that leaves it empty. Possibly
  related, but not tested, because testing it means changing the prompt: the
  Groq request names the eleven keys without describing them. The
  descriptions (`provider_id`: "Healthcare provider NPI or ID") are only in
  the OpenAI tool definition in `services/extraction_service.py`. Since
  `1015fde` the Groq prompt carries them too; that change was made because of
  this run (see [runs P and Q](#field-descriptions-in-the-groq-prompt-runs-p-and-q)
  and, in-sample, [run R](#after-the-field-description-fix-run-r-in-sample)).
- *A diagnosis inside a sentence* (4 missing). The billing letter gives it
  only in prose ("... treated you for cerebral infarction, unspecified
  (I63.9)"), and 4 of the 6 came back without one. The consultation and
  discharge letters also give it in prose, and all 6 of theirs were found.
- *The letter's date as the date of service* (3 extra). All 3 discharge
  letters came back with `date_of_service` set to the date at the top of the
  letter, for example 2026-04-11 for a stay from April 1 to 8. The ground
  truth has no date of service for a discharge summary in either set, and the
  discharge records came back without one. The keyword classifier labels these
  letters `medical_report`, and the model is told so; whether that is the
  cause is not tested.
- *Itemized statements* (2 addresses, 1 date of service, 1 policy number).
  Both statements from Moonrake Point Hospital came back without the address
  that their header prints after "Patient Financial Services |"; the other
  four statements print theirs the same way, and all four were found. One of
  the two (`ho-030`) also lost the member ID and the date of service, which
  the ground truth gives as the first service date (2026-07-12); the statement
  prints a date on each charge line and the stay as 7/12/2026 to 7/17/2026.

The strict comparison also counts formatting, and the model mostly copies the
printed form: the patient comes back as "MORROW, LISA" from 8 of the 9
documents that print the name that way (the itemized statements and discharge
records), the diagnosis code-first ("I50.9 Heart failure, unspecified") or
without its code on 15 documents, and the SOAP notes' hospital name with its
"- Primary Care Clinic" suffix (3). The lenient comparison accepts all of
these, which is why all-11-exact falls to 0.200 while recall is 0.943.

What carries over: no request failed, and all 6 policy documents came back
with fields, so the policy-document fix (`98533fc`) holds on two new layouts.
Every claim number, total, patient name, hospital name and admission and
discharge date matches with the lenient comparison, including totals that
appear only in a sentence.

Caveats: one run on 30 synthetic documents with 210 expected values, so one
value moves recall by about 0.005; the latencies are indicative only (the
machine was shared with other jobs, and the timed call includes the Groq
SDK's own wait after a rate-limit reply); cost uses $0.15 / $0.60 per million
input / output tokens.

#### After the field-description fix (run R, in-sample)

| Run | Command (from `backend/`) | Date (UTC) | Commit | Platform |
|---|---|---|---|---|
| R | `python -m evals.run --dataset heldout --suite extraction --output-dir evals/results/20261203-heldout-extraction-fielddesc` | 2026-12-03 10:30 | `1015fde` | macOS 27.2.1 arm64, Python 3.13.14 |

**R is a re-run after a fix informed by this set, not a held-out score.**
`1015fde` was made because of run I's misses, so R shows what the field
descriptions do to those misses on the documents that prompted them, and
nothing about documents the fix was not designed around. Same settings and
text-layer PDFs as run I, on a clean tree.

| Metric | I, `c5d8352` (held out) | R, `1015fde` (in-sample) |
|---|---|---|
| Micro precision / recall / F1 | 0.952 / 0.943 / 0.947 | 0.989 / 0.867 / 0.924 |
| Wrong or extra values / expected values missed (of 210) | 10 / 12 | 2 / 28 |
| All 11 fields exact | 0.200 (6 / 30) | 0.067 (2 / 30) |
| All 11 fields right with the lenient comparison | 0.633 (19 / 30) | 0.267 (8 / 30) |
| Failed requests | 0 | 0 |
| Prompt + completion tokens per document | 549 + 235 | 665 + 211 |
| Cost per document | $0.00022 | $0.00023 |

Fields below 1.000 precision or recall in either run (precision / recall /
exact match):

| Field | I | R |
|---|---|---|
| `policy_number` | 0.962 / 0.833 / 0.833 | 1.000 / **0.367** / 0.367 |
| `diagnosis` | 1.000 / 0.833 / 0.367 | 1.000 / 1.000 / 0.433 |
| `hospital_address` | 1.000 / 0.917 / 0.933 | 1.000 / 0.875 / 0.900 |
| `provider_id` | 0.667 / 1.000 / 0.800 | 0.923 / 1.000 / 0.967 |
| `date_of_service` | 0.850 / 0.944 / 0.867 | 0.923 / 0.667 / 0.767 |

Run I's misses, with the descriptions (from R's per-document rows):

- *Member IDs filed as `provider_id`*: none (6 in run I). R's one extra
  provider ID is a doctor's name from a billing letter's prose ("Dr. Timothy
  Doyle", `ho-025`).
- *Diagnoses inside a sentence*: all found (4 missed in run I).
- *A discharge letter's date as the date of service*: 1 of the 3 letters
  (`ho-008`), against all 3 in run I.
- *But the member ID is now left out of `policy_number` as well*: 19 of the
  30 documents come back without it (5 errors in run I). Only the SOAP notes
  keep all three; no itemized statement, plan letter or consultation letter
  keeps one. The description reads "Insurance policy number (e.g.
  POL-2024-78901)", and the held-out documents print the plan's number as
  "Member ID", "member ID", "member" or "ID"; without the descriptions the
  model filed it as the policy number on 25 documents.
- *Date of service on billed stays*: 4 itemized statements and 2 billing
  letters come back without one (1 in run I). Their ground truth gives the
  first day of the stay, which R does return, as the admission date.
- *Itemized statements* still lose the address printed after "Patient
  Financial Services |": 3 (both Moonrake Point Hospital statements, as in
  run I, and one from Hollyvane Medical Center).

So on the documents that prompted it, the fix trades wrong values for
missing ones: precision 0.952 to 0.989, recall 0.943 to 0.867, F1 0.947 to
0.924. A member ID in `provider_id` is a wrong value that nothing flags; an
empty policy number shows on the claim page and can be corrected there, but
the extraction has lost it. Widening the `policy_number` description to
cover member IDs is the obvious next change, but it would be designed on
this set's misses too, so only a new held-out set can measure it; it is not
part of `1015fde`.

Caveats: one run each of a model that is not deterministic, and R is
in-sample; strict exact match also counts formatting, as in run I
(code-first diagnoses, "HENDERSON, MARIA"); the latencies (p50 3.7 s, p95
7.6 s) include the Groq SDK's waits on the 8,000 tokens-per-minute limit,
and the harness retried one such refusal after 10 s. R used 26,268 tokens and
met no daily limit.

### RAG answers on the held-out set

Runs J to O asked all 114 questions, in dataset order: 108 answerable and 6
unanswerable, with no failed requests. Questions 1 to 102 were asked between
08:23 and 08:45 UTC, and 103 to 114 at 13:13 UTC, after the daily limit had
recovered (above). Retrieval behaved as in run H: the 7 answerable questions
whose source document is not in the top 5 are exactly run H's 7 misses, so
the source document is retrieved for 0.935 of the questions in both.

| Metric | Main set, all 228 with both fixes (11-22 and 11-23) | Held-out, all 114 (J to O) |
|---|---|---|
| Answer accuracy | 1.000 (216 / 216) | **0.898 (97 / 108)** |
| Answer accuracy when the source document was retrieved | 1.000 | 0.960 (97 / 101) |
| Source document retrieved (top 5) | 1.000 (216 / 216) | 0.935 (101 / 108) |
| Answers that cite a source document | 1.000 | 0.917 (99 / 108) |
| Citation precision | 1.000 | 0.980 |
| Unanswerable questions answered with the refusal, citing nothing | 11 / 11 | 6 / 6 |
| Tokens and cost per question | 1,326 + 59 and 1,312 + 60, $0.00023 | 1,652 + 66, $0.00029 |

By question style: identifier 0.896 (43 / 48), descriptive 0.917 (33 / 36)
and paraphrase 0.875 (21 / 24), against 1.000 for each on the main set. The
prompts are longer because the held-out pages are longer: 964 characters on
average, against 696.

**The misses** (11, from the per-question rows):

- *Source document not retrieved* (7: `hq-012`, `hq-015`, `hq-022`,
  `hq-025`, `hq-043`, `hq-101`, `hq-111`). Every answer is the refusal,
  citing nothing; none gives a wrong value. These are run H's retrieval
  misses: three SOAP-note visit numbers and two member IDs, none with a
  separator, and two descriptive questions that name only the patient (see
  [Retrieval on the held-out set](#retrieval-on-the-held-out-set)).
- *Correct answers that the matcher does not accept* (3: `hq-007`, `hq-019`,
  `hq-073`). All three ask "What were ...'s systolic and diastolic readings
  at the appointment?", and each answer gives the right reading in words, for
  example "133 mm Hg systolic over 91 mm Hg diastolic" for 133/91 mmHg. A text
  answer is matched by finding the expected text in it, here "133/91 mmHg".
  The other 3 questions with this wording and the 6 other blood-pressure
  questions came back in the "x/y mmHg" form and were matched. The matcher was
  left alone, because changing the scoring after reading this set's answers
  would make it in-sample. Counting those 3 answers as correct, the accuracy
  is 0.926 (100 / 108).
- *A refusal with the answer in context* (1: `hq-075`, "On what date does
  Laurie Guzman's discharge letter say the admission began?"). A
  retrieval-only probe with the same index and retriever and no model calls
  ranks the discharge letter first, and its text says "admitted under my care
  on April 28, 2026". The billing letter for the same stay ranks second. This
  is the only wrong answer where the source was in context.

Citation precision is 0.980 because 3 correct answers to discharge-letter
questions cite an invoice for the same stay, which prints the same dates:
`hq-024` cites only the billing letter, and `hq-029` and `hq-071` cite the
letter and an invoice. So every problem that comes from the model rather than
from retrieval or the matcher is on a discharge-letter question: the refusal
above and these 3 citations.

Compared with the main set's first pass (11-05 and 11-07, before the fixes),
where all 26 misses were refusals caused by retrieval, the held-out misses
come from retrieval (7), the matcher (3) and the model (1). None of the 11
misses states a wrong value.

Caveats: one run per question at temperature 0.1 on synthetic documents;
only 6 unanswerable questions; questions 103 to 114 ran four and a half hours
after the rest, with the same commit and settings; latency is not reported,
as on the main set, because the timed call includes the Groq SDK's waits on
the per-minute token limit, which set the pace (a median of about 12.5 s per
request in runs J and K).

### What the held-out numbers mean

- Out of sample, the default retriever puts the source document in the top 5
  for 0.935 of the questions instead of 1.000, and the keyword classifier
  labels 0.767 of the documents correctly instead of 1.000; each figure comes
  from one deterministic run (H). Extraction reaches field F1 0.947 instead
  of 0.986 (I, before the field-description fix that run prompted), and 0.898
  of the answers are scored correct instead of 1.000
  (J to O; 0.926 counting the 3 answers written in words); each of these
  comes from one run of a model
  that is not deterministic.
- The set is small: one question moves recall or answer accuracy by 0.009
  and one document moves classification accuracy by 0.033, and each layout is
  a single template, so all three SOAP notes fail for one reason.
- It is still synthetic and cleanly laid out, and every question still names
  a patient or a document number.
- Do not tune on it. One change has been made because of these misses: the
  field descriptions in the Groq extraction prompt (`1015fde`), so this set is
  now in-sample for extraction (run R). Any other change made in response to
  them (another identifier shape, new keywords, other fusion weights, a
  matcher for blood pressure written in words) needs a new held-out set to be
  measured; on this one its result would be in-sample.
- Not run on it: the OCR suite and the scanned variants for extraction (this
  machine has no Tesseract).

## Thresholds and CI

`.github/workflows/backend-ci.yml` has an "Offline evals" job that installs
Tesseract, starts MongoDB, runs `python -m evals.run --suite offline
--check-thresholds` and uploads the results. `thresholds.json` sets each bound
slightly below the measured value, with more room where the platform matters:
retrieval near-ties shift between machines, and OCR could vary with the
tesseract version (runs B and C agree for 5.5.0 and 5.3.4, the version on CI's
Ubuntu image). Classification needs accuracy 0.98 and macro F1 0.97 (at most
one of the 60 documents misclassified); risk checks PR-AUC, ROC-AUC, and
precision and recall at the configured `RISK_FLAG_THRESHOLD`
(`rules.flagged`); retrieval also checks hybrid answer-in-context with
neighbouring chunks, and gates both the default hybrid retriever (recall@5
and answer-in-context min 0.97, measured 1.000 in run E) and the same
configuration without exact identifier matches (`hybrid_fusion_only`, recall@5
min 0.88 as before), so a regression in fusion cannot hide behind the
identifier step. Runs A and B met every threshold of the suites they ran
(both with `--check-thresholds`), and run C meets the OCR thresholds. A suite
that has thresholds but does not run (for example without tesseract) fails the
check. After an intentional change to the pipeline or the dataset, re-run the
suites and update the thresholds and this file from the new `summary.md`.

The job then runs retrieval and classification on the [held-out
set](#held-out-set) with `--dataset heldout --check-thresholds`, which reads
`thresholds_heldout.json`, even when the main set misses a threshold. Its
bounds sit just below run H: recall@5 0.91 for the default hybrid retriever
(measured 0.935), 0.87 without exact identifier matches (0.889) and 0.68 for
vector search (0.704), identifier recall@5 0.85 (0.896), MRR 0.80 (0.825),
answer-in-context 0.91 (0.935), and classification accuracy 0.73 and macro F1
0.71 (0.767 and 0.771). The recall bounds allow two more questions to miss the
top 5, for platform near-ties; the classification bounds allow one more
misclassified document (0.71 is the lowest macro F1 that a single further error
can give). The repeat of run H at `fb6491c` met every bound. These are
regression floors, not targets: raising them by changing the application would
make the held-out set in-sample.

## Limitations

- The documents are synthetic and cleanly laid out, and every question names
  a patient or document number. Real uploads are messier; treat these numbers
  as regression baselines, not as estimates of production accuracy.
- The scans are mildly degraded, so OCR character error rates are close to
  zero; the verbatim field-recovery rate is the more telling figure.
- Answers are matched by normalised text, amounts and dates, not judged for
  quality by a model.
