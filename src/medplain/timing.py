"""Deterministic explicit medication timing, date-window, and patient-plan serialization."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta
from typing import Any, Literal

from medplain.schema import CarePlan, Medication

TimingSource = Literal[
    "explicit_clock",
    "clinician_confirmed",
    "explicit_period",
    "inferred",
    "as_needed",
    "unmapped",
]

_DATE_TEXT_PATTERN = (
    r"(?:\d{4}-\d{1,2}-\d{1,2}|"
    r"\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|"
    r"\d{1,2}-[A-Za-z]{3}-\d{2,4}|"
    r"\d{1,2}(?:st|nd|rd|th)?[\s-]+[A-Za-z]{3,9}[\s-]+\d{2,4})"
)
_DATE_CANDIDATE = re.compile(
    rf"\b{_DATE_TEXT_PATTERN}\b",
    re.IGNORECASE,
)
_DATE_FORMATS = (
    "%Y-%m-%d",
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%d.%m.%Y",
    "%d-%b-%y",
    "%d-%b-%Y",
    "%d %b %Y",
    "%d %B %Y",
    "%d-%b-%Y",
    "%d-%B-%Y",
    "%d %b %y",
    "%d %B %y",
    "%d-%B-%y",
)
_ORDINAL_SUFFIX = re.compile(r"(?<=\d)(?:st|nd|rd|th)\b", re.IGNORECASE)
_DISCHARGE_DATE_CONTEXT = re.compile(
    r"\b(?:DOD|DATE\s+OF\s+DISCHARGE|DISCHARGE\s+DATE|DISCHARGED\s+ON|DISCHARGE)"
    rf"(?:\s*[:\-]\s*|\s+)(?P<date>{_DATE_TEXT_PATTERN})",
    re.IGNORECASE,
)
_ACTIVITY_OR_INSTRUCTIONS = re.compile(
    r"^\s*(?P<label>"
    r"(?i:ACTIVITY(?:\s+(?:AND\s+LIMITATIONS|ADVICE|RESTRICTIONS))?|"
    r"DISCHARGE\s+(?:INSTRUCTIONS|MEDICATIONS|ADVICE)|"
    r"DIET|FOLLOW[\s-]?UPS?|WOUND\s+CARE|WARNING\s+SIGNS|RED\s+FLAGS|"
    r"STOP\s+MEDIC(?:ATIONS|INES)|MEDICATIONS|CONDITION\s+ON\s+DISCHARGE|"
    r"OTHER\s+ADVICE|LIFESTYLE\s+ADVICE|GENERAL\s+INSTRUCTIONS)"
    r"\s*[:,-]|"
    r"[A-Z][A-Z0-9\s/&()-]{2,}\s*:[ \t]*$)",
    re.MULTILINE,
)
_ACTIVITY_KEYWORD = re.compile(
    r"\b(?:walk(?:s|ed|ing)?|ambulation|mobilis(?:e|ed|ing|ation)|"
    r"mobiliz(?:e|ed|ing|ation)|exercise(?:s|d|ing)?|physiotherapy|physio|"
    r"stairs|lift(?:ing)?|squat(?:s|ting)?|stand(?:s|ing)?|sit(?:s|ting)?|"
    r"weight[\s-]*bearing|nwb|bed\s+rest|"
    r"(?:strenuous|heavy|vigorous)\s+(?:activity|activities|exertion|work)|"
    r"(?:complete|adequate|strict)\s+rest|"
    r"take\s+(?:(?:a|some)\s+)?rest|rest\s+as\s+needed|"
    r"rest\s+(?:at\s+home|for\s+\d+|when\s+tired|"
    r"the\s+(?:limb|leg|arm|joint|knee|ankle|foot|back))|"
    r"sleep\s+position)\b",
    re.IGNORECASE,
)

_AS_NEEDED_RE = re.compile(r"\b(?:p\.?\s*r\.?\s*n\.?|sos|as\s+needed)\b", re.IGNORECASE)
_EXPLICIT_PERIOD_RE = re.compile(
    r"\b(?:morning|afternoon|evening|night|bedtime|hs|every\s+morning|"
    r"every\s+night|every\s+evening|every\s+afternoon)\b|(?<!\d)\d+-\d+-\d+(?:-\d+)?(?!\d)",
    re.IGNORECASE,
)
_CLOCK_12H_RE = re.compile(
    r"(?<![\w./-])(?P<hour>1[0-2]|0?[1-9])(?::(?P<minute>[0-5]\d))?\s*"
    r"(?P<meridiem>a\.?\s*m\.?|p\.?\s*m\.?)\b",
    re.IGNORECASE,
)
_CLOCK_24H_RE = re.compile(
    r"(?<![\d./:-])(?P<hour>(?:2[0-3]|[01]\d)):(?P<minute>[0-5]\d)"
    r"(?![\d./:-])(?:\s*(?:hrs?|hours?)\b)?",
    re.IGNORECASE,
)
_EXPLICIT_24H_PREFIX = re.compile(
    r"(?:\bat\b|@|\bby\b|\bbefore\b|\bafter\b|\band\b|,)\s*$",
    re.IGNORECASE,
)
_EXPLICIT_24H_UNIT_FOLLOW = re.compile(r"^\s*(?:hrs?|hours?)\b", re.IGNORECASE)
_START_DATE_CLAUSE = re.compile(
    rf"\b(?:start(?:ing)?(?:\s+on)?|from)\s+(?P<date>{_DATE_TEXT_PATTERN})\b",
    re.IGNORECASE,
)
_END_DATE_CLAUSE = re.compile(
    rf"\b(?:until|till|through|to|ending(?:\s+on)?|stop\s+on)\s+(?P<date>{_DATE_TEXT_PATTERN})\b",
    re.IGNORECASE,
)


def _date_as_iso(value: str) -> str | None:
    for candidate in _DATE_CANDIDATE.findall(value):
        cleaned = _ORDINAL_SUFFIX.sub("", candidate)
        for date_format in _DATE_FORMATS:
            try:
                return datetime.strptime(cleaned, date_format).date().isoformat()
            except ValueError:
                continue
    return None


def _discharge_date_as_iso(source_text: str) -> str | None:
    for match in _DISCHARGE_DATE_CONTEXT.finditer(source_text):
        parsed = _date_as_iso(match.group("date"))
        if parsed is not None:
            return parsed
    return None


def _instruction_category(source_text: str, quote: str) -> str:
    if not quote:
        return "other_advice"
    quote_start = source_text.find(quote) if source_text else -1
    last_label = None
    if quote_start >= 0:
        for match in _ACTIVITY_OR_INSTRUCTIONS.finditer(source_text, 0, quote_start):
            last_label = match.group("label").casefold()
    if (last_label and last_label.startswith("activity")) or _ACTIVITY_KEYWORD.search(quote):
        return "activity"
    return "other_advice"


def is_as_needed_frequency(frequency: str | None) -> bool:
    """Return True when the instruction indicates PRN / SOS / as-needed dosing."""
    return bool(frequency and _AS_NEEDED_RE.search(frequency))


def is_explicit_period_frequency(frequency: str | None) -> bool:
    """Return True when a non-PRN frequency names a part of day or slot pattern."""
    return bool(
        frequency
        and not is_as_needed_frequency(frequency)
        and _EXPLICIT_PERIOD_RE.search(frequency)
    )


def extract_explicit_clock_times(text: str | None) -> tuple[str, ...]:
    """Extract unambiguous clock times (HH:MM 24h) from source text.

    Never derives clock times from OD, BD, TDS, HS, meal words, or periods alone.
    """
    if not text:
        return ()

    found: list[tuple[int, str]] = []
    seen: set[str] = set()

    def add_time(position: int, hour: int, minute: int) -> None:
        formatted = f"{hour:02d}:{minute:02d}"
        if formatted not in seen:
            seen.add(formatted)
            found.append((position, formatted))

    occupied_spans: list[tuple[int, int]] = []
    for match in _CLOCK_12H_RE.finditer(text):
        hour = int(match.group("hour"))
        minute = int(match.group("minute") or "0")
        meridiem = match.group("meridiem").replace(".", "").replace(" ", "").casefold()
        if meridiem == "am":
            hour_24 = 0 if hour == 12 else hour
        else:
            hour_24 = 12 if hour == 12 else hour + 12
        add_time(match.start(), hour_24, minute)
        occupied_spans.append(match.span())

    for match in _CLOCK_24H_RE.finditer(text):
        span = match.span()
        if any(span[0] >= start and span[1] <= end for start, end in occupied_spans):
            continue
        hour = int(match.group("hour"))
        minute = int(match.group("minute"))
        has_context = bool(_EXPLICIT_24H_PREFIX.search(text[: span[0]])) or bool(
            _EXPLICIT_24H_UNIT_FOLLOW.match(text[span[1] :])
        )
        if hour >= 13 or hour == 0 or (match.group("hour").startswith("0") and has_context):
            add_time(span[0], hour, minute)

    found.sort(key=lambda item: (item[0], item[1]))
    return tuple(value for _, value in found)


def extract_clock_schedule_phrase(text: str | None) -> str | None:
    """Return the verbatim clock-time instruction phrase when a medication lacks OD/BD/TDS."""
    if not text:
        return None
    if not extract_explicit_clock_times(text):
        return None
    matches: list[re.Match[str]] = list(_CLOCK_12H_RE.finditer(text))
    for match in _CLOCK_24H_RE.finditer(text):
        if any(match.start() >= m.start() and match.end() <= m.end() for m in matches):
            continue
        hour = int(match.group("hour"))
        has_context = bool(_EXPLICIT_24H_PREFIX.search(text[: match.start()])) or bool(
            _EXPLICIT_24H_UNIT_FOLLOW.match(text[match.end() :])
        )
        if hour >= 13 or hour == 0 or (match.group("hour").startswith("0") and has_context):
            matches.append(match)
    if not matches:
        return None
    matches.sort(key=lambda m: m.start())
    start = matches[0].start()
    end = matches[-1].end()
    prefix = re.search(r"\b(?:at|by|around)\s+$", text[:start], re.IGNORECASE)
    if prefix:
        start = prefix.start()
    phrase = " ".join(text[start:end].split())
    return phrase if phrase else None


def classify_timing_provenance(
    frequency: str | None,
    explicit_times: Sequence[str],
    slots: Mapping[str, str] | None,
    *,
    confirmed_times: Sequence[str] = (),
) -> TimingSource:
    """Return conservative provenance describing how timetable and reminder times were set."""
    if is_as_needed_frequency(frequency):
        return "as_needed"
    if confirmed_times:
        return "clinician_confirmed"
    if explicit_times:
        return "explicit_clock"
    has_fixed_slot = bool(
        slots
        and any(
            isinstance(slots.get(key), str) and slots[key].strip()
            for key in ("morning", "afternoon", "night")
        )
    )
    if is_explicit_period_frequency(frequency) and has_fixed_slot:
        return "explicit_period"
    if has_fixed_slot:
        return "inferred"
    return "unmapped"


_CONFIRMED_TOKEN_SPLIT = re.compile(r"\s*(?:,|;|\band\b)\s*", re.IGNORECASE)
_STRICT_CONFIRMED_24H = re.compile(r"^(?P<hour>(?:[01]\d|2[0-3])):(?P<minute>[0-5]\d)$")
_STRICT_CONFIRMED_12H = re.compile(
    r"^(?P<hour>1[0-2]|0?[1-9])(?::(?P<minute>[0-5]\d))?\s*"
    r"(?P<meridiem>a\.?\s*m\.?|p\.?\s*m\.?)$",
    re.IGNORECASE,
)


def parse_confirmed_clock_times(raw_value: str | None) -> tuple[str, ...]:
    """Parse clinician-entered administration clock times into canonical 24-hour HH:MM tuples.

    Rejects ambiguous abbreviations (OD/BD/TDS), meal periods, or non-clock strings.
    """
    if raw_value is None or not raw_value.strip():
        return ()

    parts = [
        part.strip()
        for part in _CONFIRMED_TOKEN_SPLIT.split(raw_value.strip())
        if part.strip()
    ]
    if not parts:
        return ()

    parsed: list[str] = []
    seen: set[str] = set()
    for part in parts:
        match_24 = _STRICT_CONFIRMED_24H.fullmatch(part)
        if match_24:
            formatted = f"{int(match_24.group('hour')):02d}:{int(match_24.group('minute')):02d}"
        else:
            match_12 = _STRICT_CONFIRMED_12H.fullmatch(part)
            if not match_12:
                raise ValueError(
                    "Enter exact clock times in 24-hour HH:MM or 12-hour AM/PM format "
                    "(for example 08:00, 20:00 or 8:00 AM, 8:00 PM), or leave blank to clear."
                )
            hour = int(match_12.group("hour"))
            minute = int(match_12.group("minute") or "0")
            meridiem = match_12.group("meridiem").replace(".", "").replace(" ", "").casefold()
            if meridiem == "am":
                hour_24 = 0 if hour == 12 else hour
            else:
                hour_24 = 12 if hour == 12 else hour + 12
            formatted = f"{hour_24:02d}:{minute:02d}"
        if formatted not in seen:
            seen.add(formatted)
            parsed.append(formatted)
    return tuple(parsed)


def extract_medication_date_window(
    source_quote: str,
    source_text: str,
    duration_days: int | None,
    duration_text: str | None,
    *,
    fallback_start_date: str | None = None,
) -> tuple[str | None, str | None]:
    """Derive explicit start and end ISO dates when supported by clinical text and duration."""
    start_date: str | None = None
    start_match = _START_DATE_CLAUSE.search(source_quote)
    if start_match:
        start_date = _date_as_iso(start_match.group("date"))
    if start_date is None and source_text:
        start_date = _discharge_date_as_iso(source_text)
    if (
        start_date is None
        and fallback_start_date
        and duration_days is not None
        and duration_days > 0
    ):
        start_date = fallback_start_date

    end_date: str | None = None
    end_match = _END_DATE_CLAUSE.search(source_quote)
    if end_match:
        end_date = _date_as_iso(end_match.group("date"))

    is_open_ended = bool(
        duration_text
        and re.search(
            r"\b(?:life\s*long|till\s+review|until\s+review|ongoing)\b",
            duration_text,
            re.IGNORECASE,
        )
    )
    if (
        end_date is None
        and not is_open_ended
        and start_date is not None
        and duration_days is not None
        and duration_days > 0
    ):
        try:
            start_obj = date.fromisoformat(start_date)
            end_date = (start_obj + timedelta(days=duration_days - 1)).isoformat()
        except ValueError:
            end_date = None

    return start_date, end_date


def medication_explicit_times(medication: Medication) -> list[str]:
    """Return verified explicit HH:MM times for a non-PRN medication."""
    if is_as_needed_frequency(medication.frequency):
        return []
    if medication.explicit_times:
        return list(medication.explicit_times)
    if "explicit_times" in medication.model_fields_set:
        return []
    return list(extract_explicit_clock_times(medication.source_quote))


def medication_confirmed_times(medication: Medication) -> list[str]:
    """Return clinician-confirmed HH:MM times when medication is not SOS/PRN."""
    if is_as_needed_frequency(medication.frequency):
        return []
    return list(medication.confirmed_times)


def serialize_patient_care_plan(
    plan: CarePlan,
    source_text: str,
    *,
    timetable: Sequence[Mapping[str, Any]] | None = None,
    plan_issued_date: str | None = None,
) -> dict[str, Any]:
    """Build patient-safe structured carePlan JSON without raw internal document excerpts."""
    slot_lookup = {
        index: entry.get("slots")
        for index, entry in enumerate(timetable or ())
        if isinstance(entry, Mapping)
    }

    medications: list[dict[str, Any]] = []
    for index, medication in enumerate(plan.medications):
        explicit_times = medication_explicit_times(medication)
        confirmed_times = medication_confirmed_times(medication)
        slots = slot_lookup.get(index)
        timing_source = classify_timing_provenance(
            medication.frequency,
            explicit_times,
            slots,
            confirmed_times=confirmed_times,
        )
        start_date, end_date = extract_medication_date_window(
            medication.source_quote,
            source_text,
            medication.duration_days,
            medication.duration_text,
            fallback_start_date=plan_issued_date,
        )
        medications.append(
            {
                "name": medication.name,
                "dose": medication.dose,
                "route": medication.route,
                "frequency": medication.frequency,
                "explicit_times": explicit_times,
                "confirmed_times": confirmed_times,
                "confirmed_times_by": medication.confirmed_times_by if confirmed_times else None,
                "confirmed_times_at": medication.confirmed_times_at if confirmed_times else None,
                "timing_source": timing_source,
                "start_date": start_date,
                "end_date": end_date,
                "duration_days": medication.duration_days,
                "duration_text": medication.duration_text,
                "with_food": medication.with_food,
                "plain_language_purpose": medication.plain_language_purpose,
            }
        )

    activity_items: list[dict[str, str]] = []
    general_instructions: list[dict[str, str]] = []
    for item in plan.instructions:
        category = (
            _instruction_category(source_text, item.source_quote)
            if source_text
            else "other_advice"
        )
        entry = {"text": item.text}
        if category == "activity":
            activity_items.append(entry)
        else:
            general_instructions.append(entry)

    payload: dict[str, Any] = {
        "diagnosis_summary": {"text": plan.diagnosis_summary.text},
        "medications": medications,
        "warnings": [{"text": w.text} for w in plan.warnings if not w.diagnostic],
        "allergies": [{"text": a.text} for a in plan.allergies],
        "restrictions": [{"text": r.text} for r in plan.restrictions],
        "follow_ups": [
            {
                "instruction": f.instruction,
                "when": f.when,
                "bring": list(f.bring),
            }
            for f in plan.follow_ups
        ],
        "diet": [{"text": d.text} for d in plan.diet],
        "activity": activity_items,
        "lifestyle_advice": [{"text": item.text} for item in plan.lifestyle_advice],
        "instructions": general_instructions,
        "wound_care": [{"text": w.text} for w in plan.wound_care],
        "stop_medicines": [{"text": s.text} for s in plan.stop_medicines],
        "other_advice": [{"text": o.text} for o in plan.other_advice],
        "condition_on_discharge": [{"text": c.text} for c in plan.condition_on_discharge],
        "continue_previous_medications": plan.continue_previous_medications,
    }
    if plan_issued_date:
        payload["plan_issued_date"] = plan_issued_date
    return payload
