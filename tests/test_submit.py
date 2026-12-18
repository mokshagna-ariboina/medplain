import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest
from openai import APIStatusError

from medplain import model, paths, submit
from medplain.schema import CarePlan


def plan_for(summary: str) -> CarePlan:
    return CarePlan.model_validate(
        {
            "diagnosis_summary": {
                "text": "Type 2 diabetes.",
                "source_quote": "Type 2 diabetes.",
            },
            "medications": [
                {
                    "name": "Metformin",
                    "dose": "500 mg",
                    "frequency": "twice daily",
                    "duration_days": 7,
                    "duration_text": "one week",
                    "with_food": True,
                    "source_quote": "Tab Metformin 500 mg twice daily with food for one week.",
                }
            ],
            "warnings": [
                {
                    "text": "Seek urgent care for chest pain.",
                    "source_quote": "Seek urgent care for chest pain.",
                }
            ],
            "follow_ups": [
                {
                    "instruction": "Review with Dr. Y on 01/02/2026.",
                    "when": "01/02/2026",
                    "bring": ["glucose log"],
                    "source_quote": "Review with Dr. Y on 01/02/2026.",
                }
            ],
            "lifestyle_advice": [],
            "instructions": [{"text": "Walk daily.", "source_quote": "Walk daily."}],
            "condition_on_discharge": [],
            "diet": [{"text": "Regular.", "source_quote": "Regular."}],
            "stop_medicines": [{"text": "Aspirin 81 mg", "source_quote": "Aspirin 81 mg"}],
            "wound_care": [{"text": "Keep dressing dry.", "source_quote": "Keep dressing dry."}],
            "other_advice": [
                {"text": "Keep a daily record.", "source_quote": "Keep a daily record."}
            ],
            "continue_previous_medications": True,
        },
        context={"source_text": summary},
    )


def mapping_summary() -> str:
    return (
        "Type 2 diabetes.\n"
        "DISCHARGE MEDICATIONS:\n"
        "Tab Metformin 500 mg twice daily with food for one week.\n"
        "ACTIVITY AND LIMITATIONS:\n"
        "Walk daily.\n"
        "DIET:\n"
        "Regular.\n"
        "FOLLOWUP:\n"
        "Review with Dr. Y on 01/02/2026.\n"
        "Seek urgent care for chest pain.\n"
        "Aspirin 81 mg\n"
        "Keep dressing dry.\n"
        "Keep a daily record."
    )


def test_plain_text_copy_share_detects_verbatim_advice_but_not_a_rewrite() -> None:
    source_advice = "Call your clinician for persistent vomiting."

    assert submit._plain_text_copy_share(source_advice, source_advice) > 0.30
    assert (
        submit._plain_text_copy_share(
            source_advice,
            "Contact the medical team if vomiting continues.",
        )
        < 0.30
    )


@pytest.mark.parametrize(
    "instruction",
    [
        "Walking is encouraged.",
        "Ambulation with assistance.",
        "Mobilise as tolerated.",
        "Do the prescribed exercise.",
        "Attend physiotherapy.",
        "Use stairs carefully.",
        "Avoid heavy lifting.",
        "Do not squat.",
        "Limit standing.",
        "Avoid prolonged sitting.",
        "Take rest.",
        "Rest as needed.",
        "Maintain a safe sleep position.",
    ],
)
def test_instruction_keyword_is_categorized_as_activity(instruction: str) -> None:
    assert submit._instruction_category(instruction, instruction) == "activity"


def test_instruction_without_activity_keyword_remains_other_advice() -> None:
    instruction = "Bring your medication list."

    assert submit._instruction_category(instruction, instruction) == "other_advice"


@pytest.mark.parametrize(
    "instruction",
    ["Rest of the day indoors.", "The rest of the medicines are listed below."],
)
def test_rest_mentions_without_rest_advice_remain_other_advice(
    instruction: str,
) -> None:
    assert submit._instruction_category(instruction, instruction) == "other_advice"


@pytest.mark.parametrize(
    "continue_previous",
    (True, False),
)
def test_plain_text_generation_handles_previous_medicines_flag(
    continue_previous: bool,
) -> None:
    source = mapping_summary()
    plan = plan_for(source).model_copy(update={"continue_previous_medications": continue_previous})
    client = MagicMock()
    client.chat.completions.create.return_value.choices[
        0
    ].message.content = "Take 500 mg. Use Metformin twice daily for one week. Review on 01/02/2026."

    plain_text, _, grade, missing_items = submit._generate_plain_text_en(source, plan, client)

    sentence = "Continue the medicines you were already taking as before."
    assert (sentence in plain_text) is continue_previous
    assert grade <= submit._PLAIN_TEXT_GRADE_THRESHOLD
    assert missing_items == 0


def test_plain_text_generation_retries_high_copy_share_once_and_returns_share() -> None:
    source = mapping_summary()
    plan = plan_for(source).model_copy(update={"continue_previous_medications": False})
    client = MagicMock()
    client.chat.completions.create.return_value.choices[0].message.content = source

    plain_text, copy_share, grade, missing_items = submit._generate_plain_text_en(
        source,
        plan,
        client,
    )

    assert plain_text == source
    assert copy_share > 0.30
    assert missing_items == 0
    assert grade <= submit._PLAIN_TEXT_GRADE_THRESHOLD
    assert client.chat.completions.create.call_count == 2
    retry_prompt = client.chat.completions.create.call_args_list[1].kwargs["messages"][1]["content"]
    assert "Your previous draft failed one or more checks" in retry_prompt
    prediction = submit._prediction_object(
        "H2S-001",
        source,
        plan,
        plain_text,
        "",
        copy_share,
        grade,
        missing_items,
    )
    assert prediction["plain_text_en_copy_share"] == copy_share
    assert prediction["plain_text_en_grade"] == grade
    assert prediction["plain_text_en_missing_items"] == 0


def test_plain_text_missing_medicine_name_triggers_retry() -> None:
    source = mapping_summary()
    plan = plan_for(source).model_copy(update={"continue_previous_medications": False})
    client = MagicMock()
    client.chat.completions.create.side_effect = [
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content=("Take 500 mg. Use twice daily for one week. Review on 01/02/2026.")
                    )
                )
            ]
        ),
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content=(
                            "Take 500 mg. Use Metformin twice daily for one week. "
                            "Review on 01/02/2026."
                        )
                    )
                )
            ]
        ),
    ]

    plain_text, _, _, missing_items = submit._generate_plain_text_en(source, plan, client)

    assert "Metformin" in plain_text
    assert missing_items == 0
    assert client.chat.completions.create.call_count == 2
    retry_prompt = client.chat.completions.create.call_args_list[1].kwargs["messages"][1]["content"]
    assert "Include every item below exactly as written" in retry_prompt
    assert "- Metformin" in retry_prompt


def test_plain_text_with_two_doses_for_one_medicine_triggers_retry() -> None:
    source = mapping_summary()
    plan = plan_for(source).model_copy(update={"continue_previous_medications": False})
    medication = plan.medications[0].model_copy(
        update={
            "name": "Spironolactone",
            "dose": "25 mg",
            "frequency": "once daily",
            "source_quote": "Spironolactone 25 mg once daily.",
        }
    )
    plan = plan.model_copy(update={"medications": [medication]})
    conflicting_text = (
        "Spironolactone 2.5 mg, not 25 mg. Take once daily for one week. Review on 01/02/2026."
    )
    clean_text = "Spironolactone 25 mg once daily for one week. Review on 01/02/2026."
    client = MagicMock()
    client.chat.completions.create.side_effect = [
        SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=conflicting_text))]
        ),
        SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=clean_text))]),
    ]

    assert submit._medicine_dose_conflicts(plan, conflicting_text)
    plain_text, _, _, missing_items = submit._generate_plain_text_en(source, plan, client)

    assert plain_text == clean_text
    assert submit._medicine_dose_conflicts(plan, plain_text) == []
    assert missing_items == 0
    assert client.chat.completions.create.call_count == 2


def test_plain_text_high_grade_is_detected_and_recorded_after_retry() -> None:
    source = mapping_summary()
    plan = plan_for(source).model_copy(update={"continue_previous_medications": False})
    verbose_rewrite = (
        "Take 500 mg. Use Metformin twice daily for one week. Review on 01/02/2026. "
        "The individualized therapeutic implementation requires comprehensive coordination "
        "and communication with multidisciplinary clinical professionals regarding medication "
        "administration and subsequent evaluation."
    )
    client = MagicMock()
    client.chat.completions.create.return_value.choices[0].message.content = verbose_rewrite

    plain_text, copy_share, grade, missing_items = submit._generate_plain_text_en(
        source,
        plan,
        client,
    )

    assert plain_text == verbose_rewrite
    assert copy_share <= 0.30
    assert grade > 9
    assert missing_items == 0
    assert client.chat.completions.create.call_count == 2
    prediction = submit._prediction_object(
        "H2S-001",
        source,
        plan,
        plain_text,
        "",
        plain_text_en_grade=grade,
        plain_text_en_missing_items=missing_items,
    )
    assert prediction["plain_text_en_grade"] == grade
    assert prediction["plain_text_en_missing_items"] == 0


def test_good_plain_text_passes_coverage_readability_and_copy_checks() -> None:
    source = mapping_summary()
    plan = plan_for(source).model_copy(update={"continue_previous_medications": False})
    rewrite = "Take 500 mg. Use Metformin twice daily for one week. Review on 01/02/2026."
    client = MagicMock()
    client.chat.completions.create.return_value.choices[0].message.content = rewrite

    plain_text, copy_share, grade, missing_items = submit._generate_plain_text_en(
        source,
        plan,
        client,
    )

    assert plain_text == rewrite
    assert copy_share <= 0.30
    assert grade <= 9
    assert missing_items == 0
    assert submit._medicine_dose_conflicts(plan, plain_text) == []
    assert client.chat.completions.create.call_count == 1


def test_prediction_mapping_includes_organiser_fields_and_readability() -> None:
    source = mapping_summary()

    prediction = submit._prediction_object(
        "H2S-001",
        source,
        plan_for(source),
        "Take 500 mg by mouth twice daily with food for one week.",
        "రోజుకు రెండుసార్లు.",
    )

    assert set(prediction) == {
        "summary_id",
        "care_plan",
        "plain_text_en",
        "translation",
        "readability",
    }
    care_plan = prediction["care_plan"]
    assert care_plan["medicines"][0] == {
        "name": "Metformin",
        "dose": "500 mg",
        "frequency": "twice daily",
        "timing": "with food",
        "duration": "one week",
        "how_to_take_plain": "Take 500 mg twice daily with food for one week.",
    }
    assert care_plan["warning_signs"] == ["Seek urgent care for chest pain."]
    assert care_plan["stop_medicines"] == ["Aspirin 81 mg"]
    assert care_plan["diet"] == ["Regular."]
    assert care_plan["activity"] == ["Walk daily."]
    assert care_plan["wound_care"] == ["Keep dressing dry."]
    assert care_plan["other_advice"] == ["Keep a daily record."]
    assert care_plan["continue_previous_medications"] is True
    assert care_plan["follow_ups"] == [
        {
            "date": "2026-02-01",
            "with_whom": "Dr. Y",
            "purpose": "Review with Dr. Y on 01/02/2026.",
            "bring": ["glucose log"],
        }
    ]
    assert prediction["translation"] == {
        "language_code": "te",
        "text": "రోజుకు రెండుసార్లు.",
    }
    assert prediction["readability"]["metric"] == "flesch_kincaid_grade"
    assert isinstance(prediction["readability"]["score"], float)


@pytest.mark.parametrize(
    ("duration_text", "duration_days", "expected_duration"),
    (
        ("3 months", 90, "3 months"),
        ("until the next visit", None, "till review"),
        ("life long", None, "lifelong"),
    ),
)
def test_submission_duration_matches_organizer_duration_categories(
    duration_text: str,
    duration_days: int | None,
    expected_duration: str,
) -> None:
    source = mapping_summary()
    plan = plan_for(source)
    medication = plan.medications[0].model_copy(
        update={"duration_text": duration_text, "duration_days": duration_days}
    )
    plan = plan.model_copy(update={"medications": [medication]})

    prediction = submit._prediction_object("H2S-001", source, plan, "", "")

    assert prediction["care_plan"]["medicines"][0]["duration"] == expected_duration


@pytest.mark.parametrize(
    ("source_dose", "expected_dose"),
    (
        ("1 tab", "1 tablets"),
        ("3 tabs", "3 tablets"),
        ("60,000 IU", "60000 IU"),
        ("1 puff", "1 puffs"),
        ("10 units", "10 units"),
    ),
)
def test_submission_dose_mapping_uses_organizer_count_spelling(
    source_dose: str,
    expected_dose: str,
) -> None:
    source = mapping_summary()
    plan = plan_for(source)
    medication = plan.medications[0].model_copy(update={"dose": source_dose})
    plan = plan.model_copy(update={"medications": [medication]})

    prediction = submit._prediction_object("H2S-001", source, plan, "", "")

    assert prediction["care_plan"]["medicines"][0]["dose"] == expected_dose


@pytest.mark.parametrize(
    ("name", "dose", "source_row", "expected_dose"),
    (
        ("Ceftum", "500 mg", "1) T. Ceftum 500 mg BD", "500 mg"),
        ("Cefuroxime", "500 mg", "1) T. Cefuroxime 500 mg BD", "500 mg"),
        ("Ceftum", None, "1) T. Ceftum BD", ""),
    ),
)
def test_submission_dose_is_independent_of_medicine_name(
    name: str,
    dose: str | None,
    source_row: str,
    expected_dose: str,
) -> None:
    source = f"Type 2 diabetes.\nDISCHARGE MEDICATIONS:\n{source_row}"
    plan = CarePlan.model_validate(
        {
            "diagnosis_summary": {
                "text": "Type 2 diabetes.",
                "source_quote": "Type 2 diabetes.",
            },
            "medications": [
                {
                    "name": name,
                    "dose": dose,
                    "frequency": "twice a day",
                    "source_quote": source_row,
                }
            ],
            "warnings": [],
            "follow_ups": [],
            "lifestyle_advice": [],
        },
        context={"source_text": source},
    )

    prediction = submit._prediction_object("H2S-001", source, plan, "", "")
    medicine = prediction["care_plan"]["medicines"][0]

    assert medicine["name"] == name
    assert medicine["dose"] == expected_dose


def test_submission_exports_model_grounded_bare_strength_with_inferred_unit() -> None:
    source = "Type 2 diabetes.\nDISCHARGE MEDICATIONS:\n1) T. Ceftum 500 BD PC x 5/7"
    plan = CarePlan.model_validate(
        {
            "diagnosis_summary": {
                "text": "Type 2 diabetes.",
                "source_quote": "Type 2 diabetes.",
            },
            "medications": [
                {
                    "name": "Ceftum",
                    "dose": "500 mg",
                    "frequency": "twice a day",
                    "source_quote": "1) T. Ceftum 500 BD PC x 5/7",
                }
            ],
            "warnings": [],
            "follow_ups": [],
            "lifestyle_advice": [],
        },
        context={"source_text": source},
    )

    prediction = submit._prediction_object("H2S-001", source, plan, "", "")

    assert prediction["care_plan"]["medicines"][0]["dose"] == "500 mg"


def test_prediction_mapping_drops_follow_ups_without_real_dates() -> None:
    source = mapping_summary()
    plan = plan_for(source)
    follow_up = plan.follow_ups[0].model_copy(
        update={
            "instruction": "Review with Dr. Y after 2 weeks.",
            "when": "after 2 weeks",
        }
    )
    invalid_follow_up = follow_up.model_copy(
        update={
            "instruction": "Review with Dr. Y on 2026-02-30.",
            "when": "2026-02-30",
        }
    )
    plan = plan.model_copy(update={"follow_ups": [follow_up, invalid_follow_up]})

    prediction = submit._prediction_object("H2S-001", source, plan, "", "")

    assert prediction["care_plan"]["follow_ups"] == []


def test_prediction_mapping_still_drops_a_follow_up_with_no_date() -> None:
    source = mapping_summary()
    plan = plan_for(source)
    undated = plan.follow_ups[0].model_copy(
        update={
            "instruction": "Review with Dr. Y at the next appointment.",
            "when": None,
        }
    )
    plan = plan.model_copy(update={"follow_ups": [undated]})

    prediction = submit._prediction_object("H2S-001", source, plan, "", "")

    assert prediction["care_plan"]["follow_ups"] == []


def test_prediction_mapping_anchors_relative_follow_up_to_discharge_date() -> None:
    source = mapping_summary().replace("Type 2 diabetes.", "DOD - 01/02/2026.\nType 2 diabetes.")
    plan = plan_for(source)
    follow_up = plan.follow_ups[0].model_copy(
        update={
            "instruction": "Review with Dr. Y after 2 weeks.",
            "when": "after 2 weeks",
        }
    )
    plan = plan.model_copy(update={"follow_ups": [follow_up]})

    prediction = submit._prediction_object("H2S-001", source, plan, "", "")

    assert prediction["care_plan"]["follow_ups"][0]["date"] == "2026-02-15"


@pytest.mark.parametrize(
    ("source_date", "expected"),
    [
        ("20-02-2026", "2026-02-20"),
        ("05/06/2026", "2026-06-05"),
        ("07.07.2026", "2026-07-07"),
        ("17th September 2026", "2026-09-17"),
        ("21st October 2026", "2026-10-21"),
        ("20 Jul 2026", "2026-07-20"),
        ("01-May-26", "2026-05-01"),
    ],
)
def test_date_parser_handles_organiser_date_formats(source_date: str, expected: str) -> None:
    assert submit._date_as_iso(source_date) == expected


def test_default_test_output_path(tmp_path: Path, monkeypatch) -> None:
    assert submit.default_output_path("test") == Path("submission") / "H2_predictions.jsonl"

    outer = tmp_path
    code = outer / "FULL_CODE"
    module_file = code / "src" / "medplain" / "paths.py"
    module_file.parent.mkdir(parents=True)
    module_file.touch()
    (code / "pyproject.toml").touch()
    (outer / "submission").mkdir()

    monkeypatch.setattr(paths, "__file__", str(module_file))
    paths.code_root.cache_clear()
    paths.repo_root.cache_clear()
    try:
        assert paths.code_root() == code
        assert paths.repo_root() == outer
    finally:
        paths.code_root.cache_clear()
        paths.repo_root.cache_clear()


def test_flesch_kincaid_grade_formula_and_empty_text() -> None:
    assert submit._flesch_kincaid_grade("") == 0.0
    assert submit._flesch_kincaid_grade("The cat sat.") == -2.62


def test_checker_enforces_required_keys_lengths_and_expected_ids(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(submit, "load_summary_ids", lambda split: ["H2S-001", "H2S-002"])
    prediction = submit._minimal_prediction("H2S-001")
    prediction["care_plan"]["medicines"] = [
        {
            "name": "M" * 301,
            "dose": "",
            "frequency": "",
            "timing": "",
            "duration": "",
            "how_to_take_plain": "H" * 1001,
        }
    ]
    prediction["care_plan"].pop("diet")
    path = tmp_path / "predictions.jsonl"
    path.write_text(json.dumps(prediction) + "\n", encoding="utf-8")

    errors = submit.check_submission_file(path, "dev")

    assert any("name exceeds 300 characters" in error for error in errors)
    assert any("missing required key 'diet'" in error for error in errors)
    assert any("missing summary_id 'H2S-002'" in error for error in errors)
    assert not any("how_to_take_plain exceeds" in error for error in errors)


def test_checker_requires_exact_top_level_and_care_plan_keys() -> None:
    for key in submit._TOP_LEVEL_KEYS:
        prediction = submit._minimal_prediction("H2S-001")
        prediction.pop(key)
        assert any(
            f"missing required key '{key}'" in error
            for error in submit._prediction_errors(prediction)
        )

    for key in submit._CARE_PLAN_KEYS:
        prediction = submit._minimal_prediction("H2S-001")
        prediction["care_plan"].pop(key)
        assert any(
            f"missing required key '{key}'" in error
            for error in submit._prediction_errors(prediction)
        )

    for key in submit._CARE_PLAN_KEYS:
        prediction = submit._minimal_prediction("H2S-001")
        prediction["care_plan"][key] = None
        assert any(
            f"care_plan.{key} must be an array" in error
            for error in submit._prediction_errors(prediction)
        )

    prediction = submit._minimal_prediction("H2S-001")
    for key in ("wound_care", "other_advice", "continue_previous_medications"):
        prediction["care_plan"].pop(key)
    assert submit._prediction_errors(prediction) == []


def test_checker_requires_all_medicine_fields_and_allows_nulls() -> None:
    prediction = submit._minimal_prediction("H2S-001")
    prediction["care_plan"]["medicines"] = [{key: None for key in submit._MEDICINE_KEYS}]
    assert submit._prediction_errors(prediction) == []

    for key in submit._MEDICINE_KEYS:
        invalid = submit._minimal_prediction("H2S-001")
        invalid["care_plan"]["medicines"] = [{field: None for field in submit._MEDICINE_KEYS}]
        invalid["care_plan"]["medicines"][0].pop(key)
        assert any(
            f"care_plan.medicines[0] is missing required key '{key}'" in error
            for error in submit._prediction_errors(invalid)
        )


def test_checker_requires_follow_up_and_translation_fields() -> None:
    for key in submit._FOLLOW_UP_KEYS:
        prediction = submit._minimal_prediction("H2S-001")
        prediction["care_plan"]["follow_ups"] = [
            {"date": "2026-02-20", "with_whom": None, "purpose": None}
        ]
        prediction["care_plan"]["follow_ups"][0].pop(key)
        assert any(
            f"care_plan.follow_ups[0] is missing required key '{key}'" in error
            for error in submit._prediction_errors(prediction)
        )

    for key in ("language_code", "text"):
        prediction = submit._minimal_prediction("H2S-001")
        prediction["translation"].pop(key)
        assert any(
            f"translation is missing required key '{key}'" in error
            for error in submit._prediction_errors(prediction)
        )


def test_checker_rejects_empty_and_impossible_follow_up_dates() -> None:
    for invalid_date in ("", "20-02-2026", "2026-02-30", "2026-2-20"):
        prediction = submit._minimal_prediction("H2S-001")
        prediction["care_plan"]["follow_ups"] = [
            {"date": invalid_date, "with_whom": None, "purpose": None}
        ]
        assert any(
            "date must be a real date in YYYY-MM-DD format" in error
            for error in submit._prediction_errors(prediction)
        )


def test_submission_file_checker_rejects_empty_follow_up_date(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(submit, "load_summary_ids", lambda split: ["H2S-001"])
    prediction = submit._minimal_prediction("H2S-001")
    prediction["care_plan"]["follow_ups"] = [{"date": "", "with_whom": "", "purpose": ""}]
    path = tmp_path / "predictions.jsonl"
    path.write_text(json.dumps(prediction) + "\n", encoding="utf-8")

    errors = submit.check_submission_file(path)

    assert any("care_plan.follow_ups[0].date must be a real date" in error for error in errors)


def test_checker_allows_nullable_follow_up_with_whom_and_purpose() -> None:
    prediction = submit._minimal_prediction("H2S-001")
    prediction["care_plan"]["follow_ups"] = [
        {"date": "2026-02-20", "with_whom": None, "purpose": None}
    ]
    assert submit._prediction_errors(prediction) == []


def test_checker_requires_string_list_entries_and_follow_up_types() -> None:
    prediction = submit._minimal_prediction("H2S-001")
    prediction["care_plan"]["stop_medicines"] = [None]
    prediction["care_plan"]["warning_signs"] = [1]
    prediction["care_plan"]["follow_ups"] = [
        {"date": "2026-02-20", "with_whom": 3, "purpose": False}
    ]

    errors = submit._prediction_errors(prediction)

    assert any("care_plan.stop_medicines[0] must be a string" in error for error in errors)
    assert any("care_plan.warning_signs[0] must be a string" in error for error in errors)
    assert any("follow_ups[0].with_whom must be a string" in error for error in errors)
    assert any("follow_ups[0].purpose must be a string" in error for error in errors)


def test_checker_reports_malformed_and_duplicated_ids(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(submit, "load_summary_ids", lambda split: ["H2S-001"])
    prediction = submit._minimal_prediction("H2S-001")
    path = tmp_path / "predictions.jsonl"
    path.write_text(
        "{malformed}\n" + json.dumps(prediction) + "\n" + json.dumps(prediction) + "\n",
        encoding="utf-8",
    )

    errors = submit.check_submission_file(path)

    assert any("line 1 is malformed JSON" in error for error in errors)
    assert any("appears 2 times" in error for error in errors)


def test_checker_uses_the_requested_large_text_limits() -> None:
    prediction = submit._minimal_prediction("H2S-001")
    long_text = "x" * 1000
    prediction["plain_text_en"] = long_text
    prediction["translation"]["text"] = long_text
    prediction["care_plan"]["warning_signs"] = [long_text]
    prediction["care_plan"]["diet"] = [long_text]
    prediction["care_plan"]["activity"] = [long_text]
    errors = submit._prediction_errors(prediction)

    assert not any(
        field in error
        for error in errors
        for field in (
            "plain_text_en",
            "translation.text",
            "care_plan.warning_signs",
            "care_plan.diet",
            "care_plan.activity",
        )
    )

    prediction["care_plan"]["activity"] = ["x" * 100_001]
    assert any(
        "care_plan.activity.0 exceeds 100000 characters" in error
        for error in submit._prediction_errors(prediction)
    )


def test_checker_applies_all_organiser_string_limits() -> None:
    prediction = submit._minimal_prediction("H2S-001")
    prediction["care_plan"]["medicines"] = [
        {
            "name": "x" * 301,
            "dose": "x" * 301,
            "frequency": "x" * 301,
            "timing": "x" * 301,
            "duration": "x" * 301,
            "how_to_take_plain": "x" * 100_001,
        }
    ]
    prediction["care_plan"]["stop_medicines"] = ["x" * 301]
    prediction["care_plan"]["follow_ups"] = [
        {"date": "x" * 301, "with_whom": "x" * 301, "purpose": "x" * 100_001}
    ]
    prediction["plain_text_en"] = "x" * 100_001
    prediction["translation"]["text"] = "x" * 100_001
    prediction["care_plan"]["warning_signs"] = ["x" * 100_001]
    prediction["care_plan"]["diet"] = ["x" * 100_001]
    prediction["care_plan"]["activity"] = ["x" * 100_001]

    errors = submit._prediction_errors(prediction)

    for path in (
        "care_plan.medicines.0.name",
        "care_plan.medicines.0.dose",
        "care_plan.medicines.0.frequency",
        "care_plan.medicines.0.timing",
        "care_plan.medicines.0.duration",
        "care_plan.medicines.0.how_to_take_plain",
        "care_plan.stop_medicines.0",
        "care_plan.follow_ups.0.date",
        "care_plan.follow_ups.0.with_whom",
        "care_plan.follow_ups.0.purpose",
        "plain_text_en",
        "translation.text",
        "care_plan.warning_signs.0",
        "care_plan.diet.0",
        "care_plan.activity.0",
    ):
        assert any(f"{path} exceeds" in error for error in errors), path


def test_checker_normalizes_and_restricts_translation_language_code() -> None:
    prediction = submit._minimal_prediction("H2S-001")
    prediction["translation"]["language_code"] = "TE"

    assert submit._prediction_errors(prediction) == []
    assert prediction["translation"]["language_code"] == "te"

    prediction["translation"]["language_code"] = "xx"
    assert any(
        "translation.language_code 'xx' is not allowed" in error
        for error in submit._prediction_errors(prediction)
    )


@pytest.mark.parametrize("score", [float("inf"), float("-inf"), float("nan"), True, "1.5"])
def test_checker_rejects_non_finite_or_non_numeric_readability_scores(score) -> None:
    prediction = submit._minimal_prediction("H2S-001")
    prediction["readability"]["score"] = score

    assert any(
        "readability.score must be a finite number or null" in error
        for error in submit._prediction_errors(prediction)
    )


def test_checker_allows_null_readability_score_and_requires_metric_string() -> None:
    prediction = submit._minimal_prediction("H2S-001")
    prediction["readability"]["score"] = None
    assert submit._prediction_errors(prediction) == []

    prediction["readability"]["metric"] = None
    assert any(
        "readability.metric must be a string" in error
        for error in submit._prediction_errors(prediction)
    )


def test_checker_rejects_invalid_utf8_and_lone_surrogates(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(submit, "load_summary_ids", lambda split: ["H2S-001"])
    path = tmp_path / "predictions.jsonl"
    path.write_bytes(b"\xff")
    assert any("not valid UTF-8" in error for error in submit.check_submission_file(path))

    prediction = submit._minimal_prediction("H2S-001")
    prediction["translation"]["text"] = "\ud800"
    path.write_text(json.dumps(prediction) + "\n", encoding="utf-8")
    assert any(
        "character that is not valid UTF-8" in error for error in submit.check_submission_file(path)
    )


def test_checker_requires_one_json_object_per_nonblank_line(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(submit, "load_summary_ids", lambda split: ["H2S-001"])
    path = tmp_path / "predictions.jsonl"
    prediction = submit._minimal_prediction("H2S-001")
    path.write_text("\n[]\n" + json.dumps(prediction) + "\n", encoding="utf-8")

    errors = submit.check_submission_file(path)

    assert any("line 2 must contain a JSON object" in error for error in errors)
    assert not any("line 1" in error for error in errors)


def test_export_skips_failed_summary_and_records_failure(
    tmp_path: Path,
    monkeypatch,
    capsys,
) -> None:
    summary_id = "H2S-001"
    monkeypatch.setattr(submit, "load_summary_ids", lambda split: [summary_id])
    monkeypatch.setattr(submit, "create_model_client", lambda: SimpleNamespace())

    def fail_generation(summary_id: str, client: object) -> dict:
        raise model.ModelUnavailableError(["gemini key 1: HTTP 503 server error"])

    monkeypatch.setattr(submit, "_build_prediction", fail_generation)
    destination = tmp_path / "predictions.jsonl"
    failures_path = submit._failures_path(destination)

    assert submit.export_submission("dev", destination) == 1

    assert destination.read_text(encoding="utf-8") == ""
    failures = [json.loads(line) for line in failures_path.read_text(encoding="utf-8").splitlines()]
    assert failures == [
        {
            "summary_id": summary_id,
            "reason": "All configured model attempts failed: - gemini key 1: HTTP 503 server error",
        }
    ]
    assert "Failed summaries: H2S-001" in capsys.readouterr().err


def test_successful_export_writes_no_failures_file(
    tmp_path: Path,
    monkeypatch,
) -> None:
    ids = ["H2S-001", "H2S-002"]
    monkeypatch.setattr(submit, "load_summary_ids", lambda split: ids)
    monkeypatch.setattr(submit, "create_model_client", lambda: SimpleNamespace())
    monkeypatch.setattr(
        submit,
        "_build_prediction",
        lambda summary_id, client: submit._minimal_prediction(summary_id),
    )
    destination = tmp_path / "predictions.jsonl"

    assert submit.export_submission("dev", destination) == 0

    assert [json.loads(line)["summary_id"] for line in destination.read_text().splitlines()] == ids
    assert not submit._failures_path(destination).exists()


def test_resume_preserves_existing_lines_and_obeys_limit_and_sleep(
    tmp_path: Path,
    monkeypatch,
    capsys,
) -> None:
    ids = ["H2S-001", "H2S-002", "H2S-003"]
    monkeypatch.setattr(submit, "load_summary_ids", lambda split: ids)
    monkeypatch.setattr(submit, "create_model_client", lambda: SimpleNamespace())
    processed: list[str] = []
    delays: list[float] = []

    def build(summary_id: str, client: object) -> dict:
        processed.append(summary_id)
        return submit._minimal_prediction(summary_id)

    monkeypatch.setattr(submit, "_build_prediction", build)
    monkeypatch.setattr(submit.time, "sleep", delays.append)
    destination = tmp_path / "predictions.jsonl"
    first_line = json.dumps(
        submit._minimal_prediction("H2S-001"),
        ensure_ascii=False,
        separators=(",", ":"),
    )
    destination.write_text(first_line + "\n", encoding="utf-8")

    assert (
        submit.export_submission(
            "dev",
            destination,
            resume=True,
            limit=1,
            sleep_seconds=0.25,
        )
        == 0
    )

    lines = destination.read_text(encoding="utf-8").splitlines()
    assert lines[0] == first_line
    assert [json.loads(line)["summary_id"] for line in lines] == [
        "H2S-001",
        "H2S-002",
    ]
    assert processed == ["H2S-002"]
    assert delays == []

    assert (
        submit.export_submission(
            "dev",
            destination,
            resume=True,
        )
        == 0
    )

    lines = destination.read_text(encoding="utf-8").splitlines()
    written_ids = [json.loads(line)["summary_id"] for line in lines]
    assert lines[0] == first_line
    assert written_ids == ids
    assert len(written_ids) == len(set(written_ids))
    assert processed == ["H2S-002", "H2S-003"]
    output = capsys.readouterr().out
    assert "processed=1 failed=0 resumed=1" in output
    assert "processed=1 failed=0 resumed=2" in output


def test_resume_sleeps_between_processed_summaries(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(submit, "load_summary_ids", lambda split: ["H2S-001", "H2S-002"])
    monkeypatch.setattr(submit, "create_model_client", lambda: SimpleNamespace())
    monkeypatch.setattr(
        submit,
        "_build_prediction",
        lambda summary_id, client: submit._minimal_prediction(summary_id),
    )
    delays: list[float] = []
    monkeypatch.setattr(submit.time, "sleep", delays.append)

    assert (
        submit.export_submission(
            "dev",
            tmp_path / "predictions.jsonl",
            limit=2,
            sleep_seconds=0.5,
        )
        == 0
    )

    assert delays == [0.5]


def test_rate_limit_exhaustion_skips_output_row_and_returns_failure(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(submit, "load_summary_ids", lambda split: ["H2S-001"])
    monkeypatch.setattr(model.time, "sleep", lambda _seconds: None)
    provider = model.Provider(
        "gemini",
        ("key",),
        "https://generativelanguage.googleapis.com/v1beta/openai/",
        "gemini-test",
        "gemini-translate",
    )
    router = model.CompletionRouter((provider,))
    status_request = httpx.Request("POST", "https://provider.test/v1/chat/completions")
    rate_limit = APIStatusError(
        "rate limited",
        response=httpx.Response(429, request=status_request, headers={"Retry-After": "0"}),
        body=None,
    )
    mocked_client = MagicMock()
    mocked_client.chat.completions.create.side_effect = rate_limit
    monkeypatch.setattr(model, "OpenAI", lambda **kwargs: mocked_client)
    monkeypatch.setattr(submit, "create_model_client", lambda: router)

    def build(summary_id: str, client: object) -> dict:
        client.chat.completions.create(messages=[])
        raise AssertionError("exhausted rate limits should not return")

    monkeypatch.setattr(submit, "_build_prediction", build)
    destination = tmp_path / "predictions.jsonl"

    assert submit.export_submission("dev", destination) == 1

    assert destination.read_text(encoding="utf-8") == ""
    failure = json.loads(submit._failures_path(destination).read_text(encoding="utf-8"))
    assert failure["summary_id"] == "H2S-001"
    assert "429 rate limited" in failure["reason"]
    assert mocked_client.chat.completions.create.call_count == 3
    assert router.key_states[("gemini", 1)].dropped


def test_resume_retries_only_ids_absent_from_main_output(
    tmp_path: Path,
    monkeypatch,
) -> None:
    ids = ["H2S-001", "H2S-002", "H2S-003"]
    monkeypatch.setattr(submit, "load_summary_ids", lambda split: ids)
    monkeypatch.setattr(submit, "create_model_client", lambda: SimpleNamespace())
    retried: list[str] = []
    monkeypatch.setattr(
        submit,
        "_build_prediction",
        lambda summary_id, client: (
            retried.append(summary_id) or submit._minimal_prediction(summary_id)
        ),
    )
    destination = tmp_path / "predictions.jsonl"
    destination.write_text(
        "\n".join(
            json.dumps(submit._minimal_prediction(summary_id), separators=(",", ":"))
            for summary_id in ids[:2]
        )
        + "\n",
        encoding="utf-8",
    )

    assert submit.export_submission("dev", destination, resume=True) == 0

    assert retried == ["H2S-003"]
    assert [json.loads(line)["summary_id"] for line in destination.read_text().splitlines()] == ids


def test_strict_export_runs_full_checker_and_returns_nonzero_on_failure(
    tmp_path: Path,
    monkeypatch,
    capsys,
) -> None:
    monkeypatch.setattr(submit, "load_summary_ids", lambda split: ["H2S-001"])
    monkeypatch.setattr(submit, "create_model_client", lambda: SimpleNamespace())
    monkeypatch.setattr(
        submit,
        "_build_prediction",
        lambda summary_id, client: submit._minimal_prediction(summary_id),
    )
    checked: list[tuple[Path, str]] = []

    def reject_output(path: Path, split: str) -> list[str]:
        checked.append((path, split))
        return ["invalid follow-up date"]

    monkeypatch.setattr(submit, "check_submission_file", reject_output)
    destination = tmp_path / "predictions.jsonl"

    result = submit.export_submission("dev", destination, strict=True)

    assert result == 1
    assert checked == [(destination, "dev")]
    assert "Strict submission check failed: invalid follow-up date" in capsys.readouterr().err


def test_dose_review_does_not_attach_activity_limit_to_previous_medicine() -> None:
    plan = plan_for(mapping_summary())
    drug = plan.medications[0].model_copy(update={"name": "Lactulose", "dose": "15 ml"})
    plan = plan.model_copy(update={"medications": [drug]})
    assert submit._medicine_dose_conflicts(
        plan, "Lactulose: Take 15 ml until review.\nAvoid lifting more than 5 kg."
    ) == []


def test_dose_review_distinguishes_inhaler_strength_and_administered_amount() -> None:
    plan = plan_for(mapping_summary())
    drug = plan.medications[0].model_copy(update={"name": "Salbutamol", "dose": "2 puffs"})
    plan = plan.model_copy(update={"medications": [drug]})
    assert submit._medicine_dose_conflicts(
        plan, "Salbutamol (100 mcg): Inhale 2 puffs, not more than 8 puffs per day."
    ) == []
    assert submit._medicine_dose_conflicts(plan, "Salbutamol: Inhale 4 puffs.")


def test_dose_review_flags_second_amount_after_self_correction() -> None:
    plan = plan_for(mapping_summary())
    drug = plan.medications[0].model_copy(update={"name": "Spironolactone", "dose": "25 mg"})
    plan = plan.model_copy(update={"medications": [drug]})
    assert submit._medicine_dose_conflicts(
        plan, "Spironolactone: Take one 2.5 mg pill, wait, one 25 mg tablet."
    ) == ["Spironolactone: unexpected dose(s) 2.5 mg"]


def test_prediction_classifies_activity_across_advice_sources_without_dropping() -> None:
    summary = (
        "Type 2 diabetes.\n"
        "DISCHARGE ADVICE:\n"
        "Strict non-weight bearing on operated leg; use walker or crutches.\n"
        "NWB operated limb (walker / crutches).\n"
        "Avoid lifting weights over 5 kg.\n"
        "Bed rest for 2 days.\n"
        "Daily morning weight.\n"
        "Check weight every morning.\n"
        "Do prescribed physiotherapy exercises twice daily.\n"
        "Avoid squatting or prolonged sitting.\n"
        "Avoid climbing stairs for 2 weeks.\n"
        "Walk daily for 15 minutes.\n"
        "Keep surgical site clean and dry.\n"
        "CONDITION ON DISCHARGE:\n"
        "Afebrile and walking with support at discharge.\n"
    )
    plan = CarePlan.model_validate(
        {
            "diagnosis_summary": {"text": "Type 2 diabetes.", "source_quote": "Type 2 diabetes."},
            "medications": [],
            "warnings": [],
            "follow_ups": [],
            "instructions": [
                {
                    "text": "Avoid climbing stairs for 2 weeks.",
                    "source_quote": "Avoid climbing stairs for 2 weeks.",
                },
                {
                    "text": "Walk daily for 15 minutes.",
                    "source_quote": "Walk daily for 15 minutes.",
                },
                {
                    "text": "Keep surgical site clean and dry.",
                    "source_quote": "Keep surgical site clean and dry.",
                },
            ],
            "lifestyle_advice": [
                {
                    "text": "Do prescribed physiotherapy exercises twice daily.",
                    "source_quote": "Do prescribed physiotherapy exercises twice daily.",
                },
                {
                    "text": "Avoid squatting or prolonged sitting.",
                    "source_quote": "Avoid squatting or prolonged sitting.",
                },
                {
                    "text": "Walk daily for 15 minutes.",
                    "source_quote": "Walk daily for 15 minutes.",
                },
            ],
            "other_advice": [
                {
                    "text": "Strict non-weight bearing on operated leg; use walker or crutches.",
                    "source_quote": (
                        "Strict non-weight bearing on operated leg; use walker or crutches."
                    ),
                },
                {
                    "text": "NWB operated limb (walker / crutches).",
                    "source_quote": "NWB operated limb (walker / crutches).",
                },
                {
                    "text": "Avoid lifting weights over 5 kg.",
                    "source_quote": "Avoid lifting weights over 5 kg.",
                },
                {
                    "text": "Bed rest for 2 days.",
                    "source_quote": "Bed rest for 2 days.",
                },
                {
                    "text": "Daily morning weight.",
                    "source_quote": "Daily morning weight.",
                },
                {
                    "text": "Check weight every morning.",
                    "source_quote": "Check weight every morning.",
                },
            ],
            "condition_on_discharge": [
                {
                    "text": "Afebrile and walking with support at discharge.",
                    "source_quote": "Afebrile and walking with support at discharge.",
                }
            ],
        },
        context={"source_text": summary},
    )

    prediction = submit._prediction_object("H2S-ACT-1", summary, plan, "Plain EN", "Telugu")
    activity = prediction["care_plan"]["activity"]
    other_advice = prediction["care_plan"]["other_advice"]

    assert activity == [
        "Strict non-weight bearing on operated leg; use walker or crutches.",
        "NWB operated limb (walker / crutches).",
        "Avoid lifting weights over 5 kg.",
        "Bed rest for 2 days.",
        "Do prescribed physiotherapy exercises twice daily.",
        "Avoid squatting or prolonged sitting.",
        "Walk daily for 15 minutes.",
        "Avoid climbing stairs for 2 weeks.",
    ]
    assert other_advice == [
        "Daily morning weight.",
        "Check weight every morning.",
        "Keep surgical site clean and dry.",
        "Afebrile and walking with support at discharge.",
    ]


def test_prediction_medication_timing_preserves_explicit_source_times_only() -> None:
    summary = (
        "Hypertension.\n"
        "Tab Amlodipine 5 mg once daily at 08:00 for 30 days.\n"
        "Tab Metformin 500 mg at 08:00 and 20:00 with food for 14 days.\n"
        "Tab Pantoprazole 40 mg OD empty stomach for 7 days.\n"
        "Tab Atorvastatin 10 mg BD for 30 days.\n"
        "Tab Paracetamol 500 mg SOS for fever with food.\n"
    )
    plan = CarePlan.model_validate(
        {
            "diagnosis_summary": {"text": "Hypertension.", "source_quote": "Hypertension."},
            "medications": [
                {
                    "name": "Amlodipine",
                    "dose": "5 mg",
                    "frequency": "once daily",
                    "explicit_times": ["08:00"],
                    "with_food": None,
                    "duration_days": 30,
                    "duration_text": "30 days",
                    "source_quote": "Tab Amlodipine 5 mg once daily at 08:00 for 30 days.",
                },
                {
                    "name": "Metformin",
                    "dose": "500 mg",
                    "frequency": "twice daily",
                    "explicit_times": ["08:00", "20:00"],
                    "with_food": True,
                    "duration_days": 14,
                    "duration_text": "14 days",
                    "source_quote": (
                        "Tab Metformin 500 mg at 08:00 and 20:00 with food for 14 days."
                    ),
                },
                {
                    "name": "Pantoprazole",
                    "dose": "40 mg",
                    "frequency": "OD",
                    "explicit_times": [],
                    "confirmed_times": ["07:00"],
                    "with_food": False,
                    "duration_days": 7,
                    "duration_text": "7 days",
                    "source_quote": "Tab Pantoprazole 40 mg OD empty stomach for 7 days.",
                },
                {
                    "name": "Atorvastatin",
                    "dose": "10 mg",
                    "frequency": "BD",
                    "explicit_times": [],
                    "with_food": None,
                    "duration_days": 30,
                    "duration_text": "30 days",
                    "source_quote": "Tab Atorvastatin 10 mg BD for 30 days.",
                },
                {
                    "name": "Paracetamol",
                    "dose": "500 mg",
                    "frequency": "SOS",
                    "explicit_times": ["08:00"],
                    "with_food": True,
                    "source_quote": "Tab Paracetamol 500 mg SOS for fever with food.",
                },
            ],
            "warnings": [],
            "follow_ups": [],
            "lifestyle_advice": [],
        },
        context={"source_text": summary},
    )

    prediction = submit._prediction_object("H2S-TIME-1", summary, plan, "Plain EN", "Telugu")
    meds = prediction["care_plan"]["medicines"]

    assert meds[0]["timing"] == "08:00"
    assert meds[0]["how_to_take_plain"] == "Take 5 mg once daily at 08:00 for 30 days."
    assert meds[1]["timing"] == "08:00, 20:00; with food"
    assert (
        meds[1]["how_to_take_plain"]
        == "Take 500 mg twice daily at 08:00, 20:00 with food for 14 days."
    )
    assert meds[2]["frequency"] == "OD"
    assert meds[2]["timing"] == "without food"
    assert "07:00" not in meds[2]["how_to_take_plain"]
    assert meds[3]["frequency"] == "BD"
    assert meds[3]["timing"] == ""
    assert meds[4]["frequency"] == "SOS"
    assert meds[4]["timing"] == "with food"
    assert "08:00" not in meds[4]["how_to_take_plain"]


def test_plain_text_missing_items_recognizes_date_whitespace_and_punctuation_only() -> None:
    summary = (
        "Type 2 diabetes.\n"
        "Tab Metformin 500 mg twice daily for 7 days.\n"
        "Tab Pan 40 mg once daily for 14 days.\n"
        "Review in OPD on 18.05.2026 and 31-Jul-26.\n"
        "Tab Pan 5 mg twice a day till review.\n"
    )
    plan = CarePlan.model_validate(
        {
            "diagnosis_summary": {"text": "Type 2 diabetes.", "source_quote": "Type 2 diabetes."},
            "medications": [
                {
                    "name": "Metformin",
                    "dose": "500  mg",
                    "frequency": "twice daily.",
                    "duration_days": 7,
                    "duration_text": "7 days",
                    "source_quote": "Tab Metformin 500 mg twice daily for 7 days.",
                },
                {
                    "name": "Pan",
                    "dose": "40 mg",
                    "frequency": "once daily",
                    "duration_days": 14,
                    "duration_text": "14 days",
                    "source_quote": "Tab Pan 40 mg once daily for 14 days.",
                },
            ],
            "warnings": [],
            "follow_ups": [
                {
                    "when": "2026-05-18",
                    "instruction": "Review in OPD on 18.05.2026 and 31-Jul-26.",
                    "source_quote": "Review in OPD on 18.05.2026 and 31-Jul-26.",
                }
            ],
            "lifestyle_advice": [],
        },
        context={"source_text": summary},
    )

    faithful_text = (
        "Take Metformin 500 mg\ntwice daily, for 7 days.\n"
        "Take Pan 40 mg once daily for 14 days.\n"
        "Visit clinic on 2026-05-18 and 2026-07-31."
    )
    assert submit._plain_text_missing_items(plan, faithful_text) == []

    wrong_date_text = (
        "Take Metformin 500 mg twice daily for 7 days.\n"
        "Take Pan 40 mg once daily for 14 days.\n"
        "Visit clinic on 2026-05-19 and 2026-07-31."
    )
    assert "18.05.2026" in submit._plain_text_missing_items(plan, wrong_date_text)

    drifted_plan = CarePlan.model_validate(
        {
            "diagnosis_summary": {"text": "Type 2 diabetes.", "source_quote": "Type 2 diabetes."},
            "medications": [
                {
                    "name": "Pan",
                    "dose": "5 mg",
                    "frequency": "twice a day",
                    "duration_text": "till review",
                    "source_quote": "Tab Pan 5 mg twice a day till review.",
                }
            ],
            "warnings": [],
            "follow_ups": [],
            "lifestyle_advice": [],
        },
        context={"source_text": summary},
    )
    drifted_text = "Take Pantoprazole 25 mg twice daily until your next check."
    assert submit._plain_text_missing_items(drifted_plan, drifted_text) == [
        "Pan",
        "5 mg",
        "twice a day",
        "till review",
    ]
