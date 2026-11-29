"""
IntelliClaim AI — Claims Router Tests

Tests CRUD operations, filtering, and pagination on the claims API.
"""

from datetime import UTC, datetime, timedelta

import pytest

import routers.claims as claims_router
from services.claim_service import ClaimChangedError, save_corrections


@pytest.mark.asyncio
async def test_list_claims(async_client):
    """GET /api/claims returns the seeded claims with pagination."""
    response = await async_client.get("/api/claims")
    assert response.status_code == 200

    data = response.json()
    assert "claims" in data
    assert "total" in data
    assert data["total"] == 2
    assert len(data["claims"]) == 2


@pytest.mark.asyncio
async def test_list_claims_with_status_filter(async_client):
    """Status filter narrows the result set."""
    response = await async_client.get("/api/claims?status=approved")
    assert response.status_code == 200

    data = response.json()
    assert all(c["status"] == "approved" for c in data["claims"])


@pytest.mark.asyncio
async def test_list_claims_with_risk_level_filter(async_client):
    """Risk level filter buckets claims correctly."""
    response = await async_client.get("/api/claims?risk_level=high")
    assert response.status_code == 200

    data = response.json()
    for claim in data["claims"]:
        assert claim["risk_score"] >= 60


async def test_risk_level_filter_uses_the_flag_threshold_for_medium(async_client, test_db, monkeypatch):
    from config import settings

    monkeypatch.setattr(settings, "RISK_FLAG_THRESHOLD", 15.0)
    await test_db.claims.insert_one({"_id": "claim-20", "claim_number": "CLM-20", "risk_score": 20.0})

    async def ids(level: str) -> set[str]:
        response = await async_client.get(f"/api/claims?risk_level={level}")
        return {claim["id"] for claim in response.json()["claims"]}

    assert await ids("low") == {"claim-test-001"}  # 5
    assert await ids("medium") == {"claim-20"}
    assert await ids("high") == {"claim-test-002"}  # 65
    assert len(await ids("unknown")) == 3  # unknown levels are ignored


@pytest.mark.asyncio
async def test_list_claims_search(async_client):
    """Search string matches patient name, diagnosis, or claim number."""
    response = await async_client.get("/api/claims?search=Jane")
    assert response.status_code == 200

    data = response.json()
    assert len(data["claims"]) >= 1
    assert any("Jane" in str(claim.get("patient_name", "")) for claim in data["claims"])


@pytest.mark.asyncio
async def test_get_claim_by_id(async_client):
    """GET /api/claims/{id} returns the correct claim."""
    response = await async_client.get("/api/claims/claim-test-001")
    assert response.status_code == 200

    data = response.json()
    assert data["id"] == "claim-test-001"
    assert data["claim_number"] == "CLM-001"
    assert data["patient_name"] == "Jane Smith"


@pytest.mark.asyncio
async def test_get_claim_not_found(async_client):
    """GET /api/claims/{id} returns 404 for unknown ID."""
    response = await async_client.get("/api/claims/nonexistent")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_update_claim(async_client):
    """PUT /api/claims/{id} updates claim fields."""
    response = await async_client.put(
        "/api/claims/claim-test-001",
        json={"status": "rejected", "treatment_cost": 9999.00},
    )
    assert response.status_code == 200

    data = response.json()
    assert data["status"] == "rejected"
    assert data["treatment_cost"] == 9999.00


@pytest.mark.asyncio
async def test_delete_claim(async_client):
    """DELETE /api/claims/{id} removes the claim."""
    response = await async_client.delete("/api/claims/claim-test-001")
    assert response.status_code == 200

    # Verify it's gone
    response = await async_client.get("/api/claims/claim-test-001")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_get_claim_documents(async_client):
    """GET /api/claims/{id}/documents returns associated documents."""
    response = await async_client.get("/api/claims/claim-test-001/documents")
    assert response.status_code == 200

    data = response.json()
    assert "documents" in data
    assert len(data["documents"]) >= 1


# --- Search input is matched literally ---------------------------------------


@pytest.mark.parametrize(
    ("term", "expected_total"),
    # Both seeded diagnoses contain a literal "(" such as "(E11.9)".
    [("(", 2), ("(E11.9)", 1), ("[a-", 0), ("*", 0), ("\\", 0)],
)
async def test_search_with_regex_metacharacters_matches_literally(async_client, term, expected_total):
    response = await async_client.get("/api/claims", params={"search": term})
    assert response.status_code == 200
    assert response.json()["total"] == expected_total


async def test_search_wildcard_is_not_interpreted(async_client):
    """'.*' used to match every claim because it was passed to $regex unescaped."""
    response = await async_client.get("/api/claims", params={"search": ".*"})
    assert response.status_code == 200
    assert response.json()["total"] == 0


async def test_search_is_case_insensitive_substring(async_client):
    response = await async_client.get("/api/claims", params={"search": "diabetes"})
    assert [c["id"] for c in response.json()["claims"]] == ["claim-test-001"]


async def test_search_length_is_capped(async_client):
    response = await async_client.get("/api/claims", params={"search": "x" * 101})
    assert response.status_code == 422


# --- PUT uses the ClaimUpdate model --------------------------------------------


@pytest.mark.parametrize(
    "key",
    ["_id", "id", "document_ids", "evil", "risk_score", "risk_flags", "extraction_confidence", "corrections",
     "risk_score_stale", "treatment_costs"],
)
async def test_update_claim_rejects_unknown_protected_and_computed_keys(async_client, test_db, key):
    before = await test_db.claims.find_one({"_id": "claim-test-001"})
    response = await async_client.put("/api/claims/claim-test-001", json={key: "hijacked", "status": "rejected"})

    assert response.status_code == 422
    assert [error["loc"] for error in response.json()["detail"]] == [["body", key]]
    assert await test_db.claims.find_one({"_id": "claim-test-001"}) == before  # the valid status was not applied
    assert await test_db.claims.find_one({"_id": "hijacked"}) is None


@pytest.mark.parametrize(
    "body",
    [
        {"status": "totally-approved"},
        {"treatment_cost": -5},
        {"treatment_cost": "a lot"},
        {"treatment_cost": True},
        {"date_of_service": "15/01/2024"},
        {"date_of_admission": "2024-02-30"},
        {"patient_name": ["Jane"]},
        {"hospital_address": "x" * 301},
        {"claim_number": ""},
    ],
)
async def test_update_claim_rejects_invalid_values(async_client, body):
    response = await async_client.put("/api/claims/claim-test-001", json=body)
    assert response.status_code == 422


async def test_update_claim_normalises_dates(async_client):
    response = await async_client.put("/api/claims/claim-test-001", json={"date_of_service": " 2024-02-03 "})
    assert response.status_code == 200
    assert response.json()["date_of_service"] == "2024-02-03"


@pytest.mark.parametrize("body", [{}, {"status": None}])
async def test_update_claim_with_no_fields_is_rejected(async_client, body):
    response = await async_client.put("/api/claims/claim-test-001", json=body)
    assert response.status_code == 400
    assert response.json() == {"detail": "No updatable fields were provided"}


async def test_update_claim_not_found(async_client):
    response = await async_client.put("/api/claims/nonexistent", json={"status": "approved"})
    assert response.status_code == 404


async def test_update_claim_duplicate_claim_number_is_a_bad_request(async_client, test_db):
    before = await test_db.claims.find_one({"_id": "claim-test-001"})
    response = await async_client.put("/api/claims/claim-test-001", json={"claim_number": "CLM-002"})
    assert response.status_code == 400
    assert "already used" in response.json()["detail"]
    assert await test_db.claims.find_one({"_id": "claim-test-001"}) == before


# --- Reviewer corrections ------------------------------------------------------------


def _just_now(moment: datetime) -> bool:
    """A timestamp read back from MongoDB (naive, in UTC) that was written during this test."""
    now = datetime.now(UTC).replace(tzinfo=None)
    return now - timedelta(minutes=1) <= moment <= now


async def test_a_correction_records_the_extracted_value_and_when(async_client, test_db):
    response = await async_client.put("/api/claims/claim-test-001", json={"treatment_cost": "$12,080.50"})

    assert response.status_code == 200
    stored = await test_db.claims.find_one({"_id": "claim-test-001"})
    assert stored["treatment_cost"] == 12080.5
    entry = stored["corrections"]["treatment_cost"]
    assert entry["original_value"] == entry["previous_value"] == 12800.0
    assert _just_now(entry["corrected_at"])
    assert list(stored["corrections"]) == ["treatment_cost"]
    assert stored["risk_score_stale"] is True
    assert stored["status"] == "approved"  # a correction is not a decision

    data = response.json()
    assert data["treatment_cost"] == 12080.5
    assert data["risk_score_stale"] is True
    assert data["corrections"]["treatment_cost"] == {
        "original_value": 12800.0,
        "previous_value": 12800.0,
        "corrected_at": entry["corrected_at"].isoformat(),
    }


async def test_a_later_correction_keeps_the_extracted_value(async_client, test_db):
    await async_client.put("/api/claims/claim-test-001", json={"patient_name": "Jane Smyth"})
    await async_client.put("/api/claims/claim-test-001", json={"patient_name": "Janet Smith"})

    stored = await test_db.claims.find_one({"_id": "claim-test-001"})
    assert stored["patient_name"] == "Janet Smith"
    entry = stored["corrections"]["patient_name"]
    assert (entry["original_value"], entry["previous_value"]) == ("Jane Smith", "Jane Smyth")


async def test_restoring_the_extracted_value_removes_the_correction(async_client, test_db):
    await async_client.put("/api/claims/claim-test-001", json={"patient_name": "Jane Smyth"})
    response = await async_client.put("/api/claims/claim-test-001", json={"patient_name": " Jane  Smith "})

    assert response.status_code == 200
    stored = await test_db.claims.find_one({"_id": "claim-test-001"})
    assert stored["patient_name"] == "Jane Smith"
    assert stored["corrections"] == {}
    assert stored["risk_score_stale"] is True  # only validation clears it


async def test_values_equal_to_the_stored_ones_change_nothing(async_client, test_db):
    before = await test_db.claims.find_one({"_id": "claim-test-001"})
    response = await async_client.put(
        "/api/claims/claim-test-001", json={"patient_name": "Jane  Smith", "date_of_service": "01/16/2024"}
    )

    assert response.status_code == 200
    assert await test_db.claims.find_one({"_id": "claim-test-001"}) == before


async def test_clearing_fields_records_their_extracted_values(async_client, test_db):
    response = await async_client.put(
        "/api/claims/claim-test-001", json={"provider_id": None, "hospital_address": "N/A"}
    )

    assert response.status_code == 200
    stored = await test_db.claims.find_one({"_id": "claim-test-001"})
    assert stored["provider_id"] is None
    assert stored["hospital_address"] is None
    assert stored["corrections"]["provider_id"]["original_value"] == "NPI-1234567890"
    assert stored["corrections"]["hospital_address"]["original_value"].startswith("450 Medical Center Dr")
    assert stored["extraction_confidence"] == 0.82  # 9 of the 11 fields have a value


async def test_correcting_a_placeholder_claim_number_records_that_none_was_found(async_client, test_db):
    await test_db.claims.update_one(
        {"_id": "claim-test-001"}, {"$set": {"claim_number": "UNASSIGNED-ABC123", "claim_number_is_placeholder": True}}
    )
    response = await async_client.put("/api/claims/claim-test-001", json={"claim_number": "CLM-001-A"})

    assert response.status_code == 200
    stored = await test_db.claims.find_one({"_id": "claim-test-001"})
    assert stored["claim_number"] == "CLM-001-A"
    assert stored["claim_number_is_placeholder"] is False
    entry = stored["corrections"]["claim_number"]
    assert entry["original_value"] is None and entry["previous_value"] is None


async def test_a_status_change_is_not_a_correction(async_client, test_db):
    response = await async_client.put("/api/claims/claim-test-001", json={"status": "rejected"})

    assert response.status_code == 200
    stored = await test_db.claims.find_one({"_id": "claim-test-001"})
    assert stored["status"] == "rejected"
    assert "corrections" not in stored
    assert "risk_score_stale" not in stored


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"date_of_service": "15/01/2024"}, "Enter a date such as 2026-03-14, 03/14/2026 or Mar 14, 2026"),
        ({"treatment_cost": "about 12k"}, "Enter an amount of 0 or more, such as 1250.00 or $1,250.00"),
        ({"treatment_cost": "-120"}, "Enter an amount of 0 or more, such as 1250.00 or $1,250.00"),
        ({"claim_number": None}, "A claim keeps its claim number: enter the correct one instead of clearing it"),
    ],
)
async def test_a_rejected_correction_names_its_field_and_changes_nothing(async_client, test_db, body, message):
    before = await test_db.claims.find_one({"_id": "claim-test-001"})
    response = await async_client.put("/api/claims/claim-test-001", json=body)

    assert response.status_code == 422
    [error] = response.json()["detail"]
    assert error["loc"] == ["body", next(iter(body))]
    assert error["msg"] == message
    assert await test_db.claims.find_one({"_id": "claim-test-001"}) == before


async def test_a_correction_based_on_an_outdated_read_is_refused(test_db):
    outdated = await test_db.claims.find_one({"_id": "claim-test-001"})
    await test_db.claims.update_one({"_id": "claim-test-001"}, {"$set": {"treatment_cost": 13000.0}})

    with pytest.raises(ClaimChangedError):
        await save_corrections(test_db, outdated, {"treatment_cost": 12500.0})
    assert (await test_db.claims.find_one({"_id": "claim-test-001"}))["treatment_cost"] == 13000.0

    # A concurrent change to another field does not block the correction.
    stored = await save_corrections(test_db, outdated, {"patient_name": "Jane Smyth"})
    assert (stored["patient_name"], stored["treatment_cost"]) == ("Jane Smyth", 13000.0)


async def test_a_lost_race_is_a_conflict(async_client, monkeypatch):
    async def changed_meanwhile(*args, **kwargs):
        raise ClaimChangedError("claim-test-001")

    monkeypatch.setattr(claims_router, "save_corrections", changed_meanwhile)
    response = await async_client.put("/api/claims/claim-test-001", json={"treatment_cost": 12500})

    assert response.status_code == 409
    assert "Reload it and try again" in response.json()["detail"]
