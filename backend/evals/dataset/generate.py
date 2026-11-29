"""
Generate the evaluation datasets (run from backend/).

    python -m evals.dataset.generate              write the ground-truth JSON and render the PDFs
    python -m evals.dataset.generate --json-only  only write the JSON
    python -m evals.dataset.generate --check      exit 1 if the committed JSON differs from a fresh build
    python -m evals.dataset.generate --dataset heldout --check   the same, for one dataset

There are two datasets: the main set (documents, questions and risk claims in
evals/data/) and the held-out set (documents and questions in
evals/data/heldout/, built from different templates by heldout.py). Without
--dataset, both are written or checked. The JSON files are committed. The
PDFs and their scanned variants are too large to commit: they are rendered
into evals/data/generated/ on demand, and the suites render them when missing.
"""

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any

from evals.dataset.documents import SEED, build_documents
from evals.dataset.heldout import HELDOUT_SEED, build_heldout
from evals.dataset.risk_claims import build_risk_claims
from evals.paths import (
    DATA_DIR,
    DATASETS,
    DOCUMENTS_FILE,
    HELDOUT_DOCUMENTS_FILE,
    HELDOUT_QA_FILE,
    QA_FILE,
    RISK_CLAIMS_FILE,
)


def _dump(data: Any) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _main_files() -> dict[Path, str]:
    documents, questions = build_documents(SEED)
    return {
        DOCUMENTS_FILE: _dump({"seed": SEED, "documents": documents}),
        QA_FILE: _dump({"seed": SEED, "questions": questions}),
        RISK_CLAIMS_FILE: _dump(build_risk_claims()),
    }


def _heldout_files() -> dict[Path, str]:
    documents, questions = build_heldout(HELDOUT_SEED)
    return {
        HELDOUT_DOCUMENTS_FILE: _dump({"seed": HELDOUT_SEED, "documents": documents}),
        HELDOUT_QA_FILE: _dump({"seed": HELDOUT_SEED, "questions": questions}),
    }


BUILDERS = {"main": _main_files, "heldout": _heldout_files}


def ground_truth(dataset: str = "main") -> dict[Path, str]:
    """A dataset's ground-truth files and their exact contents."""
    return BUILDERS[dataset]()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="compare the committed JSON with a fresh build")
    parser.add_argument("--json-only", action="store_true", help="write the JSON but do not render PDFs")
    parser.add_argument("--dataset", choices=(*BUILDERS, "all"), default="all",
                        help="which dataset to build or check (default: all)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    names = list(BUILDERS) if args.dataset == "all" else [args.dataset]
    files = {name: ground_truth(name) for name in names}
    if args.check:
        drift = [
            str(path.relative_to(DATA_DIR))
            for contents in files.values() for path, content in contents.items()
            if not path.exists() or path.read_text() != content
        ]
        if drift:
            print(f"Ground truth differs from a fresh build: {', '.join(drift)}", file=sys.stderr)
            return 1
        print("Ground truth matches a fresh build.")
        return 0

    for contents in files.values():
        for path, content in contents.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
            print(f"wrote {path.relative_to(DATA_DIR.parent.parent)}")
    if not args.json_only:
        from evals.dataset.render import GENERATED_DIR, ensure_rendered

        for name in names:
            ensure_rendered(json.loads(files[name][DATASETS[name].documents])["documents"], dataset=name)
        print(f"rendered PDFs into {GENERATED_DIR.relative_to(DATA_DIR.parent.parent)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
