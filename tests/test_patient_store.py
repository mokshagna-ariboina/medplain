"""Persistence and safety-gate tests for the patient account JSONL repository."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from medplain import patient_store, review


def _verified_record(patient_id: str = "patient-created-1") -> dict[str, object]:
    return {
        "id": patient_id,
        "name": "Lakshmi Devi",
        "dataId": patient_id,
        "language": "te",
        "diagnosis": "Type 2 diabetes",
        "summary_id": "H2S-STORE-1",
        "verified": True,
        "revoked": False,
        "assigned_at": "2026-12-15T09:00:00Z",
        "review_flags": [],
        "english_plan": "Take Metformin 500 mg twice daily.",
        "telugu_plan": "మెట్‌ఫార్మిన్ 500 mg రోజుకు రెండుసార్లు తీసుకోండి.",
        "timetable": [],
        "fridge_sheet": "data:application/pdf;base64,JVBERi0xLjQ=",
    }


def test_read_patient_accounts_missing_returns_empty(tmp_path: Path) -> None:
    assert patient_store.read_patient_accounts(tmp_path / "missing.jsonl") == []


def test_read_and_write_patient_accounts_roundtrip_and_cleans_tmp(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "patient-accounts.jsonl"
    record = _verified_record()

    patient_store.write_patient_accounts([record], path)

    assert path.exists()
    assert not path.with_name(f"{path.name}.tmp").exists()
    loaded = patient_store.read_patient_accounts(path)
    assert loaded == [record]


@pytest.mark.parametrize(
    ("raw_line", "expected_message"),
    [
        ("{bad json\n", "malformed JSON"),
        ('["not-an-object"]\n', "must contain a JSON object"),
    ],
)
def test_read_patient_accounts_rejects_corrupt_lines(
    tmp_path: Path,
    raw_line: str,
    expected_message: str,
) -> None:
    path = tmp_path / "patient-accounts.jsonl"
    path.write_text(raw_line, encoding="utf-8")

    with pytest.raises(ValueError, match=expected_message):
        patient_store.read_patient_accounts(path)


def test_patient_generation_enforces_revocation_and_unreviewed_hold(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(review, "REVIEW_LOG_PATH", tmp_path / "reviews.jsonl")

    revoked = _verified_record("patient-revoked")
    revoked["revoked"] = True
    revoked["revoke_reasons"] = ["Clinician paused release pending lab check."]
    revoked_gen = patient_store.patient_generation(revoked)
    assert revoked_gen["status"] == "failed"
    assert revoked_gen["flags"] == ["Clinician paused release pending lab check."]
    assert "english" not in revoked_gen
    assert "carePlan" not in revoked_gen

    unreviewed_flagged = _verified_record("patient-held")
    unreviewed_flagged["verified"] = False
    unreviewed_flagged["review_flags"] = ["Unused safety instruction: Monitor fever."]
    held_gen = patient_store.patient_generation(unreviewed_flagged)
    assert held_gen["status"] == "failed"
    assert held_gen["flags"] == ["Unused safety instruction: Monitor fever."]
    assert "telugu" not in held_gen


def test_revoke_and_restore_record_missing_returns_false(tmp_path: Path) -> None:
    path = tmp_path / "patient-accounts.jsonl"
    lock = threading.RLock()
    patient_store.write_patient_accounts([_verified_record("p1")], path)

    assert not patient_store.revoke_patient_record(
        path,
        lock,
        patient_id="missing-id",
        clinician="clinician",
        reason="Test",
    )
    assert not patient_store.restore_patient_record(
        path,
        lock,
        patient_id="missing-id",
        clinician="clinician",
    )

    assert patient_store.revoke_patient_record(
        path,
        lock,
        patient_id="p1",
        clinician="clinician",
        reason="Hold while verifying dose",
    )
    stored = patient_store.read_patient_accounts(path)[0]
    assert stored["revoked"] is True
    assert stored["correction_history"][-1]["action"] == "revoked"

    assert patient_store.restore_patient_record(
        path,
        lock,
        patient_id="p1",
        clinician="clinician",
    )
    restored = patient_store.read_patient_accounts(path)[0]
    assert restored["revoked"] is False
    assert "revoke_reasons" not in restored
    assert restored["correction_history"][-1]["action"] == "restored"


def test_soft_delete_tombstone_protects_bundled_blocks_restore_and_retains_history(
    tmp_path: Path,
) -> None:
    path = tmp_path / "patient-accounts.jsonl"
    lock = threading.RLock()
    ready = _verified_record("patient-created-ready")
    ready["plan_json"] = '{"diagnosis_summary":{"text":"T2DM"}}'
    ready["original_plan_json"] = '{"diagnosis_summary":{"text":"T2DM orig"}}'
    ready["correction_history"] = [
        {"timestamp": "2026-12-15T08:00:00Z", "action": "extracted", "note": "Initial"}
    ]
    revoked = _verified_record("patient-created-revoked")
    revoked["revoked"] = True
    revoked["revoke_reasons"] = ["Held pending verification"]
    patient_store.write_patient_accounts([ready, revoked], path)

    # Bundled demo accounts and unknown IDs cannot be deleted.
    assert (
        patient_store.delete_patient_record(
            path,
            lock,
            patient_id="patient-a",
            clinician="clinician",
        )
        == "forbidden_bundled"
    )
    assert (
        patient_store.delete_patient_record(
            path,
            lock,
            patient_id="patient-b",
            clinician="clinician",
        )
        == "forbidden_bundled"
    )
    assert (
        patient_store.delete_patient_record(
            path,
            lock,
            patient_id="patient-created-missing",
            clinician="clinician",
        )
        == "not_found"
    )

    # Deleting ready and revoked accounts succeeds cleanly, is idempotent, and hides active access.
    assert (
        patient_store.delete_patient_record(
            path,
            lock,
            patient_id="patient-created-ready",
            clinician="dr_smith",
            reason="Duplicate test entry.",
        )
        == "deleted"
    )
    assert (
        patient_store.delete_patient_record(
            path,
            lock,
            patient_id="patient-created-ready",
            clinician="dr_smith",
        )
        == "already_deleted"
    )
    assert (
        patient_store.delete_patient_record(
            path,
            lock,
            patient_id="patient-created-revoked",
            clinician="dr_smith",
        )
        == "deleted"
    )

    # Deleted accounts never appear in clinician summary or patient API rows.
    assert patient_store.assigned_accounts_summary(path, lock) == []
    api_ids = [row["id"] for row in patient_store.patient_account_rows(path, lock)]
    assert api_ids == ["patient-a", "patient-b"]

    # Normal revoke / restore refuse deleted records cleanly while keeping tombstone and history.
    assert not patient_store.revoke_patient_record(
        path,
        lock,
        patient_id="patient-created-ready",
        clinician="dr_smith",
        reason="Should not overwrite delete.",
    )
    assert not patient_store.restore_patient_record(
        path,
        lock,
        patient_id="patient-created-revoked",
        clinician="dr_smith",
    )
    assert patient_store.is_patient_deleted(path, lock, patient_id="patient-created-ready")

    stored = patient_store.read_patient_accounts(path)
    assert len(stored) == 2
    deleted_ready = stored[0]
    assert deleted_ready["deleted"] is True
    assert deleted_ready["deleted_by"] == "dr_smith"
    assert deleted_ready["plan_json"] == '{"diagnosis_summary":{"text":"T2DM"}}'
    assert deleted_ready["original_plan_json"] == '{"diagnosis_summary":{"text":"T2DM orig"}}'
    assert [e["action"] for e in deleted_ready["correction_history"]] == [
        "extracted",
        "deleted",
    ]
    deleted_gen = patient_store.patient_generation(deleted_ready)
    assert deleted_gen["status"] == "failed"
    assert "english" not in deleted_gen
    assert "carePlan" not in deleted_gen
