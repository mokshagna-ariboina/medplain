"""Export and validate organiser JSONL submissions."""

import json
import math
import os
import re
import sys
import time
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from medplain.model import create_model_client
from medplain.organizer_data import load_summary, load_summary_ids
from medplain.paths import repo_root
from medplain.planner import NeedsReview, extract_care_plan, normalize_medication_dose
from medplain.readability import _flesch_kincaid_grade
from medplain.render_english import render_english
from medplain.render_telugu import render_telugu
from medplain.schema import CarePlan, Medication
from medplain.timing import (
    _DATE_CANDIDATE,
    _date_as_iso,
    _discharge_date_as_iso,
    _instruction_category,
    extract_explicit_clock_times,
    medication_explicit_times,
)
from medplain.translate_te import translate_plan_items

PROJECT_ROOT = repo_root()
_RELATIVE_FOLLOW_UP = re.compile(r"\b(?:after|in)\s+(\d+)\s+(day|week)s?\b", re.IGNORECASE)
_TILL_REVIEW_DURATION = re.compile(
    r"\b(?:till|until)\s+(?:the\s+)?(?:next\s+)?(?:visit|review)\b",
    re.IGNORECASE,
)
_LIFELONG_DURATION = re.compile(r"\blife\s*long\b", re.IGNORECASE)
_DOCTOR_NAME = re.compile(r"\bDr\.?\s+[A-Z][A-Za-z'.-]*")
_COPY_WORD = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)*")
_DOSE_MENTION = re.compile(
    r"(?<![A-Za-z0-9])(?P<number>\d[\d,]*(?:\.\d+)?)\s*"
    r"(?P<unit>mcg|μg|mg|kg|g|ml|iu|units?|u|tablets?|tabs?|capsules?|caps?|puffs?|drops?)\b",
    re.IGNORECASE,
)
_COPY_STOP_WORDS = frozenset(
    """
    a about after again all also am an and any are as at be because been before being between both
    but by can could did do does doing down during each few for from further had has have having
    he her here hers him his how i if in into is it its just me more most my no nor not of off on
    once only or other our out over own same she should so some such than that the their them then
    there these they this those through to too under until up very was we were what when where
    which while who whom why will with would you your
    """.split()
)
_PLAIN_TEXT_SYSTEM_PROMPT = """Rewrite the care-plan draft as clear, plain-language English.
Advice lines must be rewritten in your own words, not reused from the discharge summary. No run
of four or more consecutive words may be copied from the source. Preserve the medical meaning
exactly: do not add, drop, or change any medical instruction or fact. Keep medication names,
strengths, frequencies, routes, dates, warning symptoms, and action thresholds accurate. Do not
name or guess the patient's previous medicines. Every medicine name, dose, frequency, duration,
and follow-up date listed in the structured details must appear exactly as written. Do not omit
any medicine or date. Keep sentences short and plain, use common words, give one instruction per
sentence, avoid long clauses, and aim for a Flesch-Kincaid grade of 8 or below. Never state
more than one distinct dose for the same medicine; do not include self-corrections or alternate
doses. Return only the rewritten plan text."""
_PLAIN_TEXT_COPY_THRESHOLD = 0.30
_PLAIN_TEXT_GRADE_THRESHOLD = 9

_TOP_LEVEL_KEYS = {
    "summary_id",
    "care_plan",
    "plain_text_en",
    "translation",
    "readability",
}
_CARE_PLAN_KEYS = {
    "medicines",
    "stop_medicines",
    "warning_signs",
    "diet",
    "activity",
    "follow_ups",
}
_MEDICINE_KEYS = {
    "name",
    "dose",
    "frequency",
    "timing",
    "duration",
    "how_to_take_plain",
}
_FOLLOW_UP_KEYS = {"date", "with_whom", "purpose"}
_LARGE_STRING_LIMIT = 100_000
_DEFAULT_STRING_LIMIT = 300
_ALLOWED_LANGUAGE_CODES = frozenset(
    {"hi", "mr", "ne", "kok", "bn", "as", "pa", "gu", "or", "ta", "te", "kn", "ml", "ur"}
)


def _follow_up_date_as_iso(value: str, discharge_date: str | None) -> str | None:
    absolute_date = _date_as_iso(value)
    if absolute_date is not None:
        return absolute_date
    relative = _RELATIVE_FOLLOW_UP.search(value)
    if relative is None or discharge_date is None:
        return None
    amount = int(relative.group(1))
    days = amount * (7 if relative.group(2).casefold() == "week" else 1)
    return (date.fromisoformat(discharge_date) + timedelta(days=days)).isoformat()


def _medication_how_to_take(medication: Medication) -> str:
    parts = ["Take"]
    if medication.dose:
        parts.append(medication.dose)
    route = (medication.route or "").casefold()
    route_text = {
        "po": "by mouth",
        "oral": "by mouth",
        "iv": "into a vein",
        "intravenously": "into a vein",
        "im": "into a muscle",
        "intramuscularly": "into a muscle",
        "subcu": "under the skin",
        "subcutaneously": "under the skin",
    }.get(route, medication.route)
    if route_text:
        parts.append(route_text)
    if medication.frequency:
        parts.append(medication.frequency)
    explicit_times = medication_explicit_times(medication)
    frequency_times = set(extract_explicit_clock_times(medication.frequency or ""))
    if explicit_times and not set(explicit_times).issubset(frequency_times):
        parts.append(f"at {', '.join(explicit_times)}")
    if medication.with_food is True:
        parts.append("with food")
    elif medication.with_food is False:
        parts.append("without food")
    duration = medication.duration_text
    if not duration and medication.duration_days is not None:
        duration = f"{medication.duration_days} days"
    if duration:
        duration = duration.strip()
        if duration.casefold().startswith("x "):
            duration = duration[2:].strip()
        if not duration.casefold().startswith("for "):
            duration = f"for {duration}"
        parts.append(duration)
    if len(parts) == 1:
        return medication.name
    return " ".join(parts).rstrip(".") + "."


def _submission_duration(medication: Medication) -> str:
    """Map parsed durations to the organiser's day or categorical duration forms."""
    duration_text = medication.duration_text
    if duration_text:
        if _TILL_REVIEW_DURATION.search(duration_text):
            return "till review"
        if _LIFELONG_DURATION.search(duration_text):
            return "lifelong"
        return duration_text
    if medication.duration_days is not None:
        return f"{medication.duration_days} days"
    return ""


def _submission_medication_timing(medication: Medication) -> str:
    """Build care_plan.medicines[].timing from source-explicit clock times and food cues."""
    parts: list[str] = []
    explicit_times = medication_explicit_times(medication)
    if explicit_times:
        parts.append(", ".join(explicit_times))
    if medication.with_food is True:
        parts.append("with food")
    elif medication.with_food is False:
        parts.append("without food")
    return "; ".join(parts)


def _prediction_object(
    summary_id: str,
    source_text: str,
    plan: CarePlan,
    plain_text_en: str,
    translation_text: str,
    plain_text_copy_share: float | None = None,
    plain_text_en_grade: float | None = None,
    plain_text_en_missing_items: int | None = None,
) -> dict[str, Any]:
    medicines = []
    for medication in plan.medications:
        duration = _submission_duration(medication)
        medicines.append(
            {
                "name": medication.name,
                "dose": normalize_medication_dose(medication.dose) or "",
                "frequency": medication.frequency or "",
                "timing": _submission_medication_timing(medication),
                "duration": duration,
                "how_to_take_plain": _medication_how_to_take(medication),
            }
        )

    activity: list[str] = []
    other_advice: list[str] = []
    for item in [*plan.other_advice, *plan.lifestyle_advice, *plan.instructions]:
        destination = _instruction_category(source_text, item.source_quote or item.text)
        if destination == "activity":
            if item.text not in activity and item.text not in other_advice:
                activity.append(item.text)
        elif item.text not in other_advice and item.text not in activity:
            other_advice.append(item.text)
    for item in plan.condition_on_discharge:
        if item.text not in other_advice and item.text not in activity:
            other_advice.append(item.text)

    follow_ups = []
    discharge_date = _discharge_date_as_iso(source_text)
    for item in plan.follow_ups:
        date_source = " ".join(part for part in (item.when or "", item.instruction) if part)
        follow_up_date = _follow_up_date_as_iso(date_source, discharge_date)
        if follow_up_date is None:
            continue
        follow_ups.append(
            {
                "date": follow_up_date,
                "with_whom": (
                    _DOCTOR_NAME.search(item.instruction).group(0)
                    if _DOCTOR_NAME.search(item.instruction)
                    else ""
                ),
                "purpose": item.instruction,
                "bring": item.bring,
            }
        )

    prediction = {
        "summary_id": summary_id,
        "care_plan": {
            "medicines": medicines,
            "stop_medicines": [item.text for item in plan.stop_medicines],
            "warning_signs": [warning.text for warning in plan.warnings if not warning.diagnostic],
            "diet": [item.text for item in plan.diet],
            "activity": activity,
            "follow_ups": follow_ups,
            "wound_care": [item.text for item in plan.wound_care],
            "other_advice": other_advice,
            "continue_previous_medications": plan.continue_previous_medications,
        },
        "plain_text_en": plain_text_en,
        "translation": {"language_code": "te", "text": translation_text},
        "readability": {
            "metric": "flesch_kincaid_grade",
            "score": _flesch_kincaid_grade(plain_text_en),
        },
    }
    if plain_text_copy_share is not None:
        prediction["plain_text_en_copy_share"] = plain_text_copy_share
    if plain_text_en_grade is not None and plain_text_en_missing_items is not None:
        if (
            plain_text_copy_share is not None
            or plain_text_en_grade > _PLAIN_TEXT_GRADE_THRESHOLD
            or plain_text_en_missing_items
        ):
            prediction["plain_text_en_grade"] = plain_text_en_grade
            prediction["plain_text_en_missing_items"] = plain_text_en_missing_items
    return prediction


def _content_words(text: str) -> list[str]:
    return [
        word.casefold()
        for word in _COPY_WORD.findall(text)
        if word.casefold() not in _COPY_STOP_WORDS
    ]


def _plain_text_copy_share(source_text: str, plain_text_en: str) -> float:
    """Return the share of content words in four-word copied runs."""
    source_words = _content_words(source_text)
    text_words = _content_words(plain_text_en)
    if not text_words:
        return 0.0
    source_runs = {tuple(source_words[index : index + 4]) for index in range(len(source_words) - 3)}
    copied_indexes: set[int] = set()
    for index in range(len(text_words) - 3):
        if tuple(text_words[index : index + 4]) in source_runs:
            copied_indexes.update(range(index, index + 4))
    return len(copied_indexes) / len(text_words)


def _dose_signature(match: re.Match[str]) -> tuple[str, str]:
    number = match.group("number").replace(",", "").casefold()
    unit = match.group("unit").casefold()
    if unit in {"u", "unit"}:
        unit = "units"
    elif unit in {"tab", "tablet"}:
        unit = "tablets"
    elif unit in {"cap", "capsule"}:
        unit = "capsules"
    elif unit == "puff":
        unit = "puffs"
    elif unit == "drop":
        unit = "drops"
    elif unit == "iu":
        unit = "units"
    elif unit == "μg":
        unit = "mcg"
    return number, unit


def _medicine_dose_conflicts(plan: CarePlan, text: str) -> list[str]:
    """Find doses near a medicine name that differ from its structured dose."""
    medicines = [(medication.name, medication.dose or "") for medication in plan.medications]
    for stopped in plan.stop_medicines:
        dose = _DOSE_MENTION.search(stopped.text)
        name = stopped.text[: dose.start()].strip() if dose else stopped.text.strip()
        if name:
            medicines.append((name, dose.group(0) if dose else ""))

    mentions: list[tuple[int, int, str]] = []
    for name, _ in medicines:
        for match in re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.IGNORECASE):
            mentions.append((match.start(), match.end(), name))
    mentions.sort()

    conflicts: list[str] = []
    for start, end, name in mentions:
        # Keep attribution within the medicine's line and first instruction sentence.
        # Do not treat the next section as part of the last medicine's regimen.
        next_name = next((x for x, _, _ in mentions if x >= end), len(text))
        excerpt = text[end:min(next_name, end + 240)]
        excerpt = re.split(
            r"[\n!?]|(?<!\d)\.(?=\s|$)|\.(?=\s+[A-Z])",
            excerpt,
            maxsplit=1,
        )[0]
        excerpt = re.split(
            r"\b(?:do not exceed|not more than|maximum|max|up to|no more than|limit|"
            r"avoid lifting|lifting|weight limit|report|seek help|watch for|"
            r"blood (?:sugar|glucose))\b",
            excerpt,
            maxsplit=1,
            flags=re.IGNORECASE,
        )[0]
        expected_doses = {
            _dose_signature(match)
            for medicine_name, dose in medicines
            if medicine_name.casefold() == name.casefold()
            for match in _DOSE_MENTION.finditer(dose)
        }
        expected_units = {unit for _, unit in expected_doses}
        observed = set()
        for value in _DOSE_MENTION.finditer(excerpt):
            number, unit = _dose_signature(value)
            prefix = excerpt[:value.start()]
            # Only inspect doses in the medicine header or in a dosing clause.
            # Quantities in product-strength parentheses or food/activity advice are not doses.
            if prefix.rfind("(") > prefix.rfind(")"):
                continue
            adjacent = not prefix.strip(" :–-—,\t*")
            admin = re.search(
                r"\b(?:take|give|inject|inhale|swallow|instill|apply|use|then|wait)\b"
                r"(?:[\s,–—-]+[A-Za-z]+){0,3}[\s,–—:-]*$", prefix, re.IGNORECASE,
            ) is not None
            if not (adjacent or admin):
                continue
            if unit == "kg" and unit not in expected_units:
                continue
            if unit not in expected_units and not admin:
                continue  # a bare product strength beside an inhaler name
            if number == "1" and unit in {"tablets", "capsules"} and unit not in expected_units:
                continue
            observed.add((number, unit))
        unexpected = observed - expected_doses
        if unexpected:
            details = ", ".join(f"{number} {unit}" for number, unit in sorted(unexpected))
            conflict = f"{name}: unexpected dose(s) {details}"
            if conflict not in conflicts:
                conflicts.append(conflict)
    return conflicts


def _ensure_previous_medicines_sentence(text: str, plan: CarePlan) -> str:
    if not plan.continue_previous_medications:
        return text
    required_sentence = "Continue the medicines you were already taking as before."
    normalized_text = " ".join(text.casefold().split())
    normalized_sentence = " ".join(required_sentence.casefold().split())
    if normalized_sentence in normalized_text:
        return text
    return f"{text.rstrip()}\n{required_sentence}" if text.strip() else required_sentence


def _plain_text_required_items(plan: CarePlan) -> list[str]:
    required: list[str] = []
    for medication in plan.medications:
        required.extend(
            value
            for value in (
                medication.name,
                medication.dose,
                medication.frequency,
                medication.duration_text
                or (
                    f"{medication.duration_days} days"
                    if medication.duration_days is not None
                    else None
                ),
            )
            if value
        )
    for follow_up in plan.follow_ups:
        if follow_up.when:
            required.append(follow_up.when)
        required.extend(_DATE_CANDIDATE.findall(follow_up.instruction))
    return list(dict.fromkeys(required))


def _normalize_comparison_text(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def _canonicalize_comparison_dates(value: str) -> str:
    def _replace(match: re.Match[str]) -> str:
        return _date_as_iso(match.group(0)) or match.group(0)

    return _DATE_CANDIDATE.sub(_replace, value)


def _plain_text_item_present(
    item: str,
    canonical_text: str,
) -> bool:
    candidate = _canonicalize_comparison_dates(
        _normalize_comparison_text(item)
    ).strip(".,;: ")
    if not candidate:
        return True
    prefix = r"(?<![A-Za-z0-9])" if candidate[0].isalnum() else ""
    suffix = r"(?![A-Za-z0-9])" if candidate[-1].isalnum() else ""
    return re.search(f"{prefix}{re.escape(candidate)}{suffix}", canonical_text) is not None


def _plain_text_missing_items(plan: CarePlan, text: str) -> list[str]:
    canonical_text = _canonicalize_comparison_dates(_normalize_comparison_text(text))
    return [
        item
        for item in _plain_text_required_items(plan)
        if not _plain_text_item_present(item, canonical_text)
    ]


def _plain_text_prompt(
    source_text: str,
    draft: str,
    plan: CarePlan,
    *,
    stricter: bool,
) -> str:
    required_items = _plain_text_required_items(plan)
    stricter_instruction = (
        "\nYour previous draft failed one or more checks. Rewrite it again. Include every item "
        "below exactly as written, especially all medicine names, doses, frequencies, durations, "
        "and follow-up dates. Use short, plain sentences, one instruction per sentence, and aim "
        "for a grade of 8 or below. Do not drop, add, or alter any medical meaning. No four "
        "consecutive words may be copied from the source. Never state a second or alternate "
        "dose for a medicine; use only the dose listed for that medicine below."
        if stricter
        else ""
    )
    return (
        "Rewrite the draft based on the source summary. Preserve all facts and instructions "
        "without adding or omitting anything. Keep every structured medicine detail and "
        "follow-up date exactly as written in the required list below."
        f"{stricter_instruction}\n\nRequired structured details:\n"
        f"{chr(10).join(f'- {item}' for item in required_items)}\n\n"
        f"Source summary:\n{source_text}\n\n"
        f"Care-plan draft:\n{draft}"
    )


def _generate_plain_text_en(
    source_text: str,
    plan: CarePlan,
    client: Any,
    *,
    conflict_check: bool = True,
) -> tuple[str, float, float, int]:
    """Generate plain English and measure copying, detail coverage, and readability."""
    draft = render_english(plan)
    model = os.getenv("LLM_MODEL", "llama3.1:8b")
    plain_text = ""
    copy_share = 0.0
    grade = 0.0
    missing_items: list[str] = []
    dose_conflicts: list[str] = []
    for attempt in range(2):
        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": _PLAIN_TEXT_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": _plain_text_prompt(
                        source_text,
                        draft,
                        plan,
                        stricter=attempt == 1,
                    ),
                },
            ],
            temperature=0,
        )
        content = response.choices[0].message.content
        plain_text = content.strip() if isinstance(content, str) else ""
        if not plain_text:
            raise ValueError("plain-language generation returned empty text")
        plain_text = _ensure_previous_medicines_sentence(plain_text, plan)
        copy_share = _plain_text_copy_share(source_text, plain_text)
        grade = _flesch_kincaid_grade(plain_text)
        missing_items = _plain_text_missing_items(plan, plain_text)
        dose_conflicts = _medicine_dose_conflicts(plan, plain_text) if conflict_check else []
        if (
            copy_share <= _PLAIN_TEXT_COPY_THRESHOLD
            and grade <= _PLAIN_TEXT_GRADE_THRESHOLD
            and not missing_items
            and not dose_conflicts
        ):
            break
    return plain_text, copy_share, grade, len(missing_items)


def _minimal_prediction(summary_id: str) -> dict[str, Any]:
    return {
        "summary_id": summary_id,
        "care_plan": {
            "medicines": [],
            "stop_medicines": [],
            "warning_signs": [],
            "diet": [],
            "activity": [],
            "follow_ups": [],
            "wound_care": [],
            "other_advice": [],
            "continue_previous_medications": False,
        },
        "plain_text_en": "",
        "translation": {"language_code": "te", "text": ""},
        "readability": {"metric": "flesch_kincaid_grade", "score": 0.0},
    }


def _required_key_errors(value: Any, required: set[str], path: str) -> list[str]:
    if not isinstance(value, dict):
        return [f"{path} must be an object"]
    missing = sorted(required.difference(value))
    return [f"{path} is missing required key {key!r}" for key in missing]


def _string_limit(path: tuple[str, ...]) -> int:
    if path in {("plain_text_en",), ("translation", "text")}:
        return _LARGE_STRING_LIMIT
    if len(path) == 4 and path[:2] == ("care_plan", "medicines"):
        return _LARGE_STRING_LIMIT if path[-1] == "how_to_take_plain" else _DEFAULT_STRING_LIMIT
    if (
        len(path) == 3
        and path[0] == "care_plan"
        and path[1] in {"warning_signs", "diet", "activity"}
    ):
        return _LARGE_STRING_LIMIT
    if len(path) == 4 and path[:2] == ("care_plan", "follow_ups"):
        if path[-1] == "purpose":
            return _LARGE_STRING_LIMIT
        if path[-1] in {"date", "with_whom"}:
            return _DEFAULT_STRING_LIMIT
    if len(path) == 3 and path[:2] == ("care_plan", "stop_medicines"):
        return _DEFAULT_STRING_LIMIT
    if path in {
        ("summary_id",),
        ("translation", "language_code"),
        ("readability", "metric"),
    }:
        return _DEFAULT_STRING_LIMIT
    return -1


def _string_length_errors(value: Any, path: tuple[str, ...] = ()) -> list[str]:
    errors: list[str] = []
    if isinstance(value, dict):
        for key, child in value.items():
            errors.extend(_string_length_errors(child, (*path, str(key))))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            errors.extend(_string_length_errors(child, (*path, str(index))))
    elif isinstance(value, str):
        limit = _string_limit(path)
        if limit >= 0 and len(value) > limit:
            errors.append(f"{'.'.join(path)} exceeds {limit} characters")
    return errors


def _prediction_errors(prediction: Any, expected_id: str | None = None) -> list[str]:
    errors = _required_key_errors(prediction, _TOP_LEVEL_KEYS, "prediction")
    if not isinstance(prediction, dict):
        return errors
    try:
        json.dumps(prediction, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError:
        errors.append("prediction contains a character that is not valid UTF-8")
    except (TypeError, ValueError):
        errors.append("prediction is not JSON serializable")
    if not isinstance(prediction.get("summary_id"), str) or not prediction["summary_id"]:
        errors.append("summary_id must be a non-empty string")
    if expected_id is not None and prediction.get("summary_id") != expected_id:
        errors.append(f"summary_id does not match expected id {expected_id!r}")
    if not isinstance(prediction.get("plain_text_en"), str):
        errors.append("plain_text_en must be a string")
    copy_share = prediction.get("plain_text_en_copy_share")
    if copy_share is not None:
        if isinstance(copy_share, bool) or not isinstance(copy_share, (int, float)):
            errors.append("plain_text_en_copy_share must be a finite number between 0 and 1")
        elif not math.isfinite(float(copy_share)) or not 0 <= copy_share <= 1:
            errors.append("plain_text_en_copy_share must be a finite number between 0 and 1")
    plain_text_grade = prediction.get("plain_text_en_grade")
    if plain_text_grade is not None:
        if isinstance(plain_text_grade, bool) or not isinstance(plain_text_grade, (int, float)):
            errors.append("plain_text_en_grade must be a finite number")
        else:
            try:
                if not math.isfinite(float(plain_text_grade)):
                    errors.append("plain_text_en_grade must be a finite number")
            except OverflowError:
                errors.append("plain_text_en_grade must be a finite number")
    missing_items = prediction.get("plain_text_en_missing_items")
    if missing_items is not None and (
        isinstance(missing_items, bool) or not isinstance(missing_items, int) or missing_items < 0
    ):
        errors.append("plain_text_en_missing_items must be a non-negative integer")

    care_plan = prediction.get("care_plan")
    errors.extend(_required_key_errors(care_plan, _CARE_PLAN_KEYS, "care_plan"))
    if isinstance(care_plan, dict):
        for field in _CARE_PLAN_KEYS:
            if field in care_plan and not isinstance(care_plan[field], list):
                errors.append(f"care_plan.{field} must be an array")
        for field in ("stop_medicines", "warning_signs", "diet", "activity"):
            values = care_plan.get(field)
            if isinstance(values, list):
                for index, value in enumerate(values):
                    if not isinstance(value, str):
                        errors.append(f"care_plan.{field}[{index}] must be a string")
        medicines = care_plan.get("medicines")
        if isinstance(medicines, list):
            for index, medicine in enumerate(medicines):
                errors.extend(
                    _required_key_errors(medicine, _MEDICINE_KEYS, f"care_plan.medicines[{index}]")
                )
                if isinstance(medicine, dict):
                    for key in _MEDICINE_KEYS:
                        value = medicine.get(key)
                        if key in medicine and value is not None and not isinstance(value, str):
                            errors.append(
                                f"care_plan.medicines[{index}].{key} must be a string or null"
                            )
        follow_ups = care_plan.get("follow_ups")
        if isinstance(follow_ups, list):
            for index, item in enumerate(follow_ups):
                errors.extend(
                    _required_key_errors(
                        item,
                        _FOLLOW_UP_KEYS,
                        f"care_plan.follow_ups[{index}]",
                    )
                )
                if isinstance(item, dict):
                    for key in _FOLLOW_UP_KEYS:
                        if key not in item:
                            continue
                        value = item[key]
                        allow_none = key != "date"
                        if value is None and allow_none:
                            continue
                        if not isinstance(value, str):
                            errors.append(f"care_plan.follow_ups[{index}].{key} must be a string")
                    date_value = item.get("date")
                    if isinstance(date_value, str):
                        try:
                            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_value) is None:
                                raise ValueError
                            date.fromisoformat(date_value)
                        except ValueError:
                            errors.append(
                                f"care_plan.follow_ups[{index}].date must be a real date "
                                f"in YYYY-MM-DD format, got {date_value!r}"
                            )
                elif item is not None:
                    errors.append(f"care_plan.follow_ups[{index}] must be an object")

    translation = prediction.get("translation")
    errors.extend(
        _required_key_errors(
            translation,
            {"language_code", "text"},
            "translation",
        )
    )
    if isinstance(translation, dict):
        language_code = translation.get("language_code")
        if isinstance(language_code, str):
            normalized_language = language_code.strip().lower()
            translation["language_code"] = normalized_language
            if normalized_language not in _ALLOWED_LANGUAGE_CODES:
                errors.append(f"translation.language_code {normalized_language!r} is not allowed")
        for key in ("language_code", "text"):
            if key in translation and not isinstance(translation[key], str):
                errors.append(f"translation.{key} must be a string")
    readability = prediction.get("readability")
    errors.extend(
        _required_key_errors(
            readability,
            {"metric", "score"},
            "readability",
        )
    )
    if isinstance(readability, dict):
        metric = readability.get("metric")
        if "metric" in readability and not isinstance(metric, str):
            errors.append("readability.metric must be a string")
        score = readability.get("score")
        if score is not None:
            if isinstance(score, bool) or not isinstance(score, (int, float)):
                errors.append("readability.score must be a finite number or null")
            else:
                try:
                    if not math.isfinite(float(score)):
                        errors.append("readability.score must be a finite number or null")
                except OverflowError:
                    errors.append("readability.score must be a finite number or null")
    errors.extend(_string_length_errors(prediction))
    return errors


def check_submission_file(path: Path, split: str = "test") -> list[str]:
    """Validate JSONL syntax, schema keys, string limits, and expected IDs."""
    expected_ids = load_summary_ids(split)
    expected_counts = Counter(expected_ids)
    errors: list[str] = []
    if any(count != 1 for count in expected_counts.values()):
        errors.append(f"{split} ID file contains duplicate IDs")

    seen: Counter[str] = Counter()
    try:
        with path.open(encoding="utf-8-sig") as stream:
            for line_number, line in enumerate(stream, start=1):
                if not line.strip():
                    continue
                try:
                    prediction = json.loads(line)
                except json.JSONDecodeError as error:
                    errors.append(f"line {line_number} is malformed JSON: {error.msg}")
                    continue
                if not isinstance(prediction, dict):
                    errors.append(f"line {line_number} must contain a JSON object")
                    continue
                try:
                    json.dumps(prediction, ensure_ascii=False).encode("utf-8")
                except UnicodeEncodeError:
                    errors.append(
                        f"line {line_number} contains a character that is not valid UTF-8"
                    )
                    continue
                summary_id = prediction.get("summary_id")
                if isinstance(summary_id, str) and summary_id:
                    seen[summary_id] += 1
                    if summary_id not in expected_counts:
                        errors.append(
                            f"line {line_number} has unexpected summary_id {summary_id!r}"
                        )
                errors.extend(
                    f"line {line_number}: {message}" for message in _prediction_errors(prediction)
                )
    except UnicodeDecodeError:
        return [f"{path} is not valid UTF-8 text"]
    except OSError as error:
        return [f"cannot read {path}: {error}"]

    for summary_id, count in seen.items():
        if count > 1:
            errors.append(f"summary_id {summary_id!r} appears {count} times")
    for summary_id in expected_ids:
        if seen[summary_id] == 0:
            errors.append(f"missing summary_id {summary_id!r}")
    return errors


def _build_prediction(
    summary_id: str,
    client: Any,
    *,
    conflict_check: bool = True,
    dose_review_flags: list[str] | None = None,
) -> dict[str, Any]:
    source_text = load_summary(summary_id)
    result = extract_care_plan(source_text, client=client)
    if isinstance(result, NeedsReview):
        raise ValueError(f"planner needs review: {result.reason or 'no validated care plan'}")
    translations = translate_plan_items(result, client=client)
    english, copy_share, grade, missing_items = _generate_plain_text_en(
        source_text,
        result,
        client,
        conflict_check=conflict_check,
    )
    telugu = render_telugu(result, translations)
    if conflict_check:
        flags = [
            f"{language}: {flag}"
            for language, text in (("English", english), ("Telugu", telugu))
            for flag in _medicine_dose_conflicts(result, text)
        ]
        if dose_review_flags is not None:
            dose_review_flags.extend(flags)
        elif flags:
            print(f"{summary_id}: dose review required: {'; '.join(flags)}", file=sys.stderr)
    prediction = _prediction_object(
        summary_id,
        source_text,
        result,
        english,
        telugu,
        plain_text_copy_share=(copy_share if copy_share > _PLAIN_TEXT_COPY_THRESHOLD else None),
        plain_text_en_grade=grade,
        plain_text_en_missing_items=missing_items,
    )
    errors = _prediction_errors(prediction, summary_id)
    if errors:
        raise ValueError("; ".join(errors))
    return prediction


def _print_gemini_cache_stats(client: Any | None) -> None:
    hits = getattr(client, "gemini_cache_hits", 0)
    misses = getattr(client, "gemini_cache_misses", 0)
    print(f"Gemini generation cache: {hits} hits; {misses} misses")


def _failures_path(output_path: Path) -> Path:
    return output_path.with_name(f"{output_path.stem}.failures{output_path.suffix}")


def _read_existing_predictions(
    path: Path,
    expected_ids: set[str],
) -> tuple[set[str], bool]:
    """Validate existing JSONL records and return their IDs and final-newline state."""
    if not path.exists():
        return set(), True

    existing_ids: set[str] = set()
    previous_line_ended = True
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for line_number, line in enumerate(stream, start=1):
            previous_line_ended = line.endswith(("\n", "\r"))
            if not line.strip():
                continue
            try:
                prediction = json.loads(line)
            except json.JSONDecodeError as error:
                raise ValueError(
                    f"cannot resume {path}: line {line_number} is malformed JSON"
                ) from error
            if not isinstance(prediction, dict):
                raise ValueError(f"cannot resume {path}: line {line_number} must be a JSON object")
            summary_id = prediction.get("summary_id")
            if not isinstance(summary_id, str) or not summary_id:
                raise ValueError(f"cannot resume {path}: line {line_number} has no summary_id")
            if summary_id not in expected_ids:
                raise ValueError(f"cannot resume {path}: unexpected summary_id {summary_id!r}")
            if summary_id in existing_ids:
                raise ValueError(f"cannot resume {path}: duplicate summary_id {summary_id!r}")
            errors = _prediction_errors(prediction, summary_id)
            if errors:
                raise ValueError(
                    f"cannot resume {path}: line {line_number} is invalid: " + "; ".join(errors)
                )
            existing_ids.add(summary_id)
    return existing_ids, previous_line_ended


def export_submission(
    split: str,
    output_path: Path,
    *,
    resume: bool = False,
    limit: int | None = None,
    sleep_seconds: float = 0.0,
    strict: bool = False,
) -> int:
    """Write valid organiser records, preserving completed records when resuming."""
    if limit is not None and limit <= 0:
        raise ValueError("--limit must be greater than zero")
    if sleep_seconds < 0:
        raise ValueError("--sleep must not be negative")

    summary_ids = load_summary_ids(split)
    duplicates = [summary_id for summary_id, count in Counter(summary_ids).items() if count > 1]
    if duplicates:
        raise ValueError(f"{split} ID file contains duplicate IDs")

    output_path = output_path if output_path.is_absolute() else PROJECT_ROOT / output_path
    output_path.parent.mkdir(parents=True, exist_ok=True)
    failures_path = _failures_path(output_path)
    expected_ids = set(summary_ids)
    existing_ids: set[str] = set()
    previous_line_ended = True
    if resume:
        try:
            existing_ids, previous_line_ended = _read_existing_predictions(
                output_path,
                expected_ids,
            )
        except (OSError, ValueError) as error:
            print(str(error), file=sys.stderr)
            return 1
    else:
        output_path.write_text("", encoding="utf-8")
        failures_path.unlink(missing_ok=True)

    pending_ids = [summary_id for summary_id in summary_ids if summary_id not in existing_ids]
    if limit is not None:
        pending_ids = pending_ids[:limit]
    resumed = len(existing_ids)
    failed = 0
    processed = 0
    failed_ids: list[str] = []
    client: Any | None = None

    if pending_ids:
        try:
            client = create_model_client()
            client_error: Exception | None = None
        except Exception as error:
            client = None
            client_error = error

        for index, summary_id in enumerate(pending_ids, start=1):
            try:
                if client_error is not None:
                    raise RuntimeError(f"model client unavailable: {client_error}")
                if client is None:
                    raise RuntimeError("model client unavailable")
                prediction = _build_prediction(summary_id, client)
            except Exception as error:
                failed += 1
                failed_ids.append(summary_id)
                detail = " ".join(str(error).split())
                print(
                    f"{summary_id}: processing failed; skipping output row ({detail})",
                    file=sys.stderr,
                )
                with failures_path.open("a", encoding="utf-8", newline="\n") as stream:
                    stream.write(
                        json.dumps(
                            {"summary_id": summary_id, "reason": detail},
                            ensure_ascii=False,
                            separators=(",", ":"),
                        )
                        + "\n"
                    )
                    stream.flush()
            else:
                if resume and processed == 0 and not previous_line_ended:
                    with output_path.open("a", encoding="utf-8", newline="\n") as stream:
                        stream.write("\n")
                with output_path.open("a", encoding="utf-8", newline="\n") as stream:
                    stream.write(
                        json.dumps(prediction, ensure_ascii=False, separators=(",", ":")) + "\n"
                    )
                    stream.flush()
                processed += 1
            if index % 25 == 0:
                print(
                    f"Processed {index}/{len(pending_ids)} summaries",
                    file=sys.stderr,
                )
            if sleep_seconds and index < len(pending_ids):
                time.sleep(sleep_seconds)

    complete = len(existing_ids) + processed == len(summary_ids)
    if strict or complete:
        validation_errors = check_submission_file(output_path, split)
        if validation_errors:
            for error in validation_errors:
                print(f"Strict submission check failed: {error}", file=sys.stderr)
            print(f"processed={processed} failed={failed} resumed={resumed}")
            _print_gemini_cache_stats(client)
            if failed_ids:
                print(f"Failed summaries: {', '.join(failed_ids)}", file=sys.stderr)
            return 1
        if strict:
            print(f"Strict submission check passed: {output_path}")

    print(f"processed={processed} failed={failed} resumed={resumed}")
    _print_gemini_cache_stats(client)
    if failed_ids:
        print(f"Failed summaries: {', '.join(failed_ids)}", file=sys.stderr)
    return 1 if failed else 0


def default_output_path(split: str) -> Path:
    """Return the default submission destination for a split."""
    if split == "test":
        return Path("submission") / "H2_predictions.jsonl"
    return Path("submission") / "H2_dev_predictions.jsonl"
