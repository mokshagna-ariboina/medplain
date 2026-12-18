"""Generate local app data using the existing medplain extraction pipeline."""

from __future__ import annotations

import argparse
import importlib
import json
import re
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
APP = Path(__file__).resolve().parents[1]

DATA_DIR = APP / "src" / "data"
ASSET_DIR = APP / "assets" / "fridge-sheets"
SLOT_LABELS = ("morning", "afternoon", "night", "asNeeded")

POST_SURGERY_SUMMARY = """DISCHARGE SUMMARY

Patient: Synthetic Patient A
Admission: 2026-03-10
Discharge: 2026-03-12

Reason for admission:
The patient was admitted with acute appendicitis and had laparoscopic
appendectomy on 2026-03-10.

Discharge diagnosis:
Acute appendicitis, treated with laparoscopic appendectomy. The patient is
stable and going home.

Discharge medications:
- Paracetamol 500 mg by mouth every 8 hours as needed for pain for 3 days.
- Amoxicillin/clavulanate 625 mg by mouth twice daily with food for 5 days.
- Pantoprazole 40 mg by mouth once daily before breakfast for 7 days.

Wound care:
Keep the incision clean and dry. Remove the dressing after 24 hours. Do not
soak the wound until it has healed.

Activity:
Avoid lifting more than 5 kg for 2 weeks. Walk as comfortable.

When to seek help:
Contact the surgical team for fever above 38 C, increasing abdominal pain,
redness or pus at the wound, or repeated vomiting. Seek urgent care for
breathing difficulty.

Follow-up:
See the surgical clinic in 1 week for a wound check.
"""

PATIENT_B_SOURCE = ROOT / "tests" / "fixtures" / "discharge_001.txt"

check_faithfulness: Any = None
build_fridge_sheet_pdf: Any = None
build_timetable: Any = None
create_model_client: Any = None
NeedsReview: Any = ()
extract_care_plan: Any = None
render_english: Any = None
render_telugu: Any = None
review: Any = None
serialize_patient_care_plan: Any = None
translate_plan_items: Any = None
translation_review_reasons: Any = None


def _configure_pipeline() -> None:
    global check_faithfulness
    global build_fridge_sheet_pdf
    global build_timetable
    global create_model_client
    global NeedsReview
    global extract_care_plan
    global render_english
    global render_telugu
    global review
    global serialize_patient_care_plan
    global translate_plan_items
    global translation_review_reasons

    sys.dont_write_bytecode = True
    source_path = str(ROOT / "src")
    if source_path not in sys.path:
        sys.path.insert(0, source_path)
    load_dotenv(ROOT / ".env", override=False)

    check = importlib.import_module("medplain.check")
    fridge_sheet = importlib.import_module("medplain.fridge_sheet")
    model = importlib.import_module("medplain.model")
    planner = importlib.import_module("medplain.planner")
    review = importlib.import_module("medplain.review")
    timing = importlib.import_module("medplain.timing")
    translate_te = importlib.import_module("medplain.translate_te")

    model.GEMINI_CACHE_DIR = APP / ".cache" / "gemini"
    translate_te.TRANSLATION_CACHE_DIR = APP / ".cache" / "translate"
    check_faithfulness = check.check_faithfulness
    build_fridge_sheet_pdf = fridge_sheet.build_fridge_sheet_pdf
    build_timetable = fridge_sheet.build_timetable
    create_model_client = model.create_model_client
    NeedsReview = planner.NeedsReview
    extract_care_plan = planner.extract_care_plan
    render_english = importlib.import_module("medplain.render_english").render_english
    render_telugu = importlib.import_module("medplain.render_telugu").render_telugu
    serialize_patient_care_plan = timing.serialize_patient_care_plan
    translate_plan_items = translate_te.translate_plan_items
    translation_review_reasons = translate_te.translation_review_reasons


def _timetable(plan: Any, source_text: str = "") -> list[dict[str, Any]]:
    return list(build_timetable(plan, source_text=source_text))


def _render_warnings(plan: Any) -> list[dict[str, str]]:
    return [
        {"text": warning.text, "source_quote": warning.source_quote}
        for warning in plan.warnings
        if not getattr(warning, "diagnostic", False)
    ]


def _missing_safety_flags(plan: Any, source_text: str) -> list[str]:
    section = re.search(
        r"^When to seek help:\s*(.*?)(?=^\s*[A-Z][^\n:]{0,80}:\s*$|\Z)",
        source_text,
        re.IGNORECASE | re.MULTILINE | re.DOTALL,
    )
    if section is None:
        return []

    extracted_quotes = [warning.source_quote for warning in plan.warnings]
    extracted_quotes.extend(item.source_quote for item in plan.instructions)
    extracted_quotes.extend(item.source_quote for item in plan.other_advice)
    normalized_quotes = [" ".join(quote.casefold().split()) for quote in extracted_quotes]
    sentences = re.split(r"(?<=[.!?])\s+", " ".join(section.group(1).split()))
    missing = []
    for sentence in sentences:
        normalized = " ".join(sentence.casefold().split()).strip()
        if normalized and not any(normalized in quote for quote in normalized_quotes):
            missing.append(f"Missing source warning: {sentence.strip()}")
    return missing


def _bundle(
    patient_id: str,
    language: str,
    plan: Any,
    patient_text: str,
    source_text: str,
    flags: list[str],
) -> dict[str, Any]:
    timetable = _timetable(plan, source_text=source_text)
    warnings = _render_warnings(plan)
    care_plan = serialize_patient_care_plan(plan, source_text, timetable=timetable)
    return {
        "id": patient_id,
        "language": language,
        "review": {
            "verified": not flags,
            "flags": flags,
            "reviewer": None,
            "timestamp": None,
        },
        "diagnosisSummary": plan.diagnosis_summary.model_dump(),
        "medications": care_plan["medications"],
        "warnings": warnings,
        "followUps": [follow_up.model_dump() for follow_up in plan.follow_ups],
        "lifestyleAdvice": [item.model_dump() for item in plan.lifestyle_advice],
        "activity": care_plan.get("activity", []),
        "instructions": [item.model_dump() for item in plan.instructions],
        "diet": [item.model_dump() for item in plan.diet],
        "stopMedicines": [item.model_dump() for item in plan.stop_medicines],
        "woundCare": [item.model_dump() for item in plan.wound_care],
        "otherAdvice": [item.model_dump() for item in plan.other_advice],
        "allergies": [item.model_dump() for item in plan.allergies],
        "restrictions": [item.model_dump() for item in plan.restrictions],
        "conditionOnDischarge": [item.model_dump() for item in plan.condition_on_discharge],
        "continuePreviousMedications": plan.continue_previous_medications,
        "patientText": patient_text,
        "sourceText": source_text,
        "timetable": timetable,
        "fridgeSheet": {
            "title": "Medicine schedule",
            "diagnosis": plan.diagnosis_summary.text,
            "medicines": timetable,
            "warnings": [warning["text"] for warning in warnings if warning["text"]],
            "stopMedicines": [item.model_dump() for item in plan.stop_medicines],
            "followUps": [item.model_dump() for item in plan.follow_ups],
            "continuePreviousMedications": plan.continue_previous_medications,
        },
        "fridgePdf": f"assets/fridge-sheets/{patient_id}.pdf" if not flags else None,
    }


def generate(patient_id: str, language: str, source_text: str) -> None:
    client = create_model_client()
    plan = extract_care_plan(source_text, client=client)
    if isinstance(plan, NeedsReview):
        raise RuntimeError(f"{patient_id}: extraction needs review; no patient data was exported.")

    bilingual = language == "te" or patient_id == "patient-b"
    translations = None
    if bilingual:
        translations = translate_plan_items(plan, client=client)
    english_text = render_english(plan, translations)
    reports = [check_faithfulness(plan, english_text, source_text)]
    fridge_report = check_faithfulness(plan, render_english(plan), source_text)
    if fridge_report is not reports[0]:
        reports.append(fridge_report)
    telugu_text: str | None = None
    if bilingual:
        telugu_text = render_telugu(plan, translations)
        reports.append(
            check_faithfulness(
                plan,
                telugu_text,
                source_text,
                check_text_fields=False,
                translation_review_reasons=translation_review_reasons(translations),
            )
        )
    patient_text = telugu_text if language == "te" and telugu_text is not None else english_text

    flags = list(
        dict.fromkeys(flag for report in reports for flag in review.report_flags(report))
    )
    flags.extend(_missing_safety_flags(plan, source_text))
    flags = list(dict.fromkeys(flags))
    pdf_path = ASSET_DIR / f"{patient_id}.pdf"
    if not flags:
        pdf_path.parent.mkdir(parents=True, exist_ok=True)
        pdf_path.write_bytes(
            build_fridge_sheet_pdf(plan, source_text, f"patient-app-{patient_id}")
        )
    bundle = _bundle(patient_id, language, plan, patient_text, source_text, flags)
    if bilingual and telugu_text is not None:
        bundle.update(patientTextEn=english_text, patientTextTe=telugu_text)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    (DATA_DIR / f"{patient_id}.json").write_text(
        json.dumps(bundle, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Generated {DATA_DIR / f'{patient_id}.json'}")
    if not flags:
        print(f"Generated {pdf_path}")
    else:
        print(f"{patient_id} requires human review: {'; '.join(flags)}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--patient", choices=("patient-a", "patient-b"))
    parser.add_argument("--patient-b-summary", type=Path, default=PATIENT_B_SOURCE)
    args = parser.parse_args()
    errors = []
    for patient_id in ("patient-a", "patient-b"):
        if args.patient is not None and patient_id != args.patient:
            continue
        try:
            if patient_id == "patient-a":
                generate(patient_id, "te", POST_SURGERY_SUMMARY)
            else:
                if not args.patient_b_summary.is_file():
                    raise FileNotFoundError(
                        f"Summary file not found: {args.patient_b_summary}. "
                        "Pass --patient-b-summary <path> to export patient-b."
                    )
                generate(
                    patient_id,
                    "en",
                    args.patient_b_summary.read_text(encoding="utf-8-sig"),
                )
        except Exception as error:
            errors.append(f"{patient_id}: {error}")
    if errors:
        raise SystemExit("\n".join(errors))


_configure_pipeline()


if __name__ == "__main__":
    main()
