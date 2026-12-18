import re
from pathlib import Path

from fastapi.testclient import TestClient

from medplain import provenance, review, web
from medplain.fridge_sheet import build_timetable
from medplain.planner import extract_care_plan, number_segments
from medplain.readability import (
    assess_english_readability,
    assess_telugu_readability,
    count_telugu_aksharas,
)
from medplain.schema import CarePlan
from medplain.timing import (
    classify_timing_provenance,
    extract_explicit_clock_times,
    extract_medication_date_window,
    serialize_patient_care_plan,
)
from medplain.web import app


class _FakeChoice:
    def __init__(self, content: str) -> None:
        self.message = type("Msg", (), {"content": content})()


class _FakeCompletions:
    def __init__(self, response_text: str) -> None:
        self._text = response_text

    def create(self, **_kwargs):
        return type("Resp", (), {"choices": [_FakeChoice(self._text)]})()


class _FakeClient:
    def __init__(self, response_text: str) -> None:
        self.last_attempt = None
        self.chat = type("Chat", (), {"completions": _FakeCompletions(response_text)})()


def _login_clinician(client: TestClient) -> str:
    response = client.post(
        "/clinician/login",
        data={"username": "clinician", "password": "medplain-demo"},
    )
    assert response.status_code == 200
    match = re.search(r'<meta name="csrf-token" content="([^"]+)">', response.text)
    assert match is not None
    return match.group(1)


def test_explicit_clock_times_never_infer_from_od_bd_tds_or_sos() -> None:
    assert extract_explicit_clock_times("Metformin 500 mg OD") == ()
    assert extract_explicit_clock_times("Metformin 500 mg BD after food") == ()
    assert extract_explicit_clock_times("Paracetamol 650 mg TDS for 3 days") == ()
    assert extract_explicit_clock_times("Atorvastatin 20 mg at night") == ()
    assert extract_explicit_clock_times("Take at 8:00 AM and 8:00 PM") == ("08:00", "20:00")
    assert extract_explicit_clock_times("Give at 08:00 and 20:30 hrs") == ("08:00", "20:30")
    # Ambiguous bare 8:00 without AM/PM must not invent AM vs PM.
    assert extract_explicit_clock_times("Take at 8:00") == ()

    assert classify_timing_provenance("SOS at 8:00 AM", ["08:00"], None) == "as_needed"
    assert classify_timing_provenance("at 8:00 AM", ["08:00"], None) == "explicit_clock"
    assert (
        classify_timing_provenance(
            "BD",
            [],
            {"morning": "500 mg", "afternoon": "", "night": "500 mg", "asNeeded": ""},
        )
        == "inferred"
    )
    assert (
        classify_timing_provenance(
            "at night",
            [],
            {"morning": "", "afternoon": "", "night": "20 mg", "asNeeded": ""},
        )
        == "explicit_period"
    )


def test_medication_date_window_respects_discharge_date_and_duration() -> None:
    source = "Discharge: 2026-12-10\n- Metformin 500 mg at 8:00 AM for 5 days."
    assert extract_medication_date_window(
        "- Metformin 500 mg at 8:00 AM for 5 days.",
        source,
        5,
        "5 days",
    ) == ("2026-12-10", "2026-12-14")

    assert extract_medication_date_window(
        "- Thyroxine 50 mcg at 7:00 AM lifelong.",
        source,
        None,
        "lifelong",
    ) == ("2026-12-10", None)


def test_api_patients_delivers_structured_care_plan_without_raw_quotes_or_diagnostics(
    tmp_path: Path,
    monkeypatch,
) -> None:
    source_text = (
        "Discharge: 2026-12-15\n"
        "Patient: Kavya Rao\n"
        "Discharge diagnosis:\nType 2 diabetes.\n"
        "Allergies:\n- Penicillin causes rash.\n"
        "Restrictions:\n- Do not drive for 1 week.\n"
        "Discharge medications:\n"
        "- Metformin 500 mg by mouth at 8:00 AM and 8:00 PM with food for 5 days.\n"
        "- Paracetamol 500 mg SOS for pain.\n"
        "Diet:\n- Limit sugary drinks.\n"
        "Warning signs:\n- Seek urgent care for chest pain.\n"
        "Follow-up:\n- Clinic visit in 1 week; bring glucose log.\n"
    )
    plan = extract_care_plan(
        source_text,
        client=_FakeClient("Type 2 diabetes. [S4]"),
        drug_reference={},
    )
    assert not isinstance(plan, type(None)) and isinstance(plan, CarePlan)
    plan = plan.model_copy(
        update={
            "warnings": [
                *plan.warnings,
                plan.warnings[0].model_copy(
                    update={"text": "Internal parsing diagnostic.", "diagnostic": True}
                ),
            ]
        }
    )

    monkeypatch.setattr(web, "PATIENT_ACCOUNTS_PATH", tmp_path / "patient-accounts.jsonl")
    account_record = {
        "id": "patient-created-structured",
        "name": "Kavya Rao",
        "dataId": "patient-created-structured",
        "language": "en",
        "diagnosis": "Type 2 diabetes.",
        "summary_id": "H2S-STRUCT",
        "verified": True,
        "revoked": False,
        "assigned_at": "2026-12-15T09:00:00Z",
        "review_flags": [],
        "plan_json": plan.model_dump_json(),
        "source_text": source_text,
        "english_plan": "English summary.",
        "telugu_plan": "తెలుగు సారాంశం.",
        "timetable": [],
        "fridge_sheet": "data:application/pdf;base64,JVBERi0xLjQ=",
    }
    web._write_patient_accounts([account_record])

    client = TestClient(app)
    response = client.get("/api/patients")
    assert response.status_code == 200
    patient = next(
        row for row in response.json()["patients"] if row["id"] == "patient-created-structured"
    )
    gen = patient["generation"]
    assert gen["status"] == "ready"
    care_plan = gen["carePlan"]
    assert care_plan["diagnosis_summary"] == {"text": "Type 2 diabetes."}
    assert "source_quote" not in care_plan["diagnosis_summary"]
    assert care_plan["allergies"] == [{"text": "Penicillin causes rash."}]
    assert care_plan["restrictions"] == [{"text": "Do not drive for 1 week."}]
    assert [w["text"] for w in care_plan["warnings"]] == ["Seek urgent care for chest pain."]
    assert "Internal parsing diagnostic." not in str(care_plan)

    metformin = care_plan["medications"][0]
    assert metformin["explicit_times"] == ["08:00", "20:00"]
    assert metformin["timing_source"] == "explicit_clock"
    assert metformin["start_date"] == "2026-12-15"
    assert metformin["end_date"] == "2026-12-19"
    assert "source_quote" not in metformin

    paracetamol = care_plan["medications"][1]
    assert paracetamol["explicit_times"] == []
    assert paracetamol["timing_source"] == "as_needed"


def test_revoked_and_restored_patient_plan_enforces_api_gate(
    tmp_path: Path,
    monkeypatch,
) -> None:
    source_text = "Type 2 diabetes.\nMetformin 500 mg by mouth at 8:00 AM daily."
    plan = CarePlan.model_validate(
        {
            "diagnosis_summary": {"text": "Type 2 diabetes.", "source_quote": "Type 2 diabetes."},
            "medications": [
                {
                    "name": "Metformin",
                    "dose": "500 mg",
                    "frequency": "at 8:00 AM",
                    "explicit_times": ["08:00"],
                    "source_quote": "Metformin 500 mg by mouth at 8:00 AM daily.",
                }
            ],
            "warnings": [],
            "follow_ups": [],
            "lifestyle_advice": [],
        },
        context={"source_text": source_text},
    )
    monkeypatch.setattr(web, "PATIENT_ACCOUNTS_PATH", tmp_path / "patient-accounts.jsonl")
    web._write_patient_accounts(
        [
            {
                "id": "patient-created-revokable",
                "name": "Revoke Target",
                "dataId": "patient-created-revokable",
                "language": "en",
                "diagnosis": "Type 2 diabetes.",
                "summary_id": "H2S-REV1",
                "verified": True,
                "revoked": False,
                "review_flags": [],
                "plan_json": plan.model_dump_json(),
                "source_text": source_text,
                "english_plan": "Take Metformin 500 mg.",
                "telugu_plan": "Metformin 500 mg తీసుకోండి.",
                "timetable": [],
                "fridge_sheet": "data:application/pdf;base64,JVBERi0xLjQ=",
            }
        ]
    )
    client = TestClient(app)
    csrf = _login_clinician(client)

    revoke_resp = client.post(
        "/patients/patient-created-revokable/revoke",
        data={"csrf_token": csrf, "reason": "Clinician spotted a dosing change."},
    )
    assert revoke_resp.status_code == 200

    api_after_revoke = next(
        row
        for row in client.get("/api/patients").json()["patients"]
        if row["id"] == "patient-created-revokable"
    )
    assert api_after_revoke["generation"]["status"] == "failed"
    assert "carePlan" not in api_after_revoke["generation"]
    assert "english" not in api_after_revoke["generation"]
    assert "diagnosis" not in api_after_revoke

    restore_resp = client.post(
        "/patients/patient-created-revokable/restore",
        data={"csrf_token": csrf},
    )
    assert restore_resp.status_code == 200
    api_after_restore = next(
        row
        for row in client.get("/api/patients").json()["patients"]
        if row["id"] == "patient-created-revokable"
    )
    assert api_after_restore["generation"]["status"] == "ready"
    care_plan = api_after_restore["generation"]["carePlan"]
    assert care_plan["diagnosis_summary"]["text"] == "Type 2 diabetes."


def test_clinician_patient_deletion_enforces_security_removes_active_use_and_preserves_history(
    tmp_path: Path,
    monkeypatch,
) -> None:
    source_text = "Type 2 diabetes.\nMetformin 500 mg by mouth at 8:00 AM daily."
    plan = CarePlan.model_validate(
        {
            "diagnosis_summary": {"text": "Type 2 diabetes.", "source_quote": "Type 2 diabetes."},
            "medications": [
                {
                    "name": "Metformin",
                    "dose": "500 mg",
                    "frequency": "at 8:00 AM",
                    "explicit_times": ["08:00"],
                    "source_quote": "Metformin 500 mg by mouth at 8:00 AM daily.",
                }
            ],
            "warnings": [],
            "follow_ups": [],
            "lifestyle_advice": [],
        },
        context={"source_text": source_text},
    )
    accounts_path = tmp_path / "patient-accounts.jsonl"
    monkeypatch.setattr(web, "PATIENT_ACCOUNTS_PATH", accounts_path)
    web._write_patient_accounts(
        [
            {
                "id": "patient-created-ready-del",
                "name": "Asha Rao",
                "dataId": "patient-created-ready-del",
                "language": "en",
                "diagnosis": "Type 2 diabetes.",
                "summary_id": "H2S-DEL-1",
                "verified": True,
                "revoked": False,
                "assigned_at": "2026-12-15T09:00:00Z",
                "review_flags": [],
                "plan_json": plan.model_dump_json(),
                "original_plan_json": plan.model_dump_json(),
                "correction_history": [
                    {
                        "timestamp": "2026-12-15T09:00:00Z",
                        "action": "extracted",
                        "clinician": "",
                        "reviewer": "",
                        "field_path": "care_plan",
                        "previous_value": "",
                        "new_value": "extracted",
                        "note": "Initial structured extraction.",
                    }
                ],
                "source_text": source_text,
                "english_plan": "Take Metformin 500 mg.",
                "telugu_plan": "Metformin 500 mg తీసుకోండి.",
                "timetable": [],
                "fridge_sheet": "data:application/pdf;base64,JVBERi0xLjQ=",
            },
            {
                "id": "patient-created-held-del",
                "name": "Held Patient",
                "dataId": "patient-created-held-del",
                "language": "en",
                "diagnosis": "Type 2 diabetes.",
                "summary_id": "H2S-DEL-2",
                "verified": False,
                "revoked": True,
                "revoke_reasons": ["Clinician hold for check."],
                "assigned_at": "2026-12-15T09:05:00Z",
                "review_flags": ["Pending check"],
                "plan_json": plan.model_dump_json(),
                "original_plan_json": plan.model_dump_json(),
                "correction_history": [],
                "source_text": source_text,
                "english_plan": "Take Metformin 500 mg.",
                "telugu_plan": "Metformin 500 mg తీసుకోండి.",
                "timetable": [],
                "fridge_sheet": "data:application/pdf;base64,JVBERi0xLjQ=",
            },
        ]
    )

    # Unauthenticated request cannot delete any account.
    anon_resp = TestClient(app).post("/patients/patient-created-ready-del/delete")
    assert anon_resp.status_code == 401

    client = TestClient(app)
    csrf = _login_clinician(client)

    # Dashboard renders Delete button + confirmation dialog with patient name & ID + audit notice.
    dashboard = client.get("/")
    assert dashboard.status_code == 200
    assert "Asha Rao" in dashboard.text
    assert "patient-created-ready-del" in dashboard.text
    assert "delete-dialog-patient-created-ready-del" in dashboard.text
    assert "audit history remains preserved" in dashboard.text.casefold() or (
        "audit history" in dashboard.text.casefold()
    )

    # Missing and invalid CSRF tokens are rejected cleanly.
    assert client.post("/patients/patient-created-ready-del/delete").status_code == 403
    assert (
        client.post(
            "/patients/patient-created-ready-del/delete",
            data={"csrf_token": "invalid-token"},
        ).status_code
        == 403
    )

    # Bundled accounts and unknown IDs are rejected safely.
    assert (
        client.post(
            "/patients/patient-a/delete",
            data={"csrf_token": csrf},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/patients/patient-b/delete",
            data={"csrf_token": csrf},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/patients/patient-created-does-not-exist/delete",
            data={"csrf_token": csrf},
        ).status_code
        == 404
    )

    # Valid deletion of ready account removes it from active list and /api/patients.
    del_ready = client.post(
        "/patients/patient-created-ready-del/delete",
        data={"csrf_token": csrf},
    )
    assert del_ready.status_code == 200
    assert "Deleted patient account patient-created-ready-del" in del_ready.text
    assert 'data-delete-open="delete-dialog-patient-created-ready-del"' not in del_ready.text

    # Repeated delete is idempotent and does not error or damage other accounts.
    repeat_del = client.post(
        "/patients/patient-created-ready-del/delete",
        data={"csrf_token": csrf},
    )
    assert repeat_del.status_code == 200
    assert "already deleted" in repeat_del.text.casefold()

    # Held/revoked account can also be deleted while keeping bundled Patient A and B intact.
    del_held = client.post(
        "/patients/patient-created-held-del/delete",
        data={"csrf_token": csrf},
    )
    assert del_held.status_code == 200

    api_patients = client.get("/api/patients").json()["patients"]
    assert [row["id"] for row in api_patients] == ["patient-a", "patient-b"]

    # Normal Restore is blocked for deleted accounts (HTTP 409).
    restore_deleted = client.post(
        "/patients/patient-created-held-del/restore",
        data={"csrf_token": csrf},
    )
    assert restore_deleted.status_code == 409

    # JSONL records and audit/provenance history remain physically preserved on disk.
    persisted = web._read_patient_accounts()
    assert len(persisted) == 2
    assert persisted[0]["deleted"] is True
    assert persisted[0]["plan_json"]
    assert [event["action"] for event in persisted[0]["correction_history"]] == [
        "extracted",
        "deleted",
    ]
    assert persisted[1]["deleted"] is True
    assert persisted[1]["revoked"] is True


def test_provenance_mapping_detects_pages_sections_and_missing_evidence() -> None:
    paginated_source = (
        "--- Page 1 ---\n"
        "DISCHARGE DIAGNOSIS:\n"
        "Type 2 diabetes.\n"
        "--- Page 2 ---\n"
        "DISCHARGE MEDICATIONS:\n"
        "- Metformin 500 mg BD with food."
    )
    segments = number_segments(paginated_source)
    markers = provenance.detect_page_markers(paginated_source)
    ev = provenance.locate_quote_evidence(
        paginated_source,
        "- Metformin 500 mg BD with food.",
        segments,
        markers,
    )
    assert ev["grounded"] is True
    assert ev["page_number"] == 2
    assert ev["section"] == "DISCHARGE MEDICATIONS"
    assert len(ev["segment_ids"]) >= 1

    # Never fabricate page numbers for unpaginated text.
    unpaginated = "DISCHARGE DIAGNOSIS:\nStable.\nDISCHARGE MEDICATIONS:\n- Metformin 500 mg BD."
    assert provenance.detect_page_markers(unpaginated) == []
    unpaginated_ev = provenance.locate_quote_evidence(
        unpaginated,
        "- Metformin 500 mg BD.",
        number_segments(unpaginated),
        [],
    )
    assert unpaginated_ev["page_number"] is None

    # Missing/ungrounded quote flags cleanly as missing_evidence.
    plan = CarePlan.model_validate(
        {
            "diagnosis_summary": {"text": "Stable.", "source_quote": "Stable."},
            "medications": [
                {
                    "name": "Metformin",
                    "dose": None,
                    "frequency": "BD",
                    "source_quote": "- Metformin 500 mg BD.",
                }
            ],
            "warnings": [],
            "follow_ups": [],
            "lifestyle_advice": [],
        },
        context={"source_text": unpaginated},
    )
    rows = provenance.build_plan_provenance(
        plan,
        unpaginated,
        summary_id="H2S-PROV",
        source_document="summary.txt",
    )
    dose_row = next(r for r in rows if r["field_path"] == "medications[0].dose")
    assert dose_row["review_status"] == "missing_evidence"
    assert dose_row["source_document"] == "summary.txt (H2S-PROV)"


def test_clinician_correction_preserves_original_and_logs_history(
    tmp_path: Path,
    monkeypatch,
) -> None:
    source_text = "Type 2 diabetes.\nDISCHARGE MEDICATIONS:\n- Metformin 500 mg twice daily."
    plan = CarePlan.model_validate(
        {
            "diagnosis_summary": {"text": "Type 2 diabetes.", "source_quote": "Type 2 diabetes."},
            "medications": [
                {
                    "name": "Metformin",
                    "dose": "500 mg",
                    "frequency": "twice daily",
                    "source_quote": "- Metformin 500 mg twice daily.",
                }
            ],
            "warnings": [],
            "follow_ups": [],
            "lifestyle_advice": [],
        },
        context={"source_text": source_text},
    )
    monkeypatch.setattr(review, "REVIEW_LOG_PATH", tmp_path / "reviews.jsonl")
    monkeypatch.setattr(review, "PENDING_REVIEW_PATH", tmp_path / "pending.jsonl")
    web._EDITABLE_WEB_RUNS.clear()
    web._PENDING_WEB_RUNS.clear()
    web._ASSIGNABLE_WEB_RUNS.clear()

    client = TestClient(app)
    csrf = _login_clinician(client)
    edit_token = "test-edit-token"
    run_result = web._evaluate_plan_into_result(
        plan,
        source_text,
        summary_id="H2S-EDIT",
        source_document="Pasted discharge summary",
        translate=False,
        translations=None,
        existing_edit_token=edit_token,
    )
    pending = web._PendingWebRun(
        run_result,
        plan,
        source_text,
        original_plan=plan,
        history=list(run_result.correction_history),
        translate=False,
    )
    web._EDITABLE_WEB_RUNS[edit_token] = pending

    response = client.post(
        "/correct",
        data={
            "csrf_token": csrf,
            "edit_token": edit_token,
            "field_path": "medications[0].dose",
            "corrected_value": "250 mg",
            "correction_note": "Reduced dose per renal function review.",
        },
    )
    assert response.status_code == 200
    assert "Original extracted value:" in response.text
    assert "500 mg" in response.text
    assert "250 mg" in response.text
    assert "Reduced dose per renal function review." in response.text
    assert pending.original_plan is not None
    assert pending.original_plan.medications[0].dose == "500 mg"
    assert pending.plan.medications[0].dose == "250 mg"
    assert any(event["action"] == "manual_correction" for event in pending.history)


def test_frequency_correction_recalculates_or_clears_explicit_times_and_provenance() -> None:
    source_text = "Type 2 diabetes.\nDischarge medications:\n- Metformin 500 mg at 8:00 AM daily."
    base_plan = CarePlan.model_validate(
        {
            "diagnosis_summary": {"text": "Type 2 diabetes.", "source_quote": "Type 2 diabetes."},
            "medications": [
                {
                    "name": "Metformin",
                    "dose": "500 mg",
                    "frequency": "at 8:00 AM daily",
                    "explicit_times": ["08:00"],
                    "source_quote": "- Metformin 500 mg at 8:00 AM daily.",
                }
            ],
            "warnings": [],
            "follow_ups": [],
            "lifestyle_advice": [],
        },
        context={"source_text": source_text},
    )

    for corrected_frequency, expected_times, expected_source in (
        ("SOS", [], "as_needed"),
        ("PRN", [], "as_needed"),
        ("BD", [], "inferred"),
        ("at 9:00 PM daily", ["21:00"], "explicit_clock"),
        ("take carefully", [], "unmapped"),
        ("", [], "unmapped"),
    ):
        updated, previous = provenance.apply_plan_correction(
            base_plan,
            source_text,
            "medications[0].frequency",
            corrected_frequency,
        )
        assert previous == "at 8:00 AM daily"
        # Round-trip via JSON as persisted patient accounts do.
        reloaded = CarePlan.model_validate_json(
            updated.model_dump_json(),
            context={"source_text": source_text},
        )
        assert reloaded.medications[0].explicit_times == expected_times

        timetable = build_timetable(reloaded, source_text=source_text)
        assert timetable[0]["explicitTimes"] == expected_times
        assert timetable[0]["timingSource"] == expected_source
        if expected_source == "as_needed":
            assert timetable[0]["slots"] == {
                "morning": "",
                "afternoon": "",
                "night": "",
                "asNeeded": "500 mg",
            }

        care_plan_payload = serialize_patient_care_plan(reloaded, source_text, timetable=timetable)
        med_payload = care_plan_payload["medications"][0]
        assert med_payload["explicit_times"] == expected_times
        assert med_payload["timing_source"] == expected_source

        prov_rows = provenance.build_plan_provenance(reloaded, source_text, timetable=timetable)
        freq_row = next(r for r in prov_rows if r["field_path"] == "medications[0].frequency")
        times_row = next(r for r in prov_rows if r["field_path"] == "medications[0].explicit_times")
        assert freq_row["note"] == f"Timing classification: {expected_source}"
        if expected_times:
            assert times_row["current_value"] == ", ".join(expected_times)
        else:
            assert times_row["current_value"] == "Not specified (not inferred from OD/BD/TDS)"


def test_lifestyle_advice_provenance_and_clinician_correction(
    tmp_path: Path,
    monkeypatch,
) -> None:
    source_text = (
        "DISCHARGE DIAGNOSIS:\nType 2 diabetes.\n"
        "LIFESTYLE ADVICE:\n"
        "- Walk for 20 minutes daily and drink water regularly.\n"
    )
    plan = CarePlan.model_validate(
        {
            "diagnosis_summary": {"text": "Type 2 diabetes.", "source_quote": "Type 2 diabetes."},
            "medications": [],
            "warnings": [],
            "follow_ups": [],
            "lifestyle_advice": [
                {
                    "text": "Walk for 20 minutes daily and drink water regularly.",
                    "source_quote": "- Walk for 20 minutes daily and drink water regularly.",
                }
            ],
        },
        context={"source_text": source_text},
    )

    rows = provenance.build_plan_provenance(
        plan,
        source_text,
        summary_id="H2S-LIFE",
        source_document="summary.txt",
    )
    advice_row = next(r for r in rows if r["field_path"] == "lifestyle_advice[0].text")
    assert advice_row["section"] == "LIFESTYLE ADVICE"
    assert advice_row["page_number"] is None
    assert advice_row["source_quote"] == "- Walk for 20 minutes daily and drink water regularly."
    assert advice_row["editable_kind"] == "text"
    assert advice_row["review_status"] == "verified"

    monkeypatch.setattr(review, "REVIEW_LOG_PATH", tmp_path / "reviews.jsonl")
    monkeypatch.setattr(review, "PENDING_REVIEW_PATH", tmp_path / "pending.jsonl")
    web._EDITABLE_WEB_RUNS.clear()
    web._PENDING_WEB_RUNS.clear()
    web._ASSIGNABLE_WEB_RUNS.clear()

    client = TestClient(app)
    csrf = _login_clinician(client)
    edit_token = "lifestyle-edit-token"
    run_result = web._evaluate_plan_into_result(
        plan,
        source_text,
        summary_id="H2S-LIFE",
        source_document="summary.txt",
        translate=False,
        translations=None,
        existing_edit_token=edit_token,
    )
    pending = web._PendingWebRun(
        run_result,
        plan,
        source_text,
        source_document="summary.txt",
        original_plan=plan,
        history=list(run_result.correction_history),
        translate=False,
    )
    web._EDITABLE_WEB_RUNS[edit_token] = pending

    # Grounded simplification keeps source wording traceable.
    grounded_resp = client.post(
        "/correct",
        data={
            "csrf_token": csrf,
            "edit_token": edit_token,
            "field_path": "lifestyle_advice[0].text",
            "corrected_value": "Walk for 20 minutes daily.",
            "correction_note": "Clarified daily walking advice.",
        },
    )
    assert grounded_resp.status_code == 200
    assert pending.original_plan is not None
    assert (
        pending.original_plan.lifestyle_advice[0].text
        == "Walk for 20 minutes daily and drink water regularly."
    )
    assert pending.plan.lifestyle_advice[0].text == "Walk for 20 minutes daily."
    updated_row = next(
        r for r in pending.result.provenance if r["field_path"] == "lifestyle_advice[0].text"
    )
    assert updated_row["is_corrected"] is True
    assert (
        updated_row["extracted_value"]
        == "Walk for 20 minutes daily and drink water regularly."
    )
    assert updated_row["current_value"] == "Walk for 20 minutes daily."
    assert updated_row["review_status"] == "corrected"

    # Unverified change (50 minutes not in source) re-runs faithfulness check cleanly.
    unverified_resp = client.post(
        "/correct",
        data={
            "csrf_token": csrf,
            "edit_token": edit_token,
            "field_path": "lifestyle_advice[0].text",
            "corrected_value": "Walk for 50 minutes daily.",
            "correction_note": "Adjusted duration per clinic check.",
        },
    )
    assert unverified_resp.status_code == 200
    assert pending.result.verified is False
    assert pending.result.review_required is True
    web._EDITABLE_WEB_RUNS.clear()
    web._PENDING_WEB_RUNS.clear()


def test_readability_scoring_covers_english_and_telugu_without_cross_formula() -> None:
    simple_en = "Take Metformin 500 mg with breakfast. Call your doctor for chest pain."
    en_simple = assess_english_readability(simple_en)
    assert en_simple["language"] == "en"
    assert en_simple["score"] <= 8.5
    assert "not medical accuracy" in en_simple["disclaimer"].casefold()

    dense_en = (
        "Administer antihypertensive pharmacotherapy BD PO alongside daily monitoring "
        "for postoperative hyperglycemia, acute dyspnea, recurrent vomiting, and "
        "anticoagulation complications whenever new symptoms suddenly worsen."
    )
    en_dense = assess_english_readability(dense_en)
    assert en_dense["rating"] == "Needs simplification"
    assert any(flag["category"] == "unclear_abbreviation" for flag in en_dense["flags"])
    assert any(flag["category"] == "long_sentence" for flag in en_dense["flags"])
    assert any(flag["category"] == "complex_terminology" for flag in en_dense["flags"])

    # Verify Telugu akshara counting and Telugu heuristic flags.
    assert count_telugu_aksharas("మందు") == 2
    simple_te = "మీ ఆరోగ్యం స్థిరంగా ఉంది.\n- Metformin 500 mg: రోజుకు రెండు సార్లు భోజనంతో తీసుకోండి."
    te_simple = assess_telugu_readability(simple_te)
    assert te_simple["language"] == "te"
    assert "not Flesch-Kincaid" in te_simple["method"]
    assert te_simple["rating"] == "Easy to read"

    formal_untranslated_te = "రోగి ఈ ఔషధం twice daily సేవించండి. Please follow-up with food."
    te_dense = assess_telugu_readability(formal_untranslated_te)
    assert te_dense["rating"] == "Needs simplification"
    assert any(f["category"] == "formal_register" for f in te_dense["flags"])
    assert any(f["category"] == "untranslated_english" for f in te_dense["flags"])


def test_post_api_plan_returns_grounded_care_plan_when_verified(monkeypatch) -> None:
    source_text = (
        "Discharge: 2026-12-15\n"
        "Discharge diagnosis:\nType 2 diabetes mellitus.\n"
        "Discharge medications:\n"
        "- Metformin 500 mg by mouth at 8:00 AM daily with food for 5 days.\n"
        "Warning signs:\n- Seek urgent care for chest pain.\n"
        "Follow-up:\n- Clinic review in 1 week.\n"
    )
    plan = extract_care_plan(
        source_text,
        client=_FakeClient("Type 2 diabetes mellitus. [S3]"),
        drug_reference={},
    )
    assert isinstance(plan, CarePlan)
    plan = plan.model_copy(
        update={
            "warnings": [
                *plan.warnings,
                plan.warnings[0].model_copy(
                    update={"text": "Internal OCR note.", "diagnostic": True}
                ),
            ]
        }
    )
    monkeypatch.setattr(web, "load_dotenv", lambda **kwargs: None)
    monkeypatch.setattr(web, "create_model_client", lambda: type("C", (), {"last_attempt": None})())
    monkeypatch.setattr(web, "extract_care_plan", lambda *_args, **_kwargs: plan)
    monkeypatch.setattr(web, "translate_plan_items", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(
        web,
        "build_fridge_sheet_pdf",
        lambda *_args, **_kwargs: b"%PDF-1.4",
    )

    verified_resp = TestClient(app).post(
        "/api/plan",
        json={
            "language": "en",
            "diagnosis": "Caller hint diagnosis",
            "discharge_summary": source_text,
        },
    )
    assert verified_resp.status_code == 200
    verified_body = verified_resp.json()
    assert verified_body["faithfulness_status"] == "verified"
    assert verified_body["diagnosis"] == "Caller hint diagnosis"
    assert verified_body["carePlan"]["diagnosis_summary"] == {"text": "Type 2 diabetes mellitus."}
    assert "source_quote" not in str(verified_body["carePlan"])
    assert "Internal OCR note." not in str(verified_body["carePlan"])
    assert verified_body["carePlan"]["medications"][0]["explicit_times"] == ["08:00"]

    # When faithfulness flags a run, carePlan and all artifacts must be withheld.
    monkeypatch.setattr(
        web,
        "check_faithfulness",
        lambda *_args, **_kwargs: type(
            "Report",
            (),
            {
                "verified": False,
                "status": "FLAGGED",
                "coverage_summary": "Flagged",
                "unverified_tokens": ("750 mg",),
                "unused_safety_segments": (),
                "unused_instruction_segments": (),
                "clinical_history_segments": (),
                "missing_required_sections": (),
                "translation_review_reasons": (),
            },
        )(),
    )
    flagged_resp = TestClient(app).post(
        "/api/plan",
        json={
            "language": "en",
            "diagnosis": "Caller hint diagnosis",
            "discharge_summary": source_text,
        },
    )
    assert flagged_resp.status_code == 200
    flagged_body = flagged_resp.json()
    assert flagged_body["diagnosis"] == "Caller hint diagnosis"
    assert flagged_body["faithfulness_status"] == "flagged"
    assert "carePlan" not in flagged_body
    assert "english_plan" not in flagged_body


def test_clinician_confirmed_times_provenance_audit_and_safety(tmp_path, monkeypatch) -> None:
    accounts_path = tmp_path / "patient-accounts.jsonl"
    monkeypatch.setattr(web, "PATIENT_ACCOUNTS_PATH", accounts_path)
    monkeypatch.setattr(review, "REVIEW_LOG_PATH", tmp_path / "review_log.jsonl")
    monkeypatch.setattr(review, "PENDING_REVIEW_PATH", tmp_path / "pending_review.jsonl")

    source_text = (
        "Discharge: 2026-12-18\n"
        "Discharge diagnosis:\nHypertension.\n"
        "Discharge medications:\n"
        "- Amlodipine 5 mg OD for 5 days.\n"
        "- Paracetamol 500 mg SOS for fever.\n"
        "Warning signs:\n- Seek urgent care for chest pain.\n"
        "Follow-up:\n- Clinic review in 1 week.\n"
    )
    plan = CarePlan.model_validate(
        {
            "diagnosis_summary": {
                "text": "Hypertension.",
                "source_quote": "Hypertension.",
            },
            "medications": [
                {
                    "name": "Amlodipine",
                    "dose": "5 mg",
                    "frequency": "OD",
                    "duration_days": 5,
                    "duration_text": "5 days",
                    "route": None,
                    "with_food": None,
                    "explicit_times": [],
                    "source_quote": "Amlodipine 5 mg OD for 5 days.",
                },
                {
                    "name": "Paracetamol",
                    "dose": "500 mg",
                    "frequency": "SOS",
                    "duration_days": None,
                    "duration_text": None,
                    "route": None,
                    "with_food": None,
                    "explicit_times": [],
                    "source_quote": "Paracetamol 500 mg SOS for fever.",
                },
            ],
            "warnings": [
                {
                    "text": "Seek urgent care for chest pain.",
                    "source_quote": "Seek urgent care for chest pain.",
                }
            ],
            "follow_ups": [
                {
                    "instruction": "Clinic review in 1 week.",
                    "when": "in 1 week",
                    "source_quote": "Clinic review in 1 week.",
                }
            ],
            "lifestyle_advice": [],
        },
        context={"source_text": source_text},
    )

    client = TestClient(app)
    csrf = _login_clinician(client)
    run_result = web._evaluate_plan_into_result(
        plan,
        source_text,
        summary_id="sum-confirmed-test",
        source_document="summary.txt",
        translate=False,
        translations={},
    )
    edit_token = "edit-confirmed-test"
    assign_token = "assign-confirmed-test"
    pending = web._PendingWebRun(
        run_result,
        plan,
        source_text,
        source_document="summary.txt",
        original_plan=plan,
        history=list(run_result.correction_history),
        translate=False,
    )
    web._EDITABLE_WEB_RUNS[edit_token] = pending
    web._ASSIGNABLE_WEB_RUNS[assign_token] = pending

    try:
        # Initially OD has inferred timing_source and no explicit or confirmed clock times.
        assert pending.result.timetable[0]["timingSource"] == "inferred"
        assert pending.result.timetable[0]["explicitTimes"] == []
        assert pending.result.timetable[0]["confirmedTimes"] == []

        # Assign the plan first so subsequent confirmations sync cleanly to the patient store.
        assign_resp = client.post(
            "/assign",
            data={
                "csrf_token": csrf,
                "assignment_token": assign_token,
                "patient_name": "Confirmed Timing Patient",
            },
        )
        assert assign_resp.status_code == 200
        assert pending.assigned_patient_id is not None

        # Reject ambiguous non-clock strings ("OD", "morning", "8:00" without AM/PM) and SOS/PRN.
        bad_od = client.post(
            "/correct",
            data={
                "csrf_token": csrf,
                "edit_token": edit_token,
                "field_path": "medications[0].confirmed_times",
                "corrected_value": "morning",
                "correction_note": "Attempt invalid period text",
            },
        )
        assert bad_od.status_code == 400
        bad_ambig = client.post(
            "/correct",
            data={
                "csrf_token": csrf,
                "edit_token": edit_token,
                "field_path": "medications[0].confirmed_times",
                "corrected_value": "8:00",
                "correction_note": "Ambiguous without AM/PM",
            },
        )
        assert bad_ambig.status_code == 400
        bad_prn = client.post(
            "/correct",
            data={
                "csrf_token": csrf,
                "edit_token": edit_token,
                "field_path": "medications[1].confirmed_times",
                "corrected_value": "08:00",
                "correction_note": "Attempt fixed reminder on SOS",
            },
        )
        assert bad_prn.status_code == 400

        # Confirm explicit 08:00 (from 8:00 AM input) for OD medication.
        ok_confirm = client.post(
            "/correct",
            data={
                "csrf_token": csrf,
                "edit_token": edit_token,
                "field_path": "medications[0].confirmed_times",
                "corrected_value": "8:00 AM",
                "correction_note": "Confirmed morning dose time with discharging physician",
            },
        )
        assert ok_confirm.status_code == 200
        assert pending.plan.medications[0].confirmed_times == ["08:00"]
        assert pending.plan.medications[0].confirmed_times_by == "clinician"
        assert pending.plan.medications[0].confirmed_times_at is not None
        assert pending.plan.medications[0].explicit_times == []
        assert pending.plan.medications[0].frequency == "OD"
        assert pending.plan.medications[0].source_quote == "Amlodipine 5 mg OD for 5 days."
        assert pending.result.timetable[0]["timingSource"] == "clinician_confirmed"
        assert pending.result.timetable[0]["explicitTimes"] == []
        assert pending.result.timetable[0]["confirmedTimes"] == ["08:00"]
        assert pending.result.care_plan["medications"][0]["timing_source"] == "clinician_confirmed"
        assert pending.result.care_plan["medications"][0]["confirmed_times"] == ["08:00"]
        assert pending.result.care_plan["medications"][0]["confirmed_times_by"] == "clinician"
        confirmed_row = next(
            row
            for row in pending.result.provenance
            if row["field_path"] == "medications[0].confirmed_times"
        )
        assert confirmed_row["origin"] == "clinician_confirmed"
        assert confirmed_row["review_status"] == "corrected"
        assert confirmed_row["corrected_by"] == "clinician"
        assert confirmed_row["corrected_at"] is not None
        assert pending.history[-1]["action"] == "clinician_confirmed_times"
        assert pending.history[-1]["new_value"] == "08:00"

        sos_row = next(
            row
            for row in pending.result.provenance
            if row["field_path"] == "medications[1].confirmed_times"
        )
        assert sos_row["editable_kind"] is None

        # Verify /api/patients keeps plan safely held before review sign-off.
        api_held = client.get("/api/patients").json()["patients"]
        held_patient = next(p for p in api_held if p["id"] == pending.assigned_patient_id)
        assert held_patient["generation"]["status"] == "failed"

        review_resp = client.post(
            "/review",
            data={
                "csrf_token": csrf,
                "review_token": pending.result.review_token,
                "reviewer": "Dr. Rao",
                "review_note": "Approved English and timing confirmation",
            },
        )
        assert review_resp.status_code == 200
        api_ready = client.get("/api/patients").json()["patients"]
        ready_patient = next(p for p in api_ready if p["id"] == pending.assigned_patient_id)
        assert ready_patient["generation"]["status"] == "ready"
        ready_med = ready_patient["generation"]["carePlan"]["medications"][0]
        assert ready_med["confirmed_times"] == ["08:00"]
        assert ready_med["timing_source"] == "clinician_confirmed"
        assert ready_med["explicit_times"] == []

        # Changing frequency to SOS clears both explicit_times and confirmed_times cleanly.
        updated_sos, _ = provenance.apply_plan_correction(
            pending.plan,
            source_text,
            "medications[0].frequency",
            "SOS",
        )
        assert updated_sos.medications[0].confirmed_times == []
        assert updated_sos.medications[0].confirmed_times_by is None
        assert updated_sos.medications[0].confirmed_times_at is None
        assert updated_sos.medications[0].explicit_times == []

        # Clearing confirmed_times manually logs cleared_confirmed_times.
        clear_resp = client.post(
            "/correct",
            data={
                "csrf_token": csrf,
                "edit_token": edit_token,
                "field_path": "medications[0].confirmed_times",
                "corrected_value": "",
                "correction_note": "Removed confirmed reminder time",
            },
        )
        assert clear_resp.status_code == 200
        assert pending.plan.medications[0].confirmed_times == []
        assert pending.history[-1]["action"] == "cleared_confirmed_times"
    finally:
        web._EDITABLE_WEB_RUNS.clear()
        web._ASSIGNABLE_WEB_RUNS.clear()
        web._PENDING_WEB_RUNS.clear()
