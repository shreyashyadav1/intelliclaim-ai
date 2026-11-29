"""Filesystem locations used by the evaluation harness."""

from dataclasses import dataclass
from pathlib import Path

EVALS_DIR = Path(__file__).resolve().parent
BACKEND_DIR = EVALS_DIR.parent
DATA_DIR = EVALS_DIR / "data"
GENERATED_DIR = DATA_DIR / "generated"  # rendered PDFs, created on demand (gitignored)
RESULTS_DIR = EVALS_DIR / "results"  # one directory per run (gitignored)
THRESHOLDS_FILE = EVALS_DIR / "thresholds.json"
HELDOUT_THRESHOLDS_FILE = EVALS_DIR / "thresholds_heldout.json"

DOCUMENTS_FILE = DATA_DIR / "documents.json"
QA_FILE = DATA_DIR / "qa.json"
RISK_CLAIMS_FILE = DATA_DIR / "risk_claims.json"

HELDOUT_DIR = DATA_DIR / "heldout"  # differently templated documents (evals/dataset/heldout.py)
HELDOUT_DOCUMENTS_FILE = HELDOUT_DIR / "documents.json"
HELDOUT_QA_FILE = HELDOUT_DIR / "qa.json"


@dataclass(frozen=True)
class DatasetFiles:
    """One dataset's ground truth, and the thresholds that --check-thresholds applies to it by default."""

    documents: Path
    questions: Path
    thresholds: Path
    risk_claims: Path | None = None  # only the main set has risk claims


DATASETS = {
    "main": DatasetFiles(DOCUMENTS_FILE, QA_FILE, THRESHOLDS_FILE, RISK_CLAIMS_FILE),
    "heldout": DatasetFiles(HELDOUT_DOCUMENTS_FILE, HELDOUT_QA_FILE, HELDOUT_THRESHOLDS_FILE),
}
