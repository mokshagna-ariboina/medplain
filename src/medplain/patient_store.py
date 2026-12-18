"""Local JSONL persistence and patient-safe serialization for patient accounts."""

from __future__ import annotations

import base64
import json
import threading
import uuid
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from medplain import review
from medplain.fridge_sheet import build_fridge_sheet_pdf, build_timetable
from medplain.schema import CarePlan
from medplain.timing import serialize_patient_care_plan

BASE_PATIENT_ACCOUNTS: tuple[dict[str, Any], ...] = (
    {
        "id": "patient-a",
        "name": "Patient A · తెలుగు",
        "role": "patient",
        "dataId": "patient-a",
        "language": "te",
    },
    {
        "id": "patient-b",
        "name": "Patient B · English",
        "role": "patient",
        "dataId": "patient-b",
        "language": "en",
    },
)


def utc_timestamp() -> str:
    """Return an ISO-8601 UTC timestamp string with trailing Z."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def is_bundled_account_id(patient_id: str) -> bool:
    """Return True if `patient_id` identifies one of the read-only bundled demo accounts."""
    return any(base.get("id") == patient_id for base in BASE_PATIENT_ACCOUNTS)


def is_deleted_record(record: Mapping[str, Any]) -> bool:
    """Return True if an assigned patient account record carries a soft-delete tombstone."""
    return record.get("deleted") is True


def read_patient_accounts(path: Path) -> list[dict[str, Any]]:
    """Load persisted patient account records from a JSONL file."""
    if not path.exists():
        return []
    records: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as error:
                raise ValueError(f"{path}:{line_number} is malformed JSON") from error
            if not isinstance(record, dict):
                raise ValueError(f"{path}:{line_number} must contain a JSON object")
            records.append(record)
    return records


def write_patient_accounts(records: Sequence[dict[str, Any]], path: Path) -> None:
    """Atomically write patient account records to a JSONL file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_name(f"{path.name}.tmp")
    with temporary_path.open("w", encoding="utf-8", newline="\n") as stream:
        for record in records:
            stream.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
    temporary_path.replace(path)


def ready_patient_generation(record: dict[str, Any], fridge_sheet: str) -> dict[str, Any]:
    """Build the patient-facing `ready` generation payload for a released record."""
    english = record.get("english_plan")
    telugu = record.get("telugu_plan")
    timetable = record.get("timetable")
    if (
        not isinstance(english, str)
        or not english.strip()
        or not isinstance(telugu, str)
        or not telugu.strip()
        or not isinstance(timetable, list)
        or not fridge_sheet.startswith("data:application/pdf;base64,")
    ):
        raise ValueError(f"Released patient plan {record.get('id')} has incomplete artifacts.")

    assigned_at = record.get("assigned_at")
    issued_date = (
        assigned_at[:10]
        if isinstance(assigned_at, str) and len(assigned_at) >= 10
        else None
    )
    care_plan_payload: dict[str, Any] | None = None
    source_text = record.get("source_text")
    plan_json = record.get("plan_json")
    if isinstance(source_text, str) and isinstance(plan_json, str) and plan_json.strip():
        plan = CarePlan.model_validate_json(plan_json, context={"source_text": source_text})
        timetable = build_timetable(
            plan,
            source_text=source_text,
            fallback_start_date=issued_date,
        )
        care_plan_payload = serialize_patient_care_plan(
            plan,
            source_text,
            timetable=timetable,
            plan_issued_date=issued_date,
        )

    payload: dict[str, Any] = {
        "status": "ready",
        "english": english,
        "telugu": telugu,
        "timetable": timetable,
        "pdf": fridge_sheet,
    }
    if care_plan_payload is not None:
        payload["carePlan"] = care_plan_payload
    return payload


def _evaluate_release_gate(
    record: dict[str, Any],
) -> tuple[str, dict[str, Any] | None, review.ReviewRecord | None, list[str]]:
    """Evaluate soft-delete, revocation, verification, and sign-off status without side effects."""
    if is_deleted_record(record):
        return (
            "failed",
            {
                "status": "failed",
                "message": "This patient account has been deleted.",
                "flags": [],
            },
            None,
            [],
        )

    if record.get("revoked") is True:
        raw_reasons = record.get("revoke_reasons")
        reasons = (
            [reason for reason in raw_reasons if isinstance(reason, str) and reason.strip()]
            if isinstance(raw_reasons, list)
            else []
        )
        flags_out = reasons or ["Held by a clinician for further review."]
        return (
            "revoked",
            {
                "status": "failed",
                "message": "This plan was held or revoked by a clinician.",
                "flags": flags_out,
            },
            None,
            flags_out,
        )

    if record.get("verified") is True:
        return "verified_ready", None, None, []

    summary_id = record.get("summary_id")
    flags = record.get("review_flags")
    if (
        not isinstance(summary_id, str)
        or not isinstance(flags, list)
        or any(not isinstance(flag, str) for flag in flags)
        or not flags
    ):
        flags_out = list(flags) if isinstance(flags, list) else []
        return (
            "held",
            {
                "status": "failed",
                "message": "The server flagged this plan and withheld its artifacts.",
                "flags": flags_out,
            },
            None,
            flags_out,
        )

    review_record = review.load_review_record(
        summary_id,
        path=review.REVIEW_LOG_PATH,
    )
    if review_record is None or review_record.flagged != tuple(flags):
        return (
            "held",
            {
                "status": "failed",
                "message": "The server flagged this plan and withheld its artifacts.",
                "flags": list(flags),
            },
            None,
            list(flags),
        )

    return "reviewed_ready", None, review_record, list(flags)


def patient_generation(
    record: dict[str, Any],
    *,
    fridge_pdf_builder: Callable[..., bytes] = build_fridge_sheet_pdf,
) -> dict[str, Any]:
    """Enforce clinician release, revocation, and sign-off gates before serving artifacts."""
    gate, held_payload, review_record, flags = _evaluate_release_gate(record)
    if held_payload is not None:
        return held_payload

    if gate == "verified_ready":
        fridge_sheet = record.get("fridge_sheet")
        if not isinstance(fridge_sheet, str):
            raise ValueError(f"Verified patient plan {record.get('id')} has no fridge sheet.")
        return ready_patient_generation(record, fridge_sheet)

    assert review_record is not None
    summary_id = record["summary_id"]
    source_text = record.get("source_text")
    plan_json = record.get("plan_json")
    if not isinstance(source_text, str) or not isinstance(plan_json, str):
        raise ValueError(f"Reviewed patient plan {record.get('id')} is missing its source data.")
    plan = CarePlan.model_validate_json(plan_json, context={"source_text": source_text})
    fridge_pdf = fridge_pdf_builder(
        plan,
        source_text,
        summary_id,
        review_attribution=review.review_attribution(review_record),
        review_flags=tuple(flags),
    )
    return ready_patient_generation(
        record,
        "data:application/pdf;base64," + base64.b64encode(fridge_pdf).decode("ascii"),
    )


def patient_account_rows(
    path: Path,
    lock: threading.RLock,
    *,
    base_accounts: Sequence[dict[str, Any]] = BASE_PATIENT_ACCOUNTS,
    fridge_pdf_builder: Callable[..., bytes] = build_fridge_sheet_pdf,
) -> list[dict[str, Any]]:
    """Build `/api/patients` entries combining bundled accounts with persisted patients."""
    with lock:
        assigned_accounts = read_patient_accounts(path)
    accounts = [dict(account) for account in base_accounts]
    for record in assigned_accounts:
        if is_deleted_record(record):
            continue
        generation = patient_generation(record, fridge_pdf_builder=fridge_pdf_builder)
        account: dict[str, Any] = {
            "id": record["id"],
            "name": record["name"],
            "role": "patient",
            "dataId": record["dataId"],
            "language": record.get("language", "en"),
            "generation": generation,
        }
        if generation["status"] == "ready":
            account["diagnosis"] = record.get("diagnosis")
        if isinstance(record.get("age"), int):
            account["age"] = record["age"]
        accounts.append(account)
    return accounts


def assigned_accounts_summary(
    path: Path,
    lock: threading.RLock,
    *,
    fridge_pdf_builder: Callable[..., bytes] = build_fridge_sheet_pdf,
) -> list[dict[str, Any]]:
    """Summarize stored created patient accounts for authenticated clinician oversight."""
    del fridge_pdf_builder
    with lock:
        try:
            records = read_patient_accounts(path)
        except ValueError:
            return []
    items: list[dict[str, Any]] = []
    for record in records:
        if is_deleted_record(record):
            continue
        patient_id = record.get("id")
        name = record.get("name")
        if not isinstance(patient_id, str) or not isinstance(name, str):
            continue
        gate, _, _, flags = _evaluate_release_gate(record)
        revoked = record.get("revoked") is True
        if revoked:
            status = "revoked"
        elif gate in {"verified_ready", "reviewed_ready"}:
            status = "ready"
        else:
            status = "held"
        items.append(
            {
                "id": patient_id,
                "name": name,
                "diagnosis": record.get("diagnosis") or "",
                "status": status,
                "revoked": revoked,
                "assigned_at": record.get("assigned_at") or "",
                "flags": flags,
            }
        )
    return items


def assign_patient_record(
    path: Path,
    lock: threading.RLock,
    *,
    name: str,
    summary_id: str,
    verified: bool,
    review_flags: Sequence[str],
    plan: CarePlan,
    original_plan: CarePlan,
    correction_history: Sequence[dict[str, Any]],
    source_document: str,
    source_text: str,
    english_plan: str,
    telugu_plan: str,
    timetable: list[dict[str, Any]],
    fridge_sheet: str,
) -> str:
    """Create and persist a new patient account record, returning its unique patient ID."""
    with lock:
        records = read_patient_accounts(path)
        patient_id = f"patient-created-{uuid.uuid4().hex}"
        while any(record.get("id") == patient_id for record in records):
            patient_id = f"patient-created-{uuid.uuid4().hex}"
        account = {
            "id": patient_id,
            "name": name,
            "dataId": patient_id,
            "language": "en",
            "diagnosis": plan.diagnosis_summary.text,
            "summary_id": summary_id,
            "verified": verified,
            "revoked": False,
            "assigned_at": utc_timestamp(),
            "review_flags": list(review_flags),
            "plan_json": plan.model_dump_json(),
            "original_plan_json": original_plan.model_dump_json(),
            "correction_history": list(correction_history),
            "source_document": source_document,
            "source_text": source_text,
            "english_plan": english_plan,
            "telugu_plan": telugu_plan,
            "timetable": timetable,
            "fridge_sheet": fridge_sheet,
        }
        records.append(account)
        write_patient_accounts(records, path)
    return patient_id


def update_assigned_patient_record(
    path: Path,
    lock: threading.RLock,
    *,
    patient_id: str,
    verified: bool,
    review_flags: Sequence[str],
    plan: CarePlan,
    correction_history: Sequence[dict[str, Any]],
    english_plan: str,
    telugu_plan: str,
    timetable: list[dict[str, Any]],
    fridge_sheet: str,
) -> None:
    """Sync clinician corrections onto an already-assigned patient account."""
    with lock:
        records = read_patient_accounts(path)
        for record in records:
            if record.get("id") == patient_id:
                if is_deleted_record(record):
                    return
                record["diagnosis"] = plan.diagnosis_summary.text
                record["verified"] = verified
                record["review_flags"] = list(review_flags)
                record["plan_json"] = plan.model_dump_json()
                record["correction_history"] = list(correction_history)
                record["english_plan"] = english_plan
                record["telugu_plan"] = telugu_plan
                record["timetable"] = timetable
                record["fridge_sheet"] = fridge_sheet
                break
        write_patient_accounts(records, path)


def revoke_patient_record(
    path: Path,
    lock: threading.RLock,
    *,
    patient_id: str,
    clinician: str,
    reason: str,
) -> bool:
    """Mark an assigned patient account revoked with an audit entry; returns False if missing."""
    timestamp = utc_timestamp()
    with lock:
        records = read_patient_accounts(path)
        found = False
        for record in records:
            if record.get("id") == patient_id:
                if is_deleted_record(record):
                    return False
                found = True
                record["revoked"] = True
                record["revoke_reasons"] = [reason]
                history = list(record.get("correction_history") or [])
                history.append(
                    {
                        "timestamp": timestamp,
                        "action": "revoked",
                        "clinician": clinician,
                        "reviewer": clinician,
                        "field_path": "release_status",
                        "previous_value": "released",
                        "new_value": "revoked",
                        "note": reason,
                    }
                )
                record["correction_history"] = history
                break
        if not found:
            return False
        write_patient_accounts(records, path)
    return True


def restore_patient_record(
    path: Path,
    lock: threading.RLock,
    *,
    patient_id: str,
    clinician: str,
) -> bool:
    """Clear manual revocation on an assigned patient account; returns False if missing."""
    timestamp = utc_timestamp()
    with lock:
        records = read_patient_accounts(path)
        found = False
        for record in records:
            if record.get("id") == patient_id:
                if is_deleted_record(record):
                    return False
                found = True
                record["revoked"] = False
                record.pop("revoke_reasons", None)
                history = list(record.get("correction_history") or [])
                history.append(
                    {
                        "timestamp": timestamp,
                        "action": "restored",
                        "clinician": clinician,
                        "reviewer": clinician,
                        "field_path": "release_status",
                        "previous_value": "revoked",
                        "new_value": "active_gate",
                        "note": (
                            "Clinician cleared manual revocation; subject to "
                            "verification/review gate."
                        ),
                    }
                )
                record["correction_history"] = history
                break
        if not found:
            return False
        write_patient_accounts(records, path)
    return True


def is_patient_deleted(path: Path, lock: threading.RLock, *, patient_id: str) -> bool:
    """Return True when a persisted patient account record exists with `deleted=True`."""
    with lock:
        records = read_patient_accounts(path)
        return any(
            record.get("id") == patient_id and is_deleted_record(record)
            for record in records
        )


def delete_patient_record(
    path: Path,
    lock: threading.RLock,
    *,
    patient_id: str,
    clinician: str,
    reason: str = "Deleted by clinician from dashboard.",
) -> Literal["deleted", "already_deleted", "not_found", "forbidden_bundled"]:
    """Soft-delete a server-created account while preserving JSONL audit and provenance history."""
    if is_bundled_account_id(patient_id):
        return "forbidden_bundled"
    timestamp = utc_timestamp()
    with lock:
        records = read_patient_accounts(path)
        for record in records:
            if record.get("id") == patient_id:
                if is_deleted_record(record):
                    return "already_deleted"
                was_revoked = record.get("revoked") is True
                record["deleted"] = True
                record["deleted_at"] = timestamp
                record["deleted_by"] = clinician
                record["deleted_reason"] = reason
                history = list(record.get("correction_history") or [])
                history.append(
                    {
                        "timestamp": timestamp,
                        "action": "deleted",
                        "clinician": clinician,
                        "reviewer": clinician,
                        "field_path": "release_status",
                        "previous_value": "revoked" if was_revoked else "active",
                        "new_value": "deleted",
                        "note": reason,
                    }
                )
                record["correction_history"] = history
                write_patient_accounts(records, path)
                return "deleted"
        return "not_found"
