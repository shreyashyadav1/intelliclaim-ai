"""Tests for the evaluation runner and the suites (LLM suites run against FakeGroq)."""

import json

import pytest

import evals.dataset.render as render
from config import Settings, settings
from evals import run as runner
from evals.common import Context
from evals.suites import classification, extraction, ocr, rag_answer, risk
from services import llm


@pytest.fixture
def rendered_to_tmp(tmp_path, monkeypatch):
    """Render dataset PDFs into a temporary directory instead of evals/data/generated."""
    monkeypatch.setattr(render, "TEXT_DIR", tmp_path / "text")
    monkeypatch.setattr(render, "SCANNED_DIR", tmp_path / "scanned")
    monkeypatch.setattr(render, "MANIFEST", tmp_path / "manifest.json")
    return tmp_path


@pytest.fixture
def groq_client(monkeypatch, fake_groq):
    """The suites create their own Groq client; hand them the fake."""
    monkeypatch.setattr(llm, "_create_groq_client", lambda: fake_groq)
    return fake_groq


# --- Runner -----------------------------------------------------------------------------------


def test_suite_groups_expand_without_duplicates():
    assert runner.selected_suites(["offline"]) == ["retrieval", "ocr", "classification", "risk"]
    assert runner.selected_suites(["risk", "offline"]) == ["risk", "retrieval", "ocr", "classification"]
    assert runner.selected_suites(["all"])[-2:] == ["extraction", "rag-answer"]


def test_thresholds_fail_on_low_metrics_missing_metrics_and_skipped_suites():
    results = {
        "retrieval": {"status": "ok", "metrics": {"hybrid": {"recall@5": 0.9, "mrr": 0.7}}},
        "ocr": {"status": "skipped", "reason": "tesseract is not installed"},
    }
    thresholds = {
        "_comment": "ignored",
        "retrieval": {"hybrid.recall@5": {"min": 0.95}, "hybrid.mrr": {"min": 0.6}, "vector.mrr": {"min": 0.1}},
        "ocr": {"scanned.cer.mean": {"max": 0.05}},
        "risk": {"rules.pr_auc": {"min": 0.5}},
    }
    failures = runner.check_thresholds(results, thresholds, ["retrieval", "ocr"])
    assert failures == [
        "retrieval: hybrid.recall@5 = 0.9 is below the minimum 0.95",
        "retrieval: metric vector.mrr is missing",
        "ocr: has thresholds but did not run (tesseract is not installed)",
    ]


def test_run_writes_results_and_a_summary(tmp_path, rendered_to_tmp):
    output = tmp_path / "out"
    assert runner.main(["--suite", "classification", "--output-dir", str(output)]) == 0

    results = json.loads((output / "results.json").read_text())
    assert results["run"]["command"] == f"python -m evals.run --suite classification --output-dir {output}"
    assert results["suites"]["classification"]["metrics"]["keyword"]["accuracy"] > 0
    summary = (output / "summary.md").read_text()
    assert "## classification" in summary and "Confusion matrix" in summary


def test_run_exits_1_when_thresholds_are_missed(tmp_path, rendered_to_tmp):
    thresholds = tmp_path / "thresholds.json"
    thresholds.write_text(json.dumps({"classification": {"keyword.accuracy": {"min": 1.01}}}))
    code = runner.main(["--suite", "classification", "--output-dir", str(tmp_path / "out"),
                        "--check-thresholds", str(thresholds)])
    assert code == 1
    assert "FAIL: classification: keyword.accuracy" in (tmp_path / "out" / "summary.md").read_text()


# --- Suites -------------------------------------------------------------------------------------


async def test_classification_keyword_path(rendered_to_tmp):
    result = await classification.run(Context())
    report = result["metrics"]["keyword"]
    assert report["per_class"]["invoice"]["support"] == 24
    assert report["per_class"]["policy_document"]["support"] == 12
    assert report["per_class"]["policy_document"]["recall"] == 1.0
    assert "llm" not in result["metrics"]
    assert result["notes"]


def test_ocr_suite_compares_scans_with_the_text_layer(rendered_to_tmp, monkeypatch):
    import utils.pdf_parser as pdf_parser

    monkeypatch.setattr(pdf_parser, "tesseract_available", lambda: True)
    monkeypatch.setattr(pdf_parser, "_ocr", lambda image: "Unreadable scan with nothing useful in it")
    ctx = Context()
    ctx.__dict__["documents"] = ctx.documents[:3]  # three documents keep the test fast

    result = ocr.run(ctx)

    m = result["metrics"]
    assert m["text_layer"]["cer"]["mean"] == 0.0 and m["text_layer"]["field_values_found"] == 1.0
    assert m["scanned"]["cer"]["mean"] > 0.5 and m["scanned"]["field_values_found"] == 0.0
    assert sum(m["scanned"]["missed_values_by_field"].values()) > 0
    assert "Printed field values not recovered" in "\n".join(ocr.summary(result))


async def test_risk_suite_scores_rules_against_labels(test_db):
    result = await risk.run(Context())
    rules = result["metrics"]["rules"]
    assert result["status"] == "ok"
    assert rules["claims"] == {"scored": 206, "anomalous": 86, "clean": 120, "errors": 0}
    assert rules["rule_detection_rate"]["duplicate/exact"]["rate"] == 1.0
    assert rules["rule_detection_rate"]["duplicate/name_typo"]["rate"] == 0.0
    assert 0 < rules["pr_auc"] <= 1
    assert {"5", "10", "15", "20", "25", "30", "40", "50", "60"} <= set(rules["thresholds"])
    best = rules["best_f1"]
    assert best["f1"] == max(row["f1"] for row in rules["thresholds"].values())
    assert "Highest F1 over every observed score" in "\n".join(risk.summary(result))
    # RISK_FLAG_THRESHOLD's default was chosen by this rule; recalibrate it if the rules change.
    assert best["threshold"] == Settings.model_fields["RISK_FLAG_THRESHOLD"].default
    assert rules["flagged"]["threshold"] == settings.RISK_FLAG_THRESHOLD


async def test_risk_suite_with_ai_review_keeps_each_claims_review(test_db, groq_client):
    ctx = Context(limit=2, use_llm=True)
    groq_client.respond(
        {"risk_flags": [{"type": "billing", "description": "Cost is high for the diagnosis",
                         "severity": "high", "confidence": 0.5}],
         "ai_risk_score": 80, "summary": "Unusual cost."},
        {"risk_flags": [], "ai_risk_score": 0, "summary": "Nothing unusual."},
    )

    result = await risk.run(ctx)

    combined = result["metrics"]["rules_and_ai"]
    assert combined["claims"]["scored"] == 2 and combined["usage"]["requests"] == 2
    first, second = result["details"]["rules_and_ai"]
    assert first["ai_status"] == "completed"
    assert (first["ai_risk_score"], first["ai_confidence"], first["ai_flag_count"]) == (80, 0.5, 1)
    assert second["ai_flag_count"] == 0
    rules_score = {row["id"]: row["score"] for row in result["details"]["rules"]}[first["id"]]
    assert first["score"] == pytest.approx(min(rules_score + 80 * 0.4 * 0.5, 100), abs=0.1)
    assert "Rules + AI review" in "\n".join(risk.summary(result))


async def test_llm_suites_skip_without_a_key():
    for suite in (extraction, rag_answer):
        result = await suite.run(Context())
        assert result["status"] == "skipped"
        assert "GROQ_API_KEY" in result["reason"]


async def test_extraction_suite_scores_fields_tokens_and_cost(rendered_to_tmp, groq_client, monkeypatch):
    import utils.pdf_parser as pdf_parser

    monkeypatch.setattr(pdf_parser, "tesseract_available", lambda: False)
    ctx = Context(limit=2)
    first, second = ctx.documents[:2]
    groq_client.respond(first["fields"], {**second["fields"], "patient_name": "Someone Else"})

    result = await extraction.run(ctx)

    m = result["metrics"]["text_pdf"]
    assert m["documents"] == 2 and m["failures"] == 0
    assert m["per_field"]["policy_number"]["f1"] == 1.0
    assert m["per_field"]["patient_name"]["exact_match"] == 0.5
    assert m["usage"]["prompt_tokens_per_item"] == 100  # FakeGroq reports 100 prompt tokens per request
    assert m["usage"]["cost_usd_per_item"] > 0
    assert m["latency"]["n"] == 2
    assert result["notes"] == ["Scanned PDFs not evaluated: tesseract is not installed."]


async def test_extraction_suite_scores_a_failed_request_as_missing_fields(rendered_to_tmp, groq_client,
                                                                         monkeypatch):
    import utils.pdf_parser as pdf_parser

    monkeypatch.setattr(pdf_parser, "tesseract_available", lambda: False)
    ctx = Context(limit=2)
    groq_client.respond(ctx.documents[0]["fields"], {})  # no recognisable fields: the request fails

    result = await extraction.run(ctx)

    m = result["metrics"]["text_pdf"]
    assert m["failures"] == 1
    assert m["micro"]["precision"] == 1.0 and m["micro"]["recall"] < 0.6
    assert m["per_field"]["policy_number"]["recall"] == 0.5
    assert m["document_exact_match"] == 0.5
    assert "error" in result["details"]["text_pdf"][1]


async def test_rag_answer_suite_scores_answers_citations_and_abstentions(rendered_to_tmp, groq_client):
    ctx = Context(limit=3)
    replies = []
    for question in ctx.questions[:3]:
        replies.append(f"{question['answer_text']} [1]" if question["answerable"] else "Not stated.")
    groq_client.respond(*replies)

    result = await rag_answer.run(ctx)

    m = result["metrics"]
    assert m["questions"]["asked"] == 3 and m["questions"]["errors"] == 0
    assert 0 <= m["answer_accuracy"] <= 1
    assert m["usage"]["requests"] == 3
    rows = result["details"]["questions"]
    assert all("answer" in row for row in rows)


def test_window_skips_offset_items_then_applies_the_limit():
    items = list(range(10))
    assert Context().window(items) == items
    assert Context(limit=3).window(items) == [0, 1, 2]
    assert Context(offset=7).window(items) == [7, 8, 9]
    assert Context(offset=4, limit=3).window(items) == [4, 5, 6]
    assert Context(offset=8, limit=5).window(items) == [8, 9]


@pytest.mark.parametrize("args", [["--offset", "-1"], ["--limit", "0"]])
def test_run_rejects_a_negative_offset_or_an_empty_limit(args, capsys):
    with pytest.raises(SystemExit) as exc:
        runner.main(["--suite", "retrieval", *args])
    assert exc.value.code == 2
    assert "--offset must be 0 or more" in capsys.readouterr().err


async def test_rag_answer_suite_runs_the_slice_after_the_offset(rendered_to_tmp, groq_client):
    ctx = Context(offset=2, limit=2)
    expected = ctx.questions[2:4]
    groq_client.respond(*(f"{q['answer_text']} [1]" if q["answerable"] else "Not stated." for q in expected))

    result = await rag_answer.run(ctx)

    assert [row["id"] for row in result["details"]["questions"]] == [q["id"] for q in expected]
    assert result["config"]["first_question"] == 3 and result["config"]["last_question"] == 4


def test_run_rejects_unknown_question_ids(capsys):
    with pytest.raises(SystemExit) as exc:
        runner.main(["--suite", "rag-answer", "--question", "q-001", "--question", "q-nope"])
    assert exc.value.code == 2
    assert "unknown question id(s): q-nope" in capsys.readouterr().err


async def test_rag_answer_suite_asks_only_the_chosen_questions(rendered_to_tmp, groq_client):
    all_questions = Context().questions
    chosen = (all_questions[5]["id"], all_questions[1]["id"])
    ctx = Context(question_ids=chosen)
    expected = [all_questions[1], all_questions[5]]  # dataset order
    groq_client.respond(*(f"{q['answer_text']} [1]" if q["answerable"] else "Not stated." for q in expected))

    result = await rag_answer.run(ctx)

    assert [row["id"] for row in result["details"]["questions"]] == [q["id"] for q in expected]


# --- The held-out dataset ---------------------------------------------------------------------


def test_context_reads_the_chosen_dataset():
    heldout = Context(dataset="heldout")
    assert len(heldout.documents) == 30 and all(doc["id"].startswith("ho-") for doc in heldout.documents)
    assert all(question["id"].startswith("hq-") for question in heldout.questions)
    assert Context().documents[0]["id"] == "doc-001"
    with pytest.raises(ValueError, match="no risk claims"):
        heldout.risk_claims  # noqa: B018
    with pytest.raises(ValueError, match="unknown dataset"):
        Context(dataset="nope")


def test_run_on_the_heldout_dataset(tmp_path, rendered_to_tmp):
    output = tmp_path / "out"
    assert runner.main(["--dataset", "heldout", "--suite", "classification", "--output-dir", str(output)]) == 0

    results = json.loads((output / "results.json").read_text())
    assert results["run"]["dataset"] == "heldout"
    report = results["suites"]["classification"]["metrics"]["keyword"]
    assert report["per_class"]["invoice"]["support"] == 12
    assert report["per_class"]["policy_document"]["support"] == 6
    assert "- Dataset: heldout" in (output / "summary.md").read_text()
    assert len(list((rendered_to_tmp / "text" / "heldout").glob("ho-*.pdf"))) == 30


def test_run_refuses_the_risk_suite_on_a_dataset_without_claims(capsys):
    with pytest.raises(SystemExit) as exc:
        runner.main(["--dataset", "heldout", "--suite", "offline"])
    assert exc.value.code == 2
    assert "heldout dataset has no risk claims" in capsys.readouterr().err


def test_check_thresholds_defaults_to_the_datasets_own_file(tmp_path, rendered_to_tmp, monkeypatch):
    import dataclasses

    from evals.paths import DATASETS

    thresholds = tmp_path / "thresholds_heldout.json"
    thresholds.write_text(json.dumps({"classification": {"keyword.accuracy": {"min": 1.01}}}))
    monkeypatch.setitem(DATASETS, "heldout", dataclasses.replace(DATASETS["heldout"], thresholds=thresholds))
    output = tmp_path / "out"

    code = runner.main(["--dataset", "heldout", "--suite", "classification", "--output-dir", str(output),
                        "--check-thresholds"])

    assert code == 1
    assert "FAIL: classification: keyword.accuracy" in (output / "summary.md").read_text()


def test_check_thresholds_needs_an_existing_file(tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        runner.main(["--suite", "classification", "--check-thresholds", str(tmp_path / "missing.json")])
    assert exc.value.code == 2
    assert "thresholds file not found" in capsys.readouterr().err


def test_retrieval_suite_runs_on_heldout_documents(rendered_to_tmp):
    from evals.suites import retrieval

    ctx = Context(dataset="heldout")
    ctx.__dict__["documents"] = ctx.documents[:4]  # four documents (fake embeddings) keep the test fast
    kept = {doc["id"] for doc in ctx.documents}
    ctx.__dict__["questions"] = [q for q in ctx.questions if q["source_document_ids"][0] in kept]

    result = retrieval.run(ctx)

    assert result["status"] == "ok"
    assert result["config"]["documents"] == 4
    assert result["config"]["questions"] == sum(q["answerable"] for q in ctx.questions)
    assert {row["id"] for row in result["details"]["questions"]} <= {q["id"] for q in ctx.questions}
    assert 0 <= result["metrics"]["hybrid"]["recall@5"] <= 1
    assert "answerable questions over 4 documents" in "\n".join(retrieval.summary(result))


async def test_llm_and_ocr_suites_run_on_heldout_documents(rendered_to_tmp, groq_client, monkeypatch):
    import utils.pdf_parser as pdf_parser

    monkeypatch.setattr(pdf_parser, "tesseract_available", lambda: False)
    ctx = Context(dataset="heldout", limit=2)
    first, second = ctx.documents[:2]
    groq_client.respond(first["fields"], second["fields"])
    extracted = await extraction.run(ctx)
    assert extracted["metrics"]["text_pdf"]["micro"]["f1"] == 1.0

    questions = ctx.questions[:2]
    groq_client.respond(*(f"{q['answer_text']} [1]" if q["answerable"] else "Not stated." for q in questions))
    answered = await rag_answer.run(ctx)
    assert [row["id"] for row in answered["details"]["questions"]] == [q["id"] for q in questions]

    monkeypatch.setattr(pdf_parser, "tesseract_available", lambda: True)
    monkeypatch.setattr(pdf_parser, "_ocr", lambda image: "Unreadable scan")
    scanned = Context(dataset="heldout")
    scanned.__dict__["documents"] = scanned.documents[:2]
    assert ocr.run(scanned)["metrics"]["text_layer"]["field_values_found"] == 1.0
    assert len(list((rendered_to_tmp / "scanned" / "heldout").glob("ho-*.pdf"))) == 2
