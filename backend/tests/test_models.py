"""Tests for the extraction schema, its coercion helpers and the claim update model that reuses them."""

from datetime import date, datetime

import pytest
from pydantic import ValidationError

from models.claim import ClaimUpdate
from models.extraction import CLAIM_FIELDS, MAX_FIELD_LENGTH, ExtractedClaimFields, clean_text, parse_date


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("  POL-001 ", "POL-001"),
        ("Jane\n  Smith", "Jane Smith"),
        (12345, "12345"),
        (12345.0, "12345"),
        ("N/A", None),
        ("unknown", None),
        ("", None),
        (None, None),
        (True, None),
        (["a"], None),
        ({"a": 1}, None),
    ],
)
def test_clean_text(value, expected):
    assert clean_text(value) == expected


def test_clean_text_truncates_long_values():
    assert len(clean_text("x" * 1000)) == 300


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2024-01-15", "2024-01-15"),
        ("2024-01-15T10:30:00", "2024-01-15"),
        ("2024/01/15", "2024-01-15"),
        ("01/15/2024", "2024-01-15"),
        ("Jan 15, 2024", "2024-01-15"),
        ("15 January 2024", "2024-01-15"),
        (datetime(2024, 1, 15, 9), "2024-01-15"),
        (date(2024, 1, 15), "2024-01-15"),
        ("15/01/2024", None),  # ambiguous day-first dates are not guessed
        ("last week", None),
        (20240115.5, None),
        (None, None),
    ],
)
def test_parse_date(value, expected):
    assert parse_date(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [(28500, 28500.0), ("$28,500.456", 28500.46), ("-10", None), ("free", None), (True, None), (float("nan"), None)],
)
def test_treatment_cost_coercion(value, expected):
    assert ExtractedClaimFields(treatment_cost=value).treatment_cost == expected


def test_unknown_keys_are_dropped():
    fields = ExtractedClaimFields.model_validate({"patient_name": "A", "_id": "x", "status": "approved"})
    assert set(fields.model_dump()) == set(CLAIM_FIELDS)


def test_completeness_is_capped_and_counts_known_fields():
    assert ExtractedClaimFields().completeness() == 0.0
    assert ExtractedClaimFields(patient_name="A").completeness() == 0.09
    full = ExtractedClaimFields.model_validate({name: "2024-01-01" for name in CLAIM_FIELDS} | {"treatment_cost": 1})
    assert full.filled_fields() == 11
    assert full.completeness() == 1.0


# --- Reviewer corrections (ClaimUpdate) ---------------------------------------------------


def test_claim_update_accepts_the_extraction_fields_and_a_status_only():
    assert set(ClaimUpdate.model_fields) == {*CLAIM_FIELDS, "status"}


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ({"patient_name": "  Jane \n Smith "}, {"patient_name": "Jane Smith"}),
        ({"policy_number": 12345}, {"policy_number": "12345"}),
        ({"treatment_cost": "$12,080.456"}, {"treatment_cost": 12080.46}),
        ({"treatment_cost": 0}, {"treatment_cost": 0.0}),
        ({"date_of_service": "Mar 14, 2026"}, {"date_of_service": "2026-03-14"}),
        ({"date_of_admission": "03/14/2026"}, {"date_of_admission": "2026-03-14"}),
        ({"date_of_discharge": " 2026-03-14 "}, {"date_of_discharge": "2026-03-14"}),
        # Values extraction reads as empty clear a field.
        ({"provider_id": None, "diagnosis": "", "hospital_name": "N/A"},
         {"provider_id": None, "diagnosis": None, "hospital_name": None}),
        ({"treatment_cost": " ", "date_of_service": "unknown"}, {"treatment_cost": None, "date_of_service": None}),
        ({"status": "approved"}, {}),
        ({"status": None}, {}),
    ],
)
def test_corrections_are_coerced_like_extraction_output(body, expected):
    assert ClaimUpdate.model_validate(body).field_values() == expected


def test_field_values_lists_only_the_fields_sent():
    update = ClaimUpdate.model_validate({"date_of_service": "2026-03-14", "patient_name": "Ana"})
    assert list(update.field_values()) == ["patient_name", "date_of_service"]  # in CLAIM_FIELDS order


@pytest.mark.parametrize(
    ("body", "error_type"),
    [
        ({"treatment_cost": "about 12k"}, "claim_amount"),
        ({"treatment_cost": -5}, "claim_amount"),
        ({"treatment_cost": True}, "claim_amount"),
        ({"treatment_cost": float("nan")}, "claim_amount"),
        ({"date_of_service": "15/01/2024"}, "claim_date"),
        ({"date_of_service": "2026-02-30"}, "claim_date"),
        ({"date_of_service": ["2026-03-14"]}, "claim_date"),
        ({"patient_name": ["Jane"]}, "claim_text"),
        ({"patient_name": False}, "claim_text"),
        ({"hospital_address": "x" * (MAX_FIELD_LENGTH + 1)}, "claim_text_too_long"),
        ({"claim_number": None}, "claim_number_required"),
        ({"claim_number": "n/a"}, "claim_number_required"),
        ({"risk_score": 0}, "extra_forbidden"),
        ({"_id": "other"}, "extra_forbidden"),
    ],
)
def test_corrections_that_extraction_would_drop_are_rejected(body, error_type):
    with pytest.raises(ValidationError) as caught:
        ClaimUpdate.model_validate(body)
    [error] = caught.value.errors()
    assert error["type"] == error_type
    assert error["loc"] == (next(iter(body)),)
