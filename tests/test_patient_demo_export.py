import json
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from medplain import model, translate_te
from medplain.schema import CarePlan

SCRIPT = Path(__file__).resolve().parents[1] / "patient-app/scripts/generate_demo_data.py"


@pytest.fixture
def exporter(monkeypatch: pytest.MonkeyPatch) -> dict:
    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.setattr(sys, "dont_write_bytecode", sys.dont_write_bytecode)
    monkeypatch.setattr(model, "GEMINI_CACHE_DIR", model.GEMINI_CACHE_DIR)
    monkeypatch.setattr(translate_te, "TRANSLATION_CACHE_DIR", translate_te.TRANSLATION_CACHE_DIR)
    return runpy.run_path(str(SCRIPT))["generate"].__globals__


def test_patient_b_export_includes_bilingual_source_stops_and_continue(
    exporter: dict, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    source = "Synthetic test. Stop Example 5 mg. Continue previous medicines as before."
    plan = CarePlan.model_validate(
        {
            "diagnosis_summary": {"text": "Synthetic test.", "source_quote": "Synthetic test."},
            "medications": [], "warnings": [], "follow_ups": [], "lifestyle_advice": [],
            "stop_medicines": [{"text": "Example 5 mg", "source_quote": "Stop Example 5 mg."}],
            "continue_previous_medications": True,
        },
        context={"source_text": source},
    )
    calls = []

    def translate(plan_arg: CarePlan, *, client: object) -> dict:
        calls.append(plan_arg)
        return {}

    monkeypatch.setitem(exporter, "DATA_DIR", tmp_path)
    monkeypatch.setitem(exporter, "ASSET_DIR", tmp_path)
    monkeypatch.setitem(exporter, "extract_care_plan", lambda *_a, **_kw: plan)
    monkeypatch.setitem(exporter, "create_model_client", object)
    monkeypatch.setitem(exporter, "translate_plan_items", translate)
    monkeypatch.setitem(exporter, "check_faithfulness", lambda *_a, **_kw: SimpleNamespace(
        unverified_tokens=("example flag",), unused_safety_segments=(),
        missing_required_sections=(), translation_review_reasons=(), verified=False,
    ))
    exporter["generate"]("patient-b", "en", source)
    saved = json.loads((tmp_path / "patient-b.json").read_text(encoding="utf-8"))
    assert calls == [plan]
    assert saved["language"] == "en"
    assert saved["patientText"] == saved["patientTextEn"]
    assert "ఆపాల్సిన మందులు" in saved["patientTextTe"]
    assert "Example 5 mg" in saved["patientTextTe"]
    assert "మునుపటి మందులు" in saved["patientTextTe"]
    assert saved["review"]["verified"] is False
    assert not (tmp_path / "patient-b.pdf").exists()


def test_patient_b_only_cli_leaves_patient_a_untouched(
    exporter: dict, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    source = tmp_path / "original-b.txt"
    source.write_text("Synthetic test.", encoding="utf-8")
    calls = []
    monkeypatch.setitem(exporter, "generate", lambda *args: calls.append(args))
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--patient", "patient-b",
                                      "--patient-b-summary", str(source)])
    exporter["main"]()
    assert calls == [("patient-b", "en", "Synthetic test.")]


def test_default_patient_b_fixture_exists_and_preserves_timing_metadata(
    exporter: dict, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    default_source = exporter["PATIENT_B_SOURCE"]
    assert default_source.is_file()
    source = (
        "DISCHARGE SUMMARY\n"
        "Type 2 diabetes.\n"
        "- Metformin 500 mg at 8:00 AM daily.\n"
    )
    plan = CarePlan.model_validate(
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
        context={"source_text": source},
    )
    monkeypatch.setitem(exporter, "DATA_DIR", tmp_path)
    monkeypatch.setitem(exporter, "ASSET_DIR", tmp_path)
    monkeypatch.setitem(exporter, "extract_care_plan", lambda *_a, **_kw: plan)
    monkeypatch.setitem(exporter, "create_model_client", object)
    monkeypatch.setitem(exporter, "translate_plan_items", lambda *_a, **_kw: {})
    monkeypatch.setitem(
        exporter,
        "build_fridge_sheet_pdf",
        lambda *_a, **_kw: b"%PDF-1.4",
    )
    monkeypatch.setitem(
        exporter,
        "check_faithfulness",
        lambda *_a, **_kw: SimpleNamespace(
            unverified_tokens=(),
            unused_safety_segments=(),
            missing_required_sections=(),
            translation_review_reasons=(),
            verified=True,
        ),
    )

    exporter["generate"]("patient-b", "en", source)
    saved = json.loads((tmp_path / "patient-b.json").read_text(encoding="utf-8"))
    assert saved["review"]["verified"] is True
    assert saved["timetable"][0]["explicitTimes"] == ["08:00"]
    assert saved["timetable"][0]["timingSource"] == "explicit_clock"
    assert saved["medications"][0]["timing_source"] == "explicit_clock"
    assert saved["fridgePdf"] == "assets/fridge-sheets/patient-b.pdf"


def test_patient_a_export_includes_bilingual_texts(
    exporter: dict, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    source = "DISCHARGE SUMMARY\nAcute appendicitis.\n- Paracetamol 500 mg once daily."
    plan = CarePlan.model_validate(
        {
            "diagnosis_summary": {
                "text": "Acute appendicitis.",
                "source_quote": "Acute appendicitis.",
            },
            "medications": [
                {
                    "name": "Paracetamol",
                    "dose": "500 mg",
                    "frequency": "once daily",
                    "source_quote": "- Paracetamol 500 mg once daily.",
                }
            ],
            "warnings": [],
            "follow_ups": [],
            "lifestyle_advice": [],
        },
        context={"source_text": source},
    )
    monkeypatch.setitem(exporter, "DATA_DIR", tmp_path)
    monkeypatch.setitem(exporter, "ASSET_DIR", tmp_path)
    monkeypatch.setitem(exporter, "extract_care_plan", lambda *_a, **_kw: plan)
    monkeypatch.setitem(exporter, "create_model_client", object)
    monkeypatch.setitem(exporter, "translate_plan_items", lambda *_a, **_kw: {})
    monkeypatch.setitem(
        exporter,
        "check_faithfulness",
        lambda *_a, **_kw: SimpleNamespace(
            unverified_tokens=("flag",),
            unused_safety_segments=(),
            missing_required_sections=(),
            translation_review_reasons=(),
            verified=False,
        ),
    )

    exporter["generate"]("patient-a", "te", source)
    saved = json.loads((tmp_path / "patient-a.json").read_text(encoding="utf-8"))
    assert saved["language"] == "te"
    assert saved["patientText"] == saved["patientTextTe"]
    assert "Paracetamol" in saved["patientTextEn"]
    assert "Paracetamol 500 mg" in saved["patientTextTe"]
