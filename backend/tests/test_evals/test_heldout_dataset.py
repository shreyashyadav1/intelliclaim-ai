"""The held-out dataset is deterministic, consistent, fictional, and shares no wording with the main set."""

import json
import re
from collections import Counter

import pytest

from evals.dataset import documents as main_generator
from evals.dataset import render
from evals.dataset.documents import LINE_WIDTH, document_text
from evals.dataset.generate import ground_truth
from evals.dataset.heldout import (
    DISCLAIMER,
    HELDOUT_SEED,
    HOSPITALS,
    INSURERS,
    MAX_LINES_PER_PAGE,
    UNANSWERABLE,
    build_heldout,
)
from evals.paths import DOCUMENTS_FILE, QA_FILE
from models.extraction import CLAIM_FIELDS
from services.ocr_service import DOCUMENT_CLASSES
from utils.pdf_parser import read_pdf


def normalize_whitespace(text: str) -> str:
    return " ".join(text.split())


@pytest.fixture(scope="module")
def heldout():
    files = {path.name: json.loads(content) for path, content in ground_truth("heldout").items()}
    return files["documents.json"]["documents"], files["qa.json"]["questions"]


@pytest.fixture(scope="module")
def main_set():
    return json.loads(DOCUMENTS_FILE.read_text())["documents"], json.loads(QA_FILE.read_text())["questions"]


def _text(documents) -> str:
    return "\n".join(page for doc in documents for page in doc["pages"])


def test_committed_heldout_ground_truth_matches_a_fresh_build():
    """Regenerate with `python -m evals.dataset.generate --dataset heldout` after changing the generator."""
    for path, content in ground_truth("heldout").items():
        assert path.read_text() == content, f"{path.name} is out of date"


def test_the_build_depends_only_on_the_seed():
    assert build_heldout(HELDOUT_SEED) == build_heldout(HELDOUT_SEED)
    assert build_heldout(HELDOUT_SEED)[0] != build_heldout(HELDOUT_SEED + 1)[0]


def test_documents_cover_four_families_in_two_templates_each(heldout):
    documents, _ = heldout
    assert len(documents) == 30
    assert Counter(doc["kind"] for doc in documents) == {
        "invoice": 12, "medical_report": 6, "discharge_summary": 6, "policy_summary": 6,
    }
    assert Counter(doc["template"] for doc in documents) == {
        "itemized_statement": 6, "billing_letter": 6, "soap_note": 3, "consult_letter": 3,
        "discharge_record": 3, "discharge_letter": 3, "coverage_certificate": 3, "plan_letter": 3,
    }
    assert {doc["document_class"] for doc in documents} <= set(DOCUMENT_CLASSES)
    assert {doc["document_class"] for doc in documents if doc["kind"] == "policy_summary"} == {"policy_document"}
    assert all(set(doc["fields"]) == set(CLAIM_FIELDS) for doc in documents)
    assert [doc["id"] for doc in documents] == [f"ho-{n:03d}" for n in range(1, 31)]
    assert all(doc["filename"] == f"{doc['id']}.pdf" for doc in documents)
    assert len({doc["patient"] for doc in documents}) == 12


def test_printed_field_values_appear_in_the_document(heldout):
    for doc in heldout[0]:
        text = normalize_whitespace(document_text(doc))
        for name, value in doc["printed"].items():
            assert (value is None) == (doc["fields"][name] is None), (doc["id"], name)
            if value is not None:
                assert normalize_whitespace(str(value)) in text, (doc["id"], name)


def test_every_answerable_question_is_answered_by_its_source_document(heldout):
    documents, questions = heldout
    by_id = {doc["id"]: doc for doc in documents}
    assert [q["id"] for q in questions] == [f"hq-{n:03d}" for n in range(1, len(questions) + 1)]
    assert Counter(q["style"] for q in questions if q["answerable"]) == {
        "identifier": 48, "descriptive": 36, "paraphrase": 24,
    }
    assert sum(not q["answerable"] for q in questions) == 6
    corpus = normalize_whitespace(_text(documents)).lower()
    for question in questions:
        (source,) = question["source_document_ids"]
        text = normalize_whitespace(document_text(by_id[source]))
        if question["answerable"]:
            assert normalize_whitespace(question["answer_text"]) in text, question["id"]
        else:  # about a fact that no held-out document states
            assert question["answer"] is None and question["answer_text"] is None
            assert UNANSWERABLE[by_id[source]["template"]][1] not in corpus, question["id"]


def test_identifier_questions_name_their_document_number(heldout):
    documents, questions = heldout
    by_id = {doc["id"]: doc for doc in documents}
    for question in questions:
        doc = by_id[question["source_document_ids"][0]]
        names_reference = doc["reference"] in question["question"]
        assert names_reference == (question["style"] == "identifier"), question["id"]
        if not names_reference:
            assert doc["patient"] in question["question"], question["id"]


def test_nothing_is_shared_with_the_main_set(heldout, main_set):
    """Different people, organisations, disclaimer, field labels, headings and question wording."""
    (documents, questions), (main_documents, main_questions) = heldout, main_set
    text, main_text = _text(documents), _text(main_documents)
    assert DISCLAIMER != main_generator.DISCLAIMER
    assert not [name for name in (*main_generator.HOSPITALS, *main_generator.INSURERS) if name in text]
    assert not [name for name in (*HOSPITALS, *(name for name, _ in INSURERS)) if name in main_text]
    main_people = {doc["patient"] for doc in main_documents} | set(re.findall(r"Dr\. (\w+ \w+)", main_text))
    people = {doc["patient"] for doc in documents} | set(re.findall(r"(\w+ \w+), (?:MD|DO)\b", text))
    assert len(people) > 12 and not people & main_people

    lines, main_lines = text.splitlines(), main_text.splitlines()
    main_labels = {line.split(":")[0] + ":" for line in main_lines if re.match(r"[A-Z][\w ()/-]*: ", line)}
    main_headings = {line for line in main_lines if line.isupper() and len(line) > 3}
    assert main_labels and main_headings
    assert not [line for line in lines if any(line.startswith(label) for label in main_labels)]
    assert not main_headings & set(lines)

    def skeleton(question, docs) -> str:
        doc = next(d for d in docs if d["id"] == question["source_document_ids"][0])
        return question["question"].replace(doc["patient"], "{patient}").replace(doc["reference"], "{reference}")

    assert not {skeleton(q, documents) for q in questions} & {skeleton(q, main_documents) for q in main_questions}


def test_identifiers_are_fictional_and_avoid_real_formats(heldout):
    documents, _ = heldout
    text = _text(documents)
    assert all("fictional" in page.lower() for doc in documents for page in doc["pages"])
    assert not re.search(r"\b(?:NPI|SSN|date of birth|DOB)\b", text, re.IGNORECASE)
    phones = re.findall(r"\(\d{3}\) \d{3}-\d{4}", text)
    assert phones and all(re.fullmatch(r"\(\d{3}\) 555-01\d{2}", phone) for phone in phones)
    assert not re.search(r"(?<!\d)\d{9,10}(?!\d)", text)  # nothing shaped like an SSN or an NPI
    providers = {doc["fields"]["provider_id"] for doc in documents} - {None}
    assert providers and all(re.fullmatch(r"PN\d{6}", provider) for provider in providers)


def test_pages_fit_the_page_and_read_back_as_the_ground_truth(heldout, tmp_path):
    for doc in heldout[0]:
        for page in doc["pages"]:
            assert page.isascii(), doc["id"]  # the base-14 Helvetica font cannot draw everything else
            assert len(page.splitlines()) <= MAX_LINES_PER_PAGE, doc["id"]
            assert max(len(line) for line in page.splitlines()) <= LINE_WIDTH, doc["id"]
        pdf = tmp_path / doc["filename"]
        render.render_text_pdf(doc["pages"], pdf)
        paged = read_pdf(str(pdf), max_pages=50)
        assert normalize_whitespace(paged.text) == normalize_whitespace(document_text(doc)), doc["id"]
        assert len(paged.page_starts) == len(doc["pages"]), doc["id"]
