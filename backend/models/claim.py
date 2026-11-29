"""
IntelliClaim AI - Claim Data Models

Request models for insurance claims.
"""

from enum import StrEnum
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict
from pydantic_core import PydanticCustomError

from models.extraction import CLAIM_FIELDS, MAX_FIELD_LENGTH, normalise_text, parse_cost, parse_date


class ClaimStatus(StrEnum):
    """Possible states of an insurance claim."""
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    FLAGGED = "flagged"


def _is_blank(value: Any) -> bool:
    """null, or text that extraction reads as no value: "", whitespace, "N/A", "unknown" and similar."""
    return value is None or (isinstance(value, str) and normalise_text(value) is None)


def _corrected_text(value: Any) -> str | None:
    if _is_blank(value):
        return None
    text = normalise_text(value)
    if text is None:  # a list, an object or a boolean
        raise PydanticCustomError("claim_text", "Enter the value as text")
    if len(text) > MAX_FIELD_LENGTH:
        raise PydanticCustomError(
            "claim_text_too_long", "Use at most {max_length} characters", {"max_length": MAX_FIELD_LENGTH}
        )
    return text


def _corrected_claim_number(value: Any) -> str:
    text = _corrected_text(value)
    if text is None:
        raise PydanticCustomError(
            "claim_number_required", "A claim keeps its claim number: enter the correct one instead of clearing it"
        )
    return text


def _corrected_cost(value: Any) -> float | None:
    if _is_blank(value):
        return None
    cost = parse_cost(value)
    if cost is None:
        raise PydanticCustomError("claim_amount", "Enter an amount of 0 or more, such as 1250.00 or $1,250.00")
    return cost


def _corrected_date(value: Any) -> str | None:
    if _is_blank(value):
        return None
    parsed = parse_date(value)
    if parsed is None:
        raise PydanticCustomError("claim_date", "Enter a date such as 2026-03-14, 03/14/2026 or Mar 14, 2026")
    return parsed


_Text = Annotated[str | None, BeforeValidator(_corrected_text)]
_Date = Annotated[str | None, BeforeValidator(_corrected_date)]


class ClaimUpdate(BaseModel):
    """Body of PUT /api/claims/{id}: a status decision, corrections to claim fields, or both. All optional.

    The fields are the eleven that extraction fills (models.extraction.CLAIM_FIELDS), coerced
    by the same helpers: text is whitespace-normalised, amounts such as "$1,250.00" are read as
    numbers and rounded to cents, and dates in any format extraction reads are stored as
    YYYY-MM-DD. Where extraction drops a value it cannot read, a correction is rejected (422)
    with a message for that field. null, "" and markers such as "N/A" clear a field, except
    claim_number, which every claim keeps.

    Unknown keys are rejected (422), among them _id, document_ids and the values the server
    computes: risk_score, risk_flags and extraction_confidence. Document links are maintained
    by extraction and deletes, which keep claims.document_ids and documents.claim_id consistent.
    """

    model_config = ConfigDict(extra="forbid")

    status: ClaimStatus | None = None
    policy_number: _Text = None
    claim_number: Annotated[str | None, BeforeValidator(_corrected_claim_number)] = None
    patient_name: _Text = None
    diagnosis: _Text = None
    treatment_cost: Annotated[float | None, BeforeValidator(_corrected_cost)] = None
    hospital_name: _Text = None
    hospital_address: _Text = None
    provider_id: _Text = None
    date_of_service: _Date = None
    date_of_admission: _Date = None
    date_of_discharge: _Date = None

    def field_values(self) -> dict[str, Any]:
        """The claim fields this request sets, None for the ones it clears; status is not one of them."""
        return {name: getattr(self, name) for name in CLAIM_FIELDS if name in self.model_fields_set}
