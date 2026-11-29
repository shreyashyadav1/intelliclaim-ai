"""
Run evaluation suites (from backend/).

    python -m evals.run --suite retrieval
    python -m evals.run --suite offline --check-thresholds
    python -m evals.run --suite extraction --limit 20
    python -m evals.run --suite rag-answer --offset 120   # the questions after the first 120
    python -m evals.run --suite rag-answer --question q-069 --question q-131   # chosen questions
    python -m evals.run --dataset heldout --suite retrieval --suite classification

--suite can be repeated; "offline" selects retrieval, ocr, classification
and risk (no API key needed) and "all" adds extraction and rag-answer.
--dataset picks the ground truth: the main set (default) or the held-out
set of differently templated documents, which has no risk claims. Each
run writes results.json and summary.md to evals/results/<UTC timestamp>/
(or --output-dir). With --check-thresholds the exit status is 1 when a
metric in the dataset's thresholds file (evals/thresholds.json, or
evals/thresholds_heldout.json for the held-out set) is out of bounds or a
suite that has thresholds did not run.
"""

import argparse
import asyncio
import importlib
import inspect
import json
import logging
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from evals.common import Context, environment
from evals.paths import DATASETS, RESULTS_DIR

logger = logging.getLogger("evals")

SUITES = {
    "retrieval": "evals.suites.retrieval",
    "ocr": "evals.suites.ocr",
    "classification": "evals.suites.classification",
    "risk": "evals.suites.risk",
    "extraction": "evals.suites.extraction",
    "rag-answer": "evals.suites.rag_answer",
}
OFFLINE = ("retrieval", "ocr", "classification", "risk")
GROUPS = {"offline": OFFLINE, "all": tuple(SUITES)}
DATASET_THRESHOLDS = object()  # --check-thresholds without a file: the chosen dataset's thresholds file


def selected_suites(names: list[str]) -> list[str]:
    chosen: list[str] = []
    for name in names:
        for suite in GROUPS.get(name, (name,)):
            if suite not in chosen:
                chosen.append(suite)
    return chosen


async def run_suite(name: str, ctx: Context) -> dict[str, Any]:
    module = importlib.import_module(SUITES[name])
    logger.info("Running %s", name)
    started = time.perf_counter()
    try:
        result = module.run(ctx)
        if inspect.isawaitable(result):
            result = await result
    except Exception as exc:  # a failing suite must not hide the others' results
        logger.exception("%s failed", name)
        result = {"suite": name, "status": "error", "reason": f"{type(exc).__name__}: {exc}"}
    result["duration_seconds"] = round(time.perf_counter() - started, 1)
    return result


def lookup(metrics: dict[str, Any], path: str) -> Any:
    value: Any = metrics
    for key in path.split("."):
        if not isinstance(value, dict) or key not in value:
            return None
        value = value[key]
    return value


def check_thresholds(results: dict[str, dict], thresholds: dict[str, dict], suites: list[str]) -> list[str]:
    """Failures for every threshold of a selected suite that is not met."""
    failures = []
    for suite, rules in thresholds.items():
        if suite.startswith("_") or suite not in suites:
            continue
        result = results.get(suite, {})
        if result.get("status") != "ok":
            failures.append(f"{suite}: has thresholds but did not run ({result.get('reason', 'not run')})")
            continue
        for path, rule in rules.items():
            value = lookup(result["metrics"], path)
            if not isinstance(value, int | float):
                failures.append(f"{suite}: metric {path} is missing")
            elif "min" in rule and value < rule["min"]:
                failures.append(f"{suite}: {path} = {value} is below the minimum {rule['min']}")
            elif "max" in rule and value > rule["max"]:
                failures.append(f"{suite}: {path} = {value} is above the maximum {rule['max']}")
    return failures


def write_summary(path: Path, env: dict[str, Any], results: dict[str, dict], failures: list[str] | None) -> None:
    lines = [
        f"# Evaluation run {env['started_at']}",
        "",
        f"- Command: `{env['command']}` (from `backend/`)",
        f"- Dataset: {env.get('dataset', 'main')}",
        f"- Commit: `{env['git_commit']}`{' (uncommitted changes)' if env['git_dirty'] else ''}",
        f"- Python {env['python']} on {env['platform']}; tesseract {env['tesseract'] or 'not installed'}",
        "",
    ]
    for name, result in results.items():
        lines += [f"## {name}", ""]
        if result["status"] != "ok":
            lines += [f"**{result['status']}**: {result.get('reason', '')}", ""]
            continue
        module = importlib.import_module(SUITES[name])
        lines += [*module.summary(result), "", f"_Duration: {result['duration_seconds']} s_", ""]
    if failures is not None:
        lines += ["## Thresholds", ""]
        lines += [f"- FAIL: {failure}" for failure in failures] or ["All thresholds met."]
        lines.append("")
    path.write_text("\n".join(lines))


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--suite", action="append", required=True, choices=[*SUITES, *GROUPS],
                        help="suite to run (repeatable)")
    parser.add_argument("--output-dir", type=Path, help="where to write results (default: evals/results/<timestamp>)")
    parser.add_argument("--dataset", choices=tuple(DATASETS), default="main",
                        help="ground truth to evaluate: main (evals/data) or heldout (evals/data/heldout, "
                             "differently templated documents; no risk claims)")
    parser.add_argument("--check-thresholds", nargs="?", type=Path, const=DATASET_THRESHOLDS, metavar="FILE",
                        help="fail when metrics miss the thresholds (default file: the dataset's, "
                             "thresholds.json or thresholds_heldout.json)")
    parser.add_argument("--limit", type=int, help="evaluate only the first N items (LLM suites)")
    parser.add_argument("--offset", type=int, default=0,
                        help="skip the first N items (LLM suites); with --limit, runs a dataset in slices")
    parser.add_argument("--question", action="append", default=[], metavar="ID",
                        help="rag-answer suite: ask only this question (repeatable; ids from the dataset's qa.json)")
    parser.add_argument("--llm", action="store_true", help="risk suite: also score with the AI review (needs a key)")
    parser.add_argument("--retrieval-mode", choices=("vector", "hybrid"),
                        help="rag-answer suite: override RAG_RETRIEVAL_MODE")
    args = parser.parse_args(argv)
    if args.offset < 0 or (args.limit is not None and args.limit < 1):
        parser.error("--offset must be 0 or more and --limit 1 or more")
    suites = selected_suites(args.suite)
    dataset = DATASETS[args.dataset]
    if dataset.risk_claims is None and "risk" in suites:
        parser.error(f"the {args.dataset} dataset has no risk claims: choose suites without risk, "
                     "for example --suite retrieval --suite classification")
    thresholds = dataset.thresholds if args.check_thresholds is DATASET_THRESHOLDS else args.check_thresholds
    if thresholds is not None and not thresholds.exists():
        parser.error(f"thresholds file not found: {thresholds}")
    ctx = Context(limit=args.limit, offset=args.offset, use_llm=args.llm, retrieval_mode=args.retrieval_mode,
                  question_ids=tuple(args.question), dataset=args.dataset)
    unknown = sorted(set(args.question) - {question["id"] for question in ctx.questions})
    if unknown:
        parser.error(f"unknown question id(s): {', '.join(unknown)}")

    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("evals").setLevel(logging.INFO)

    env = environment(argv, args.dataset)
    output = args.output_dir or RESULTS_DIR / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    output.mkdir(parents=True, exist_ok=True)

    async def _run_all() -> dict[str, dict]:
        return {name: await run_suite(name, ctx) for name in suites}

    results = asyncio.run(_run_all())
    failures = None
    if thresholds is not None:
        failures = check_thresholds(results, json.loads(thresholds.read_text()), suites)

    (output / "results.json").write_text(json.dumps({"run": env, "suites": results}, indent=2, default=str) + "\n")
    write_summary(output / "summary.md", env, results, failures)
    print(f"Results written to {output}")
    for name, result in results.items():
        print(f"  {name}: {result['status']}" + (f" ({result.get('reason')})" if result["status"] != "ok" else ""))
    if failures:
        print("Threshold failures:", *failures, sep="\n  ", file=sys.stderr)
        return 1
    if any(result["status"] == "error" for result in results.values()):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
