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
latencies are only indicative.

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
the same accuracy on real documents.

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

### What the held-out numbers mean

- Out of sample, the default retriever puts the source document in the top 5
  for 0.935 of the questions instead of 1.000, and the keyword classifier
  labels 0.767 of the documents correctly instead of 1.000. Each figure comes
  from one deterministic run.
- The set is small: one question moves recall by 0.009 and one document moves
  accuracy by 0.033, and each layout is a single template, so all three SOAP
  notes fail for one reason.
- It is still synthetic and cleanly laid out, and every question still names
  a patient or a document number.
- Do not tune on it. A change made in response to these misses (another
  identifier shape, new keywords, other fusion weights) needs a new held-out
  set to be measured; on this one its result would be in-sample.
- The OCR, extraction and rag-answer suites also accept `--dataset heldout`
  but have not been run on it: this machine has no Tesseract, and the LLM
  suites need a Groq key.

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
