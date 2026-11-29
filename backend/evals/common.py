"""Run context shared by the suites: dataset access, extracted text and run metadata."""

import json
import logging
import os
import platform
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import cached_property
from importlib import metadata
from pathlib import Path
from typing import Any

from evals.dataset.documents import document_text
from evals.paths import BACKEND_DIR, DATASETS, DatasetFiles
from utils.paged_text import PagedText

logger = logging.getLogger("evals")

PACKAGES = (
    "fastembed", "chromadb", "llama-index-core", "llama-index-vector-stores-chroma", "langchain-core",
    "langchain-chroma", "langchain-classic", "langchain-groq", "rank-bm25", "groq",
    "PyMuPDF", "pytesseract", "Pillow", "numpy", "Faker", "RapidFuzz",
)


def skipped(suite: str, reason: str) -> dict[str, Any]:
    logger.warning("%s: skipped - %s", suite, reason)
    return {"suite": suite, "status": "skipped", "reason": reason}


def _git(*args: str) -> str | None:
    try:
        result = subprocess.run(["git", *args], cwd=BACKEND_DIR, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def environment(argv: list[str], dataset: str = "main") -> dict[str, Any]:
    """What produced a run: command, dataset, commit, interpreter and package versions."""
    from utils.pdf_parser import tesseract_available

    versions = {}
    for package in PACKAGES:
        try:
            versions[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            versions[package] = None
    tesseract = None
    if tesseract_available():
        import pytesseract

        tesseract = str(pytesseract.get_tesseract_version())
    status = _git("status", "--porcelain", "--", ".")
    return {
        "command": "python -m evals.run " + " ".join(argv),
        "dataset": dataset,
        "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
        # EVAL_GIT_COMMIT names the commit when the run happens outside a git checkout (e.g. in a container).
        "git_commit": _git("rev-parse", "HEAD") or os.environ.get("EVAL_GIT_COMMIT"),
        "git_dirty": bool(status) if status is not None else None,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "tesseract": tesseract,
        "packages": versions,
    }


@dataclass
class Context:
    """Lazily loaded dataset and derived text, shared by the suites of one run.

    dataset names the ground truth (evals.paths.DATASETS): "main" or "heldout".
    """

    limit: int | None = None
    offset: int = 0
    use_llm: bool = False
    retrieval_mode: str | None = None
    question_ids: tuple[str, ...] = ()
    dataset: str = "main"
    _ocr: dict[str, PagedText] | None = field(default=None, repr=False)
    ocr_seconds: dict[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.dataset not in DATASETS:
            raise ValueError(f"unknown dataset {self.dataset!r}; choose from {', '.join(DATASETS)}")

    @property
    def files(self) -> DatasetFiles:
        return DATASETS[self.dataset]

    def window(self, items: list[Any]) -> list[Any]:
        """The items a run covers: skip the first `offset`, then keep at most `limit`."""
        end = None if self.limit is None else self.offset + self.limit
        return items[self.offset:end]

    def selected_questions(self) -> list[dict[str, Any]]:
        """The questions the rag-answer suite asks: question_ids when given (dataset order), else all."""
        if not self.question_ids:
            return self.questions
        wanted = set(self.question_ids)
        return [question for question in self.questions if question["id"] in wanted]

    @cached_property
    def documents(self) -> list[dict[str, Any]]:
        return json.loads(Path(self.files.documents).read_text())["documents"]

    @cached_property
    def questions(self) -> list[dict[str, Any]]:
        return json.loads(Path(self.files.questions).read_text())["questions"]

    @cached_property
    def risk_claims(self) -> dict[str, Any]:
        if self.files.risk_claims is None:
            raise ValueError(f"the {self.dataset} dataset has no risk claims")
        return json.loads(Path(self.files.risk_claims).read_text())

    @cached_property
    def text_layer(self) -> dict[str, PagedText]:
        """Each document's text as the application reads it from the text PDF."""
        from evals.dataset.render import ensure_rendered, text_pdf_path
        from utils.pdf_parser import read_pdf

        ensure_rendered(self.documents, scanned=False, dataset=self.dataset)
        return {doc["id"]: read_pdf(str(text_pdf_path(doc, self.dataset)), max_pages=50) for doc in self.documents}

    def scanned_text(self) -> dict[str, PagedText]:
        """Each document's text as the application OCRs it from the scanned PDF (needs tesseract)."""
        if self._ocr is None:
            from evals.dataset.render import ensure_rendered, scanned_pdf_path
            from utils.pdf_parser import read_pdf

            ensure_rendered(self.documents, scanned=True, dataset=self.dataset)
            ocr: dict[str, PagedText] = {}
            for position, doc in enumerate(self.documents, start=1):
                started = time.perf_counter()
                ocr[doc["id"]] = read_pdf(str(scanned_pdf_path(doc, self.dataset)), max_pages=50)
                self.ocr_seconds[doc["id"]] = time.perf_counter() - started
                if position % 10 == 0:
                    logger.info("OCR: %d/%d documents", position, len(self.documents))
            self._ocr = ocr
        return self._ocr


__all__ = ["Context", "document_text", "environment", "skipped"]
