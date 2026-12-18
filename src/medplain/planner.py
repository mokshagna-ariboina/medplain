"""LLM-backed extraction of care plans from discharge summaries."""

import logging
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Any, Callable

from openai import OpenAI
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)

from medplain.organizer_data import DrugReferenceEntry, load_drug_reference
from medplain.safety import SAFETY_CUE
from medplain.schema import CarePlan
from medplain.timing import (
    extract_clock_schedule_phrase,
    extract_explicit_clock_times,
    is_as_needed_frequency,
)

logger = logging.getLogger(__name__)

DIAGNOSIS_SYSTEM_PROMPT = """You summarize diagnoses from hospital discharge summaries.
Use only facts explicitly stated in the numbered source segments. Write the diagnosis summary as
plain prose in two to three sentences. Add the supporting segment ID in square brackets inline for
each sentence, like [S1]. Do not return JSON, headings, or any text outside the summary."""

_SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?])\s+")
_MEDICATION_FORM_ABBREVIATION = re.compile(
    r"\b(?:t|tab|cap|c|inj|syp|susp|oint|mdi)\.$",
    re.IGNORECASE,
)
_TABLE_BORDER = re.compile(r"^\s*\+(?:[-=+]+\+)+\s*$")
_LIST_ITEM = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")
_INLINE_LABEL = re.compile(r"^\s*[^:]{1,40}:\s+\S")
_FOOD_MENTION = re.compile(r"\b(?:food|meals?|empty stomach)\b", re.IGNORECASE)
_FOLLOW_UP_WHEN = re.compile(
    r"\b(in\s+\d+(?:\s+to\s+\d+)?\s+(?:weeks?|days?)|next week|tomorrow)\b",
    re.IGNORECASE,
)
_FOLLOW_UP_DATE = re.compile(
    r"(?<!\d)(?P<day>\d{1,2})(?:st|nd|rd|th)?"
    r"(?:[./-](?P<month>\d{1,2})[./-]|[\s-]+(?P<month_name>[A-Za-z]{3,9})[\s-]+)"
    r"(?P<year>\d{2,4})(?!\d)"
)
_DOCTOR_SIGNATURE = re.compile(
    r"^\s*(?:Dr\.?(?:\s|$)|Doctor\b|Consultant\b|Signature\b)",
    re.IGNORECASE,
)
_DASH_HEADING = re.compile(r"^\s*[A-Za-z][A-Za-z0-9 &/()'-]{1,60}\s*[-–—]\s*$")


@dataclass(frozen=True)
class Segment:
    """A numbered sentence or list-line excerpt with its original text offsets."""

    id: str
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class LabelledSectionBody:
    """Source segments belonging to one labelled section instance."""

    category: str
    label: str
    segments: tuple[Segment, ...]


class NeedsReview(BaseModel):
    """Result returned when model output cannot be validated after one retry."""

    needs_review: bool
    raw_model_output: str
    reason: str | None = None
    backfilled_plan: CarePlan | None = None


class _SegmentedItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_ids: list[str] = Field(min_length=1)
    quote_override: str | None = None

    @field_validator("source_ids")
    @classmethod
    def ids_must_exist(cls, source_ids: list[str], info: ValidationInfo) -> list[str]:
        segments = (info.context or {}).get("segments", {})
        unknown = [segment_id for segment_id in source_ids if segment_id not in segments]
        if unknown:
            raise ValueError(f"unknown segment ID(s): {', '.join(unknown)}")
        return source_ids


class _QuotedTextExtraction(_SegmentedItem):
    text: str | None = None


class _MedicationExtraction(_SegmentedItem):
    name: str | None = None
    dose: str | None = None
    frequency: str | None = None
    duration_days: int | None = None
    duration_text: str | None = None
    route: str | None = None
    with_food: bool | None = None
    plain_language_purpose: str | None = None
    explicit_times: list[str] = Field(default_factory=list)

    @field_validator("source_ids")
    @classmethod
    def medication_uses_one_segment(cls, source_ids: list[str]) -> list[str]:
        if len(source_ids) != 1:
            raise ValueError("each medication must use exactly one source segment")
        return source_ids

    @model_validator(mode="after")
    def medication_must_be_grounded(self, info: ValidationInfo) -> "_MedicationExtraction":
        context = info.context or {}
        segments: dict[str, Segment] = context.get("segments", {})
        medication_ids = context.get("medication_ids")
        if medication_ids is not None and self.source_ids[0] not in medication_ids:
            return self
        quote = segments[self.source_ids[0]].text
        normalized_quote = _normalize_whitespace(quote).casefold()
        drug_reference = context.get("drug_reference", {})

        provided_name = _missing_text(self.name)
        provided_dose = _missing_text(self.dose)
        if provided_name and not _medication_name_is_grounded(provided_name, quote):
            raise ValueError(
                f"field 'name': resolved quote does not contain medication name {provided_name!r}"
            )
        source_name = provided_name or _parse_medication_name(quote)
        if provided_dose and not _dose_is_grounded(
            provided_dose,
            quote,
            source_name,
            drug_reference,
        ):
            raise ValueError(
                f"field 'dose': resolved quote does not contain dose {provided_dose!r}"
            )

        self.name = _missing_text(self.name) or _parse_medication_name(quote)
        self.dose = _missing_text(self.dose) or _parse_medication_dose(
            quote,
            medication_name=source_name,
            drug_reference=drug_reference,
        )
        self.frequency = _missing_text(self.frequency) or _parse_medication_frequency(quote)
        parsed_line = parse_medication_segment(
            _medication_parse_segment(segments[self.source_ids[0]]),
            drug_reference=drug_reference,
        )
        if parsed_line is not None:
            self.name = parsed_line.name or self.name
            self.dose = parsed_line.dose or self.dose
            self.frequency = parsed_line.frequency
            self.duration_days = parsed_line.duration_days
            self.duration_text = parsed_line.duration_text
            self.route = parsed_line.route
            if parsed_line.with_food is not None:
                self.with_food = parsed_line.with_food

        if self.name is None:
            raise ValueError(
                f"field 'name': could not parse medication name from segment {self.source_ids[0]}"
            )
        if not _has_balanced_brackets(self.name):
            raise ValueError(f"field 'name': medication name has unbalanced brackets {self.name!r}")
        if not _medication_name_is_grounded(self.name, quote):
            raise ValueError(
                f"field 'name': resolved quote does not contain medication name {self.name!r}"
            )
        if self.dose is not None and not _dose_is_grounded(
            self.dose,
            quote,
            self.name,
            drug_reference,
        ):
            raise ValueError(f"field 'dose': resolved quote does not contain dose {self.dose!r}")
        if self.frequency is not None and not frequency_is_grounded(self.frequency, quote):
            raise ValueError(
                f"field 'frequency': {self.frequency!r} is not stated in segment "
                f"{self.source_ids[0]}"
            )
        if self.with_food is not None and not _FOOD_MENTION.search(normalized_quote):
            raise ValueError(
                "field 'with_food': resolved quote does not mention food, meals, or empty stomach; "
                "use null"
            )
        source_times = (
            ()
            if is_as_needed_frequency(self.frequency)
            else extract_explicit_clock_times(quote)
        )
        if not self.explicit_times:
            self.explicit_times = list(source_times)
        else:
            invalid_times = [item for item in self.explicit_times if item not in source_times]
            if invalid_times:
                raise ValueError(
                    f"field 'explicit_times': {', '.join(invalid_times)} not explicitly stated in "
                    f"segment {self.source_ids[0]}"
                )
        return self


class _WarningExtraction(_SegmentedItem):
    text: str | None = None
    diagnostic: bool = False


class _FollowUpExtraction(_SegmentedItem):
    instruction: str | None = None
    when: str | None = None
    bring: list[str] = Field(default_factory=list)


class _CarePlanExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    diagnosis_summary: _QuotedTextExtraction
    medications: list[_MedicationExtraction]
    warnings: list[_WarningExtraction]
    follow_ups: list[_FollowUpExtraction]
    lifestyle_advice: list[_QuotedTextExtraction]
    instructions: list[_QuotedTextExtraction]
    condition_on_discharge: list[_QuotedTextExtraction]
    diet: list[_QuotedTextExtraction]
    stop_medicines: list[_QuotedTextExtraction]
    wound_care: list[_QuotedTextExtraction]
    other_advice: list[_QuotedTextExtraction]
    allergies: list[_QuotedTextExtraction] = Field(default_factory=list)
    restrictions: list[_QuotedTextExtraction] = Field(default_factory=list)
    continue_previous_medications: bool


def _normalize_whitespace(text: str) -> str:
    return " ".join(text.split())


def _missing_text(value: str | None) -> str | None:
    if value is None or value.strip().casefold() in {"", "null", "none", "n/a"}:
        return None
    return value


_LABELLED_SECTION_PATTERNS = {
    "discharge_instructions": re.compile(r"^\s*DISCHARGE\s+INSTRUCTIONS\s*:\s*", re.I),
    "diet": re.compile(r"^\s*DIET\s*(?::\s*|-\s*|$)", re.I),
    "activity": re.compile(
        r"^\s*ACTIVITY(?:\s+AND\s+LIMITATIONS)?\s*(?::\s*|-\s*|$)",
        re.I,
    ),
    "other_advice": re.compile(r"^\s*(?:OTHERS|OTHER\s+ADVICE)\s*(?::\s*|-\s*|$)", re.I),
    "warnings": re.compile(
        r"^\s*(?:REPORT\s+IMMEDIATELY\s+TO\s+CASUALTY(?:\s+IN\s+CASE\s+OF)?|"
        r"WARNING\s+SIGNS?)\s*(?::\s*|-\s*|$)",
        re.I,
    ),
    "follow_up": re.compile(
        r"^\s*(?:FOLLOW[\s-]*UP|REVIEW|F/U|F\.U\.|FU)\s*(?::\s*|-\s*|$)",
        re.I,
    ),
    "stop_medicines": re.compile(
        r"^\s*(?:PLEASE\s+STOP|"
        r"(?:MEDICINES?|MEDICATIONS?|DRUGS?)\s+TO\s+BE\s+STOPPED|"
        r"STOPPED\s+MEDICATIONS?)\s*(?::\s*|-\s*|$)",
        re.I,
    ),
    "medicines_to_continue": re.compile(
        r"^\s*(?:MEDICINES?|MEDICATIONS?|DRUGS?)\s+TO\s+CONTINUE\s*(?::\s*|-\s*|$)",
        re.I,
    ),
    "condition": re.compile(r"^\s*CONDITION\s+ON\s+DISCHARGE\s*:\s*", re.I),
    "wound_care": re.compile(
        r"^\s*(?:WOUND(?:\s+CARE(?:\s+INSTRUCTIONS)?)?|"
        r"DRESSING(?:\s+CARE|\s+INSTRUCTIONS)?|"
        r"SUTURE(?:\s+CARE|\s+INSTRUCTIONS)?|"
        r"STITCH(?:\s+CARE|\s+INSTRUCTIONS)?)\s*(?::\s*|-\s*|$)",
        re.I,
    ),
    "allergies": re.compile(
        r"^\s*(?:(?:DRUG|KNOWN|MEDICATION)\s+)?ALLERG(?:Y|IES)\s*(?::\s*|-\s*|$)",
        re.I,
    ),
    "restrictions": re.compile(
        r"^\s*(?:PRECAUTIONS\s+AND\s+)?RESTRICTIONS\s*(?::\s*|-\s*|$)",
        re.I,
    ),
}
_WOUND_CARE_STANDALONE = re.compile(
    r"^\s*(?:WOUND(?:\s+CARE(?:\s+INSTRUCTIONS)?)?|"
    r"DRESSING(?:\s+CARE|\s+INSTRUCTIONS)?|"
    r"SUTURE(?:\s+CARE|\s+INSTRUCTIONS)?|"
    r"STITCH(?:\s+CARE|\s+INSTRUCTIONS)?)\s*:?\s*$",
    re.I,
)
_STOP_MEDICATION_HEADING = re.compile(
    r"^\s*(?:"
    r"PLEASE\s+STOP|"
    r"(?:MEDICINES?|MEDICATIONS?|DRUGS?)\s+TO\s+BE\s+STOPPED|"
    r"STOPPED\s+MEDICATIONS?"
    r")(?=$|[\s:,-])(?P<tail>.*)$",
    re.I,
)
_STOP_MEDICATION_ACTION = re.compile(
    r"^\s*(?:do\s+not\s+take|not\s+to\s+be\s+taken|stop\s+taking|"
    r"discontinue\s+taking|stop|discontinue|withhold|cease)\b\s*",
    re.I,
)
_OTHER_ADVICE_HEADING = re.compile(
    r"\b(?:care\s+instructions?|general\s+advice|other\s+advice|"
    r"other\s+instructions?|discharge\s+instructions?|advice)\b",
    re.I,
)
_BRING_CLAUSE = re.compile(r"\bbring\s+([^.!?;\n]+)", re.I)
_RESUME_HOME_MEDICINES = re.compile(
    r"\bresume\s+(?:your\s+|the\s+)?home\s+(?:medications?|medicines?|meds?)\b",
    re.I,
)
_PAIN_ADVICE_CUE = re.compile(
    r"\b(?:pain\s+management|pain\s+control|pain\s+relief|analgesia|"
    r"analgesics?|painkillers?)\b",
    re.I,
)
_CLINICAL_HISTORY_HEADING = re.compile(
    r"\b(?:admission|diagnosis|history|hospital\s+course|operative|presenting\s+complaints?|"
    r"procedure|investigation|consultation)\b",
    re.I,
)
_CONTINUE_PREVIOUS_MEDICINES = re.compile(
    r"\bcontinue\s+(?:the\s+)?previous\s+(?:medications?|medicines?)\b",
    re.I,
)
_ANY_LABEL_PREFIX = re.compile(r"^\s*[A-Z][A-Z0-9 &/()-]{1,60}\s*:")
_DISCHARGE_MEDICATION_HEADING = re.compile(
    r"^\s*(?:"
    r"DISCHARGE\s+(?:MEDICATIONS?|MEDICINES?)|"
    r"(?:MEDICATIONS?|MEDICINES?)\s+(?:ON|AT)\s+DISCHARGE|"
    r"RX\s+(?:ON|AT)\s+DISCHARGE|"
    r"TREATMENT\s+ADVISED\s+(?:ON|AT)\s+DISCHARGE|"
    r"(?:ADV|ADVICE)\s+ON\s+DISCHARGE|"
    r"DISCHARGE\s+ADVICE\s*[-–—]\s*(?:MEDICATIONS?|MEDICINES?)|"
    r"(?:MEDICATIONS?|MEDICINES?)\s+ADVISED\s+(?:ON|AT)\s+DISCHARGE|"
    r"DRUGS?\s+(?:ON|AT)\s+DISCHARGE"
    r")(?=$|[\s:–—-])(?P<tail>.*)$",
    re.IGNORECASE,
)
_SECTION_LABEL_WORDS = (
    "admission",
    "activity",
    "advice",
    "allerg",
    "condition",
    "diagnosis",
    "diet",
    "discharge",
    "follow",
    "history",
    "hospital",
    "investigation",
    "procedure",
    "restriction",
    "review",
    "summary",
    "warning",
    "wound",
)
_SECTION_LABEL_TO_CATEGORY = {
    "discharge_instructions": "instructions",
    "activity": "instructions",
    "medicines_to_continue": "instructions",
    "diet": "diet",
    "other_advice": "other_advice",
    "warnings": "warnings",
    "follow_up": "follow_ups",
    "stop_medicines": "stop_medicines",
    "condition": "condition_on_discharge",
    "wound_care": "wound_care",
    "allergies": "allergies",
    "restrictions": "restrictions",
}
_INLINE_CARE_SECTION_HEADING = re.compile(
    r"(?:^|(?<=[-:]))\s*"
    r"(?P<label>report\s+immediately\s+to\s+casualty(?:\s+in\s+case\s+of)?|"
    r"medications?\s+to\s+be\s+stopped|medicines?\s+to\s+be\s+stopped|"
    r"drugs?\s+to\s+be\s+stopped|stopped\s+medications?|"
    r"medications?\s+to\s+continue|medicines?\s+to\s+continue|"
    r"drugs?\s+to\s+continue|other\s+advice|warning\s+signs?|"
    r"follow[\s-]*up|review|f/u|f\.u\.|fu|wound\s+care|dressing|activity|others|diet)"
    r"(?P<separator>\s*[:\-]\s*|\s*$)",
    re.IGNORECASE,
)
_ADVICE_PARENT_HEADING = re.compile(
    r"^(?:ADV(?:ICE)?\s+ON\s+DISCHARGE|ADVICE\s+AT\s+DISCHARGE)$",
    re.IGNORECASE,
)


def _split_inline_care_sections(segment: Segment) -> list[Segment]:
    matches = list(_INLINE_CARE_SECTION_HEADING.finditer(segment.text))
    if not matches:
        return [segment]

    pieces: list[Segment] = []
    prefix_end = matches[0].start("label")
    prefix = segment.text[:prefix_end].strip(" \t-:–—")
    if prefix and not _ADVICE_PARENT_HEADING.fullmatch(prefix):
        prefix_start = segment.text.index(prefix)
        pieces.append(
            Segment(
                segment.id,
                prefix,
                segment.start + prefix_start,
                segment.start + prefix_start + len(prefix),
            )
        )

    for index, match in enumerate(matches):
        label_start = match.start("label")
        heading_end = match.end("separator")
        heading_text = segment.text[label_start:heading_end].strip()
        if heading_text:
            heading_offset_end = label_start + len(heading_text)
            pieces.append(
                Segment(
                    segment.id,
                    heading_text,
                    segment.start + label_start,
                    segment.start + heading_offset_end,
                )
            )

        body_start = match.end("separator")
        body_end = (
            matches[index + 1].start("label") if index + 1 < len(matches) else len(segment.text)
        )
        while body_end > body_start and segment.text[body_end - 1] in " \t":
            body_end -= 1
        if body_end > body_start and segment.text[body_end - 1] in "-:":
            body_end -= 1
            while body_end > body_start and segment.text[body_end - 1] in " \t":
                body_end -= 1

        body_text = segment.text[body_start:body_end]
        left_trim = len(body_text) - len(body_text.lstrip(" \t"))
        body_text = body_text.strip()
        if body_text:
            body_offset_start = body_start + left_trim
            pieces.append(
                Segment(
                    segment.id,
                    body_text,
                    segment.start + body_offset_start,
                    segment.start + body_offset_start + len(body_text),
                )
            )
    return pieces


def _section_body_segment(
    segment: Segment,
    text: str,
    start: int,
) -> Segment | None:
    stripped_length = len(text) - len(text.lstrip(" \t,;:.-–—•*"))
    body = text[stripped_length:].rstrip()
    if not body:
        return None
    body_start = start + stripped_length
    return Segment(segment.id, body, body_start, body_start + len(body))


def _is_section_label(
    segment: Segment,
    drug_reference: Mapping[str, DrugReferenceEntry] | None = None,
) -> bool:
    if _STOP_MEDICATION_HEADING.match(segment.text) or any(
        pattern.match(segment.text) for pattern in _LABELLED_SECTION_PATTERNS.values()
    ):
        return True
    match = re.match(
        r"^\s*(?P<label>[A-Za-z][A-Za-z0-9 &/()'-]{1,60})\s*:\s*\S",
        segment.text,
    )
    if match is not None:
        label = match.group("label").casefold()
        if any(word in label for word in _SECTION_LABEL_WORDS):
            return True

    text = segment.text.strip()
    name = _parse_medication_name(text)
    has_medication_evidence = (
        _LIST_ITEM.match(text) is not None
        or _medication_dose_match(text) is not None
        or _has_dosage_form(text)
        or _drug_reference_match(name, drug_reference or {}) is not None
    )
    if match is not None:
        return not has_medication_evidence
    if not _is_heading(segment):
        return False
    return not has_medication_evidence


def _is_stopped_medication_line(
    segment: Segment,
    drug_reference: Mapping[str, DrugReferenceEntry] | None = None,
) -> bool:
    text = _LIST_ITEM.sub("", segment.text, count=1).lstrip()
    action = _STOP_MEDICATION_ACTION.match(text)
    if action is None:
        return False
    text = text[action.end() :]
    name = _parse_medication_name(text)
    return (
        _has_dosage_form(text)
        or _medication_dose_match(text) is not None
        or _drug_reference_match(name, drug_reference or {}) is not None
    )


def _discharge_medication_segments(
    segments: list[Segment],
    drug_reference: Mapping[str, DrugReferenceEntry] | None = None,
) -> list[Segment]:
    selected: list[Segment] = []
    in_medication_section = False

    for segment in segments:
        heading = _DISCHARGE_MEDICATION_HEADING.match(segment.text)
        if heading is not None:
            in_medication_section = True
            body = _section_body_segment(
                segment,
                heading.group("tail"),
                segment.start + heading.start("tail"),
            )
            if body is not None:
                selected.append(body)
            continue

        if in_medication_section and _is_stopped_medication_line(segment, drug_reference):
            in_medication_section = False
            continue
        if in_medication_section and _is_section_label(segment, drug_reference):
            in_medication_section = False
            continue
        if in_medication_section:
            selected.append(segment)

    return selected


def _labelled_section_bodies(
    segments: list[Segment],
) -> list[LabelledSectionBody]:
    bodies: list[LabelledSectionBody] = []
    active_section: str | None = None
    active_segments: list[Segment] = []

    def finish_section() -> None:
        nonlocal active_section, active_segments
        if active_section is not None and active_segments:
            bodies.append(
                LabelledSectionBody(
                    _SECTION_LABEL_TO_CATEGORY[active_section],
                    active_section,
                    tuple(active_segments),
                )
            )
        active_section = None
        active_segments = []

    for segment in segments:
        if _DOCTOR_SIGNATURE.match(segment.text):
            finish_section()
            continue
        if active_section == "follow_up" and SAFETY_CUE.search(segment.text):
            finish_section()
        match = next(
            (
                (label, pattern.match(segment.text))
                for label, pattern in _LABELLED_SECTION_PATTERNS.items()
                if pattern.match(segment.text)
            ),
            None,
        )
        if match is not None:
            finish_section()
            label, heading_match = match
            active_section = label
            assert heading_match is not None
            body = _section_body_segment(
                segment,
                segment.text[heading_match.end() :],
                segment.start + heading_match.end(),
            )
            if body is not None:
                active_segments.append(body)
            continue

        if _ANY_LABEL_PREFIX.match(segment.text) or _is_heading(segment):
            finish_section()
            continue
        if active_section is not None:
            body = _section_body_segment(segment, segment.text, segment.start)
            if body is not None:
                active_segments.append(body)
    finish_section()
    return bodies


def _bring_items(text: str) -> list[str]:
    match = _BRING_CLAUSE.search(text)
    if match is None:
        return []
    values = re.split(r"\s*,\s*|\s+(?:and|or)\s+", match.group(1), flags=re.I)
    items = []
    for value in values:
        item = re.sub(r"^(?:your|the|a|an)\s+", "", value.strip(), flags=re.I)
        item = item.strip(" \t,;:-.")
        if item and item.casefold() not in {existing.casefold() for existing in items}:
            items.append(item)
    return items


def _continues_previous_medicines(text: str) -> bool:
    for match in _CONTINUE_PREVIOUS_MEDICINES.finditer(text):
        prefix = text[max(0, match.start() - 12) : match.start()]
        if re.search(r"\b(?:do\s+not|don't|never|not)\s*$", prefix, re.I):
            continue
        return True
    return False


def _stopped_medicine_texts(text: str) -> list[str]:
    text = text.strip()
    list_match = _LIST_ITEM.match(text)
    if list_match is not None:
        text = text[list_match.end() :]
    action_match = _STOP_MEDICATION_ACTION.match(text)
    if action_match is not None:
        text = text[action_match.end() :]
    form_match = _MEDICATION_FORM.match(text)
    if form_match is not None:
        text = text[form_match.end() :]
    text = text.lstrip(" \t,;:-")
    if not text:
        return []

    texts = []
    for chunk in _RUN_ON_MEDICATION_DELIMITER.split(text):
        dose_match = _medication_dose_match(chunk)
        if dose_match is not None:
            medicine = chunk[: dose_match.end()].strip()
            if medicine and medicine.casefold() not in {existing.casefold() for existing in texts}:
                texts.append(medicine)
            continue
        if not texts:
            reason = re.search(
                r"\s+(?:because|due to|as instructed|stop|discontinue)\b",
                chunk,
                re.I,
            )
            name = chunk[: reason.start()] if reason else chunk
            name = name.strip(" \t,;:-")
            if name:
                texts.append(name)
    return texts


def _stopped_medicine_extractions(
    segments: list[Segment],
    segments_by_id: dict[str, Segment],
) -> list[_QuotedTextExtraction]:
    items: list[_QuotedTextExtraction] = []
    active = False

    def add_segment(segment: Segment) -> None:
        for medicine_text in _stopped_medicine_texts(segment.text):
            items.append(
                _QuotedTextExtraction.model_validate(
                    {
                        "source_ids": [segment.id],
                        "quote_override": segment.text,
                        "text": medicine_text,
                    },
                    context={"segments": segments_by_id},
                )
            )

    for segment in segments:
        heading = _STOP_MEDICATION_HEADING.match(segment.text)
        if heading is not None:
            active = True
            body = _section_body_segment(
                segment,
                heading.group("tail"),
                segment.start + heading.start("tail"),
            )
            if body is not None:
                add_segment(body)
            continue
        if active and _is_section_label(segment):
            active = False
            continue
        if active:
            add_segment(segment)
        elif _is_stopped_medication_line(segment):
            add_segment(segment)
    return items


def labelled_section_categories(segments: list[Segment]) -> dict[str, set[str]]:
    """Return present section labels grouped by their care-plan destination."""
    present: dict[str, set[str]] = {}
    for segment in segments:
        for label, pattern in _LABELLED_SECTION_PATTERNS.items():
            if pattern.match(segment.text):
                category = _SECTION_LABEL_TO_CATEGORY[label]
                present.setdefault(category, set()).add(label)
                break
    return present


def instruction_bearing_segment_ids(segments: list[Segment]) -> set[str]:
    """Identify actionable source segments, excluding diagnosis and history prose."""
    instruction_ids = {segment.id for segment in _discharge_medication_segments(segments)}
    for section in _labelled_section_bodies(segments):
        instruction_ids.update(segment.id for segment in section.segments)

    action_cue = re.compile(
        r"^\s*(?:(?:[-*•]|\d+[.)])\s*)?"
        r"(?:take|avoid|continue|resume|monitor|check|call|seek|return|follow|see|"
        r"drink|eat|choose|walk|keep|contact|report|stop|start|limit|use|bring|apply|rest)\b",
        re.I,
    )
    latest_heading = ""
    for segment in segments:
        if _is_heading(segment):
            latest_heading = segment.text.casefold()
            if _PAIN_ADVICE_CUE.search(latest_heading):
                instruction_ids.add(segment.id)
            continue
        if (
            SAFETY_CUE.search(segment.text)
            or _RESUME_HOME_MEDICINES.search(segment.text)
            or _PAIN_ADVICE_CUE.search(segment.text)
            or action_cue.search(segment.text)
            or (_OTHER_ADVICE_HEADING.search(latest_heading) and _LIST_ITEM.match(segment.text))
        ):
            instruction_ids.add(segment.id)
    return instruction_ids


_MEDICATION_NAME = re.compile(r"^\s*(?:[-*•]|\d+[.)])?\s*([A-Za-z][A-Za-z0-9-]*)")
_MEDICATION_SCHEDULE_DOSE = re.compile(
    r"(?P<schedule>\d+-\d+-\d+)\s*(?P<unit>iu|units?|(?<!\w)u)\b",
    re.IGNORECASE,
)
_MEDICATION_DOSE = re.compile(
    r"\b(?P<number>(?:\d{1,3}(?:,\d{3})+|\d+)(?:/\d+)?(?:\.\d+)?)\s*"
    r"(?P<unit>mcg|mg|ml|iu|g|units?|tablets?|tabs?|capsules?|caps?|"
    r"sachets?|puffs?|drops?|(?<!\w)u)\b",
    re.IGNORECASE,
)
_INHALER_FORM_PREFIX = re.compile(
    r"^\s*(?:[-*•]|\d+[.)])?\s*(?:mdi|inhalers?|rotacaps?|rotahalers?|dpi)\b",
    re.IGNORECASE,
)
_MEDICATION_FORM = re.compile(
    r"^\s*(?:(?:[-*•]|\d+[.)])\s*)?"
    r"(?:tablets?|tabs?|t|capsules?|caps?|c|injections?|inj|syrups?|syp|"
    r"suspensions?|susp|ointments?|oint|drops?|nebulizers?|inhalers?|"
    r"rotacaps?|rotahalers?|dpi|respules?|creams?|puffs?|sachets?|mdi|eyes?)"
    r"\.?(?:\s+|[:–—/-]\s*)",
    re.IGNORECASE,
)
_MEDICATION_DOSAGE_FORM = re.compile(
    r"\b(?:tablets?|tabs?|capsules?|caps?|syrups?|syp|injections?|inj|ointments?|oint|"
    r"drops?|nebulizers?|inhalers?|rotacaps?|rotahalers?|dpi|respules?|creams?|puffs?|"
    r"sachets?|mdi|long[- ]acting|extended[- ]release|sustained[- ]release)\b"
    r"|\b(?:t|c|cap|syp|inj|oint)\.(?=\s|$)",
    re.IGNORECASE,
)
_NON_DRUG_NAME_PATTERNS = {
    "non_drug_lab_or_vital": re.compile(
        r"\b(?:BP|Cr|Hb|FBS|PPBS|ESR|INR|TLC|DLC|urea|creatinine|sodium|potassium)\b",
        re.IGNORECASE,
    ),
    "non_drug_diet_or_activity": re.compile(
        r"\b(?:diet|salt|walk|physiotherapy|exercise|physio)\b",
        re.IGNORECASE,
    ),
    "non_drug_instruction": re.compile(
        r"\b(?:check|monitor|avoid|continue|stop|review|follow\s+up)\b",
        re.IGNORECASE,
    ),
}
_MEDICATION_PREFIX_ACTION = re.compile(
    r"^\s*(?:(?:but\s+)?(?:take|start|continue|use|increase|resume|decrease|reduce|keep))\s+",
    re.IGNORECASE,
)
_MEDICATION_ROUTE = re.compile(
    r"\b(subcu|subcutaneously|po|oral|iv|intravenously|im|intramuscularly)\b",
    re.IGNORECASE,
)
_MEDICATION_DURATION = re.compile(
    r"\bx\s*(?P<ratio_value>\d+)\s*/\s*(?P<ratio_base>\d+)\b|"
    r"\bx\s*(?P<x_value>\d+|one)\s*(?P<x_unit>weeks?|wks?|days?|months?|mos?|years?|yrs?)\b|"
    r"\bfor\s+(?P<for_value>\d+|one)\s+"
    r"(?P<for_unit>weeks?|wks?|days?|months?|mos?|years?|yrs?)\b|"
    r"\b(?P<standalone_value>\d+|one)\s+"
    r"(?P<standalone_unit>weeks?|wks?|days?|months?|mos?|years?|yrs?)\b|"
    r"\b(?:till|until)\s+(?:the\s+)?(?:next\s+)?(?:visit|review)\b|"
    r"\blife\s*long\b",
    re.IGNORECASE,
)
_RUN_ON_MEDICATION_DELIMITER = re.compile(
    r"\s*(?:,\s*(?:and\s+)?|;\s*|\band\s+)\s*",
    re.IGNORECASE,
)
_PROSE_NAME_WORDS = {
    "and",
    "at",
    "every",
    "has",
    "is",
    "patient",
    "prescribed",
    "reports",
    "started",
    "taking",
    "the",
    "once",
    "twice",
    "daily",
    "was",
    "then",
    "max",
    "keep",
}
_REFERENCE_FORM_PREFIX = re.compile(
    r"^(?:sachet|mdi|eye|tablets?|tabs?|injections?|inj|capsules?|caps?|"
    r"syrups?|syp|inhalers?|rotacaps?)\b[\s.:/-]*",
    re.IGNORECASE,
)
_REFERENCE_RELEASE_SUFFIX = re.compile(r"\b(?:ER|SR|XR|XL)\b", re.IGNORECASE)
_MEDICATION_FREQUENCY_PATTERNS = (
    (re.compile(r"\b(?:QID|four times daily)\b", re.IGNORECASE), "four times daily"),
    (re.compile(r"\b(?:TDS|TID|three times daily)\b", re.IGNORECASE), "three times daily"),
    (re.compile(r"\b(?:BD|BID|twice daily|twice a day)\b", re.IGNORECASE), "twice a day"),
    (re.compile(r"\b(?:OD|daily|once daily|once a day)\b", re.IGNORECASE), "once daily"),
    (re.compile(r"\bHS\b|\b(?:at night|every night)\b", re.IGNORECASE), "at night"),
    (re.compile(r"\bQ6H\b|\bevery 6 hours\b", re.IGNORECASE), "every 6 hours"),
    (re.compile(r"\bQ8H\b|\bevery 8 hours\b", re.IGNORECASE), "every 8 hours"),
    (re.compile(r"\bevery four hours\b", re.IGNORECASE), "every 4 hours"),
    (re.compile(r"\bevery 4 hours\b", re.IGNORECASE), "every 4 hours"),
    (re.compile(r"\bevery 12 hours\b", re.IGNORECASE), "every 12 hours"),
)
_DOSE_SCHEDULES = {
    "1-0-1": "twice a day",
    "1-0-0": "once daily",
    "0-1-0": "once daily",
    "0-0-1": "at night",
    "1-1-0": "twice a day",
    "0-1-1": "twice a day",
    "1-1-1": "three times daily",
    "1-1-1-1": "four times daily",
}


def _parse_medication_name(segment_text: str) -> str | None:
    text = segment_text.strip().strip("|").strip()
    form_match = _MEDICATION_FORM.match(text)
    if form_match:
        text = text[form_match.end() :]
    else:
        text = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", text)
        text = _MEDICATION_PREFIX_ACTION.sub("", text)

    dose_match = _medication_dose_match(text)
    if dose_match:
        name = text[: dose_match.start()].strip(" \t:,-(|")
        name = re.sub(r"\s+(?:to|then)$", "", name, flags=re.IGNORECASE)
        name = re.sub(
            r"\s+(?:for\s+)?(?:one|two|a)\s+(?:weeks?|days?)$",
            "",
            name,
            flags=re.IGNORECASE,
        )
        return _complete_insulin_name(name, text) if name and _has_balanced_brackets(name) else None

    if _MEDICATION_DOSE.search(text) is not None:
        return None

    match = _MEDICATION_NAME.match(text)
    return _complete_insulin_name(match.group(1), text) if match else None


def _table_cells(segment: Segment) -> list[str] | None:
    if "|" not in segment.text:
        return None
    cells = [cell.strip() for cell in segment.text.strip().strip("|").split("|")]
    if cells and re.fullmatch(r"\d+", cells[0]):
        cells = cells[1:]
    return cells


def _medication_parse_segment(segment: Segment) -> Segment:
    cells = _table_cells(segment)
    if cells is None:
        return segment
    text = " ".join(cell for cell in cells if cell)
    if not text:
        return segment
    return Segment(segment.id, text, segment.start, segment.end)


def _table_medication_name(segment: Segment) -> str | None:
    cells = _table_cells(segment)
    if not cells:
        return None
    name_cell = cells[0]
    if name_cell.casefold() == "insulin":
        combined_name = _parse_medication_name(_medication_parse_segment(segment).text)
        if combined_name and combined_name.casefold() != "insulin":
            return combined_name
    parsed_name = _parse_medication_name(name_cell)
    if parsed_name and (
        _MEDICATION_FORM.match(name_cell) is not None
        or _medication_dose_match(name_cell) is not None
    ):
        return parsed_name
    return name_cell if name_cell and _has_balanced_brackets(name_cell) else None


_ORAL_SOLID_FORM = re.compile(
    r"^\s*(?:(?:[-*•]|\d+[.)])\s*)?"
    r"(?:tablets?|tabs?|t|capsules?|caps?|c)\.?(?:\s+|[:–—/-]\s*)",
    re.IGNORECASE,
)


def _bare_strength_number(
    segment_text: str,
    medication_name: str | None,
) -> re.Match[str] | None:
    if not medication_name:
        return None
    name_match = re.search(re.escape(medication_name), segment_text, re.IGNORECASE)
    if name_match is None:
        return None

    excluded_spans = [
        match.span()
        for pattern in (_MEDICATION_DURATION, _NUMERIC_DATE, _NUMERIC_FREQUENCY)
        for match in pattern.finditer(segment_text)
    ]
    for number_match in _STANDALONE_NUMBER.finditer(segment_text, name_match.end()):
        span = number_match.span()
        if any(start <= span[0] and span[1] <= end for start, end in excluded_spans):
            continue
        prefix = re.sub(r"^\s*\d+[.)]\s*", "", segment_text[: span[0]])
        if _bracket_stack(prefix) != []:
            continue
        between = segment_text[name_match.end() : span[0]]
        between = _DOSE_FORM_BETWEEN_NAME_AND_STRENGTH.sub("", between)
        if between.strip(" \t.,:;"):
            return None
        return number_match
    return None


def _reference_strength_dose(
    medication_name: str,
    number: str,
    drug_reference: Mapping[str, DrugReferenceEntry],
) -> tuple[str | None, bool]:
    reference = _drug_reference_match(medication_name, drug_reference)
    if reference is None:
        return None, False

    matches = {
        normalize_medication_dose(match.group(0))
        for strength in reference.strengths
        for match in _MEDICATION_DOSE.finditer(strength)
        if match.group("number").replace(",", "") == number
        and match.group("unit").casefold() in {"mcg", "mg", "g", "iu", "ml", "units"}
    }
    matches.discard(None)
    return (next(iter(matches)), True) if len(matches) == 1 else (None, bool(reference.strengths))


def _parse_medication_dose(
    segment_text: str,
    *,
    medication_name: str | None = None,
    drug_reference: Mapping[str, DrugReferenceEntry] | None = None,
) -> str | None:
    taper_dose = _parse_medication_taper_dose(segment_text)
    if taper_dose is not None:
        return taper_dose

    schedule_match = _MEDICATION_SCHEDULE_DOSE.search(segment_text)
    if schedule_match is not None:
        schedule = schedule_match.group("schedule")
        return f"{schedule} units"

    match = _medication_dose_match(segment_text)
    if match is not None:
        return normalize_medication_dose(match.group(0))

    name = medication_name or _parse_medication_name(segment_text)
    number_match = _bare_strength_number(segment_text, name)
    if number_match is None:
        return None
    number = number_match.group("number").replace(",", "")
    reference_dose, reference_has_strength = _reference_strength_dose(
        name or "",
        number,
        drug_reference or {},
    )
    if reference_dose is not None:
        return reference_dose
    if reference_has_strength or _ORAL_SOLID_FORM.match(segment_text) is None:
        return None
    return f"{number} mg"


def _parse_medication_taper_dose(segment_text: str) -> str | None:
    steps = _medication_taper_steps(segment_text)
    if len(steps) < 2:
        return None
    doses = []
    for step in steps:
        match = _MEDICATION_DOSE.search(step)
        if match is None or _bracket_stack(step[: match.start()]) != []:
            return None
        doses.append(normalize_medication_dose(match.group(0)))
    if any(dose is None for dose in doses):
        return None
    return " then ".join(dose for dose in doses if dose is not None)


def _medication_taper_steps(segment_text: str) -> list[str]:
    parts = re.split(r"\bthen\b", segment_text, flags=re.IGNORECASE)
    if len(parts) < 2:
        return []
    steps = [parts[0]]
    for part in parts[1:]:
        if re.match(r"\s*stop\b", part, re.IGNORECASE):
            break
        steps.append(part)
    return steps


def normalize_medication_dose(value: str | None) -> str | None:
    """Keep the complete value and use organizer spelling for count-based doses."""
    if value is None:
        return None
    match = _MEDICATION_DOSE.fullmatch(value.strip())
    if match is None:
        return value

    number = match.group("number").replace(",", "")
    unit = match.group("unit")
    normalized_unit = unit.casefold()
    if normalized_unit in {"tab", "tabs", "tablet", "tablets"}:
        unit = "tablets"
    elif normalized_unit in {"unit", "units"}:
        unit = "units"
    elif normalized_unit in {"puff", "puffs"}:
        unit = "puffs"
    elif normalized_unit in {"drop", "drops"}:
        unit = "drops"
    elif normalized_unit == "iu":
        unit = "IU"
    elif normalized_unit == "u":
        unit = "units"
    return f"{number} {unit}"


_STANDALONE_NUMBER = re.compile(
    r"(?<![\w./-])(?P<number>(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)(?![\w./-])"
)
_NUMERIC_DATE = re.compile(
    r"(?<!\d)(?:"
    r"\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|"
    r"\d{1,2}(?:st|nd|rd|th)?[\s-]+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)"
    r"\.?(?:[\s,-]+\d{2,4})?|"
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\.?\s+"
    r"\d{1,2}(?:st|nd|rd|th)?(?:,?\s+\d{2,4})?"
    r")(?!\d)",
    re.IGNORECASE,
)
_NUMERIC_FREQUENCY = re.compile(
    r"\b\d+(?:-\d+){1,3}\b|"
    r"\b(?:every|q)\s*\d+\s*(?:h|hrs?|hours?|d|days?)\b|"
    r"\b\d+\s*(?:times|x)\s*(?:daily|a\s+day|per\s+day)\b|"
    r"\b\d{1,2}:\d{2}\b",
    re.IGNORECASE,
)
_DOSE_FORM_BETWEEN_NAME_AND_STRENGTH = re.compile(
    r"\b(?:tablets?|tabs?|capsules?|caps?|sachets?)\b",
    re.IGNORECASE,
)
_INSULIN_QUALIFIER = re.compile(
    r"\b(glargine|aspart|lispro|regular|detemir|degludec|nph)\b",
    re.IGNORECASE,
)


def _complete_insulin_name(name: str, source_text: str) -> str:
    if name.casefold() != "insulin":
        return name
    qualifier = _INSULIN_QUALIFIER.search(source_text)
    if qualifier is None:
        return name
    value = qualifier.group(1)
    return f"Insulin {value.casefold()}"


def _medication_name_is_grounded(name: str, source_quote: str) -> bool:
    normalized_name = _normalize_whitespace(name).casefold()
    normalized_quote = _normalize_whitespace(source_quote.replace("|", " ")).casefold()
    if normalized_name in normalized_quote:
        return True
    if normalized_name.startswith("insulin "):
        qualifier = normalized_name.removeprefix("insulin ").strip()
        return "insulin" in normalized_quote and qualifier in normalized_quote
    return False


def _dose_is_grounded(
    value: str,
    source_quote: str,
    medication_name: str | None = None,
    drug_reference: Mapping[str, DrugReferenceEntry] | None = None,
) -> bool:
    normalized_value = normalize_medication_dose(value)
    parsed_source_dose = _parse_medication_dose(
        source_quote,
        medication_name=medication_name,
        drug_reference=drug_reference,
    )
    if (
        normalized_value is not None
        and normalized_value.casefold() == (parsed_source_dose or "").casefold()
    ):
        return True
    if parsed_source_dose is not None:
        return False
    normalized_quote = _normalize_whitespace(source_quote).casefold()
    return _normalize_whitespace(value).casefold() in normalized_quote


def _bracket_stack(text: str) -> list[str] | None:
    closing_to_opening = {")": "(", "]": "[", "}": "{"}
    stack: list[str] = []
    for character in text:
        if character in "([{":
            stack.append(character)
        elif character in closing_to_opening:
            if not stack or stack.pop() != closing_to_opening[character]:
                return None
    return stack


def _has_balanced_brackets(text: str) -> bool:
    stack = _bracket_stack(text)
    return stack == []


def _medication_dose_match(segment_text: str) -> re.Match[str] | None:
    if _INHALER_FORM_PREFIX.match(segment_text):
        for match in _MEDICATION_DOSE.finditer(segment_text):
            prefix = re.sub(r"^\s*\d+[.)]\s*", "", segment_text[: match.start()])
            if match.group("unit").casefold() in {"puff", "puffs"} and _bracket_stack(prefix) == []:
                return match

    schedule_match = _MEDICATION_SCHEDULE_DOSE.search(segment_text)
    if schedule_match is not None:
        prefix = re.sub(r"^\s*\d+[.)]\s*", "", segment_text[: schedule_match.start()])
        if _bracket_stack(prefix) == []:
            return schedule_match
    for match in _MEDICATION_DOSE.finditer(segment_text):
        prefix = re.sub(r"^\s*\d+[.)]\s*", "", segment_text[: match.start()])
        if _bracket_stack(prefix) == []:
            return match
    return None


def _parse_medication_duration(segment_text: str) -> tuple[str | None, int | None]:
    steps = _medication_taper_steps(segment_text)
    if len(steps) > 1:
        durations = [_parse_single_medication_duration(step) for step in steps]
        if all(days is not None for _, days in durations):
            total_days = sum(days for _, days in durations if days is not None)
            return f"{total_days} days", total_days
    return _parse_single_medication_duration(segment_text)


def _parse_single_medication_duration(segment_text: str) -> tuple[str | None, int | None]:
    match = _MEDICATION_DURATION.search(segment_text)
    if match is None:
        return None, None

    ratio_value = match.group("ratio_value")
    if ratio_value is not None:
        value = int(ratio_value)
        base = int(match.group("ratio_base"))
        if base == 12:
            unit = "month"
            days = value * 30
        elif base == 52:
            unit = "week"
            days = value * 7
        elif base == 7:
            if value % 7 == 0:
                weeks = value // 7
                unit = "week"
                value = weeks
                days = weeks * 7
            else:
                unit = "day"
                days = value
        else:
            return match.group(0), None
        return f"{value} {unit}{'' if value == 1 else 's'}", days

    value_text = (
        match.group("x_value") or match.group("for_value") or match.group("standalone_value")
    )
    unit = match.group("x_unit") or match.group("for_unit") or match.group("standalone_unit")
    if value_text is not None and unit is not None:
        value = 1 if value_text.casefold() == "one" else int(value_text)
        normalized_unit = unit.casefold()
        if normalized_unit.startswith(("wk", "week")):
            singular_unit = "week"
            days = value * 7
        elif normalized_unit.startswith("d"):
            singular_unit = "day"
            days = value
        elif normalized_unit.startswith(("mo", "month")):
            singular_unit = "month"
            days = value * 30
        else:
            singular_unit = "year"
            days = value * 365
        return f"{value} {singular_unit}{'' if value == 1 else 's'}", days

    text = match.group(0).casefold()
    if re.fullmatch(r"life\s*long", text):
        return "lifelong", None
    return "till review", None


def _normalize_drug_name(value: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", value.casefold()))


def _drug_reference_match(
    name: str | None,
    drug_reference: Mapping[str, DrugReferenceEntry],
) -> DrugReferenceEntry | None:
    if not name:
        return None
    candidates = [name]
    parenthetical_start = name.find("(")
    if parenthetical_start > 0:
        candidates.append(name[:parenthetical_start].strip())
    candidates.extend(
        _REFERENCE_RELEASE_SUFFIX.sub("", _REFERENCE_FORM_PREFIX.sub("", candidate)).strip()
        for candidate in tuple(candidates)
    )
    return next(
        (
            entry
            for candidate in candidates
            if (entry := drug_reference.get(_normalize_drug_name(candidate))) is not None
        ),
        None,
    )


def _non_drug_rule(name: str | None) -> str | None:
    if not name:
        return None
    for rule, pattern in _NON_DRUG_NAME_PATTERNS.items():
        if pattern.search(name):
            return rule
    return None


def _has_dosage_form(text: str) -> bool:
    return bool(_MEDICATION_FORM.match(text) or _MEDICATION_DOSAGE_FORM.search(text))


def _parse_medication_frequency(segment_text: str) -> str | None:
    schedule = _MEDICATION_SCHEDULE_DOSE.search(segment_text)
    if schedule is not None:
        nonzero_slots = sum(int(value) > 0 for value in schedule.group("schedule").split("-"))
        if nonzero_slots == 2:
            return "twice a day"
        if nonzero_slots == 3:
            return "three times daily"
        if nonzero_slots == 1:
            slots = schedule.group("schedule").split("-")
            return "at night" if slots[-1] != "0" else "once daily"

    for pattern, frequency in _MEDICATION_FREQUENCY_PATTERNS:
        if pattern.search(segment_text):
            base_frequency = frequency
            break
    else:
        schedule = re.search(r"(?<!\d)(?:\d+-){2,3}\d+(?!\d)", segment_text)
        base_frequency = _DOSE_SCHEDULES.get(schedule.group(0)) if schedule else None

    if base_frequency is None and re.search(r"\bevery morning\b", segment_text, re.I):
        base_frequency = "every morning"
    if base_frequency is None and re.search(r"\bevery four to six hours\b", segment_text, re.I):
        base_frequency = "every four to six hours"
    if base_frequency is None and re.search(
        r"\bevery 4\s*(?:-|to)\s*6 hours\b", segment_text, re.I
    ):
        base_frequency = "every four to six hours"
    if base_frequency is None and re.search(r"\bone\s+to\s+two\b", segment_text, re.I):
        base_frequency = "one to two"
    if base_frequency is None:
        base_frequency = extract_clock_schedule_phrase(segment_text)
    is_as_needed = bool(re.search(r"\b(?:p\.?\s*r\.?\s*n\.?|sos|as needed)\b", segment_text, re.I))
    if base_frequency is None and is_as_needed:
        return "as needed"
    if base_frequency is None:
        return None
    if is_as_needed and base_frequency != "as needed":
        return f"{base_frequency} as needed"
    return base_frequency


def frequency_is_grounded(frequency: str, source_quote: str) -> bool:
    """Return whether a normalized frequency is stated or represented in its source."""
    normalized_frequency = _normalize_whitespace(frequency).casefold()
    normalized_source = _normalize_whitespace(source_quote).casefold()
    return (
        normalized_frequency in normalized_source
        or _parse_medication_frequency(source_quote) == normalized_frequency
    )


@dataclass(frozen=True)
class MedicationSource:
    """Deterministically parsed medication details from one source segment."""

    segment: Segment
    name: str | None
    dose: str | None
    frequency: str | None
    duration_days: int | None
    with_food: bool | None
    duration_text: str | None = None
    route: str | None = None
    plain_language_purpose: str | None = None
    explicit_times: tuple[str, ...] = ()


@dataclass(frozen=True)
class RejectedMedicationCandidate:
    """A medication-like candidate rejected with an explicit detection rule."""

    segment_id: str
    name: str | None
    rule: str


@dataclass(frozen=True)
class MedicationLineScan:
    """Parsed medication segments and medication-like lines that need a warning."""

    medications: list[MedicationSource]
    unparsed_segments: list[Segment]
    rejected_candidates: list[RejectedMedicationCandidate]


def parse_medication_segment(
    segment: Segment,
    *,
    in_medication_section: bool = False,
    drug_reference: Mapping[str, DrugReferenceEntry] | None = None,
) -> MedicationSource | None:
    """Parse a medication-like source line without relying on the language model."""
    text = segment.text.strip()
    if not text or text.endswith(":"):
        return None

    form_prefix = _MEDICATION_FORM.match(text)
    dose_match = _medication_dose_match(text)
    frequency = _parse_medication_frequency(text)
    route_match = _MEDICATION_ROUTE.search(text)
    name = _parse_medication_name(text)
    if not name or any(word.casefold() in _PROSE_NAME_WORDS for word in name.split()):
        return None
    reference = _drug_reference_match(name, drug_reference or {})
    if _non_drug_rule(name) is not None:
        return None
    if dose_match is None and not _has_dosage_form(text) and reference is None:
        return None
    if form_prefix is not None and not name[0].isupper():
        return None
    if form_prefix is None and not in_medication_section and not name[0].isupper():
        return None

    dose = _parse_medication_dose(
        text,
        medication_name=name,
        drug_reference=drug_reference,
    )
    duration_text, duration_days = _parse_medication_duration(text)
    route = route_match.group(0) if route_match else None

    if re.search(r"\bwithout\s+(?:food|meals?)\b|\bon an empty stomach\b", text, re.I):
        with_food = False
    elif re.search(r"\b(?:with|after)\s+(?:food|meals?)\b", text, re.I):
        with_food = True
    else:
        with_food = None

    return MedicationSource(
        segment,
        name,
        dose,
        frequency,
        duration_days,
        with_food,
        duration_text,
        route,
        reference.plain_language_purpose if reference else None,
        () if is_as_needed_frequency(frequency) else extract_explicit_clock_times(text),
    )


def scan_medication_lines(
    segments: list[Segment],
    *,
    drug_reference: Mapping[str, DrugReferenceEntry] | None = None,
) -> MedicationLineScan:
    """Find medication lines while using medication headings to scope list entries."""
    medications: list[MedicationSource] = []
    unparsed_segments: list[Segment] = []
    rejected_candidates: list[RejectedMedicationCandidate] = []
    reference = (
        drug_reference if drug_reference is not None else load_drug_reference(required=False)
    )

    def reject(segment: Segment, name: str | None, rule: str) -> None:
        rejected_candidates.append(RejectedMedicationCandidate(segment.id, name, rule))
        logger.warning(
            "Rejected medication candidate %r in %s by rule %s",
            name,
            segment.id,
            rule,
            extra={
                "medication_candidate": name,
                "medication_segment_id": segment.id,
                "medication_rejection_rule": rule,
            },
        )

    for segment in _discharge_medication_segments(segments, reference):
        in_medication_section = True

        parse_segment = _medication_parse_segment(segment)
        text = parse_segment.text.strip()
        if not text or text.endswith(":"):
            continue

        prescription_names = _prescription_medication_names(text)
        if prescription_names:
            for name in prescription_names:
                rule = _non_drug_rule(name)
                matched_reference = _drug_reference_match(name, reference)
                has_drug_evidence = (
                    _has_dosage_form(text)
                    or _medication_dose_match(text) is not None
                    or matched_reference is not None
                )
                if rule is not None:
                    reject(segment, name, rule)
                elif not has_drug_evidence:
                    reject(segment, name, "missing_drug_evidence")
                else:
                    med_frequency = _parse_medication_frequency(text)
                    medications.append(
                        MedicationSource(
                            segment,
                            name,
                            _parse_medication_dose(
                                text,
                                medication_name=name,
                                drug_reference=reference,
                            ),
                            med_frequency,
                            None,
                            None,
                            route=_MEDICATION_ROUTE.search(text).group(0)
                            if _MEDICATION_ROUTE.search(text)
                            else None,
                            plain_language_purpose=(
                                matched_reference.plain_language_purpose
                                if matched_reference
                                else None
                            ),
                            explicit_times=()
                            if is_as_needed_frequency(med_frequency)
                            else extract_explicit_clock_times(text),
                        )
                    )
            continue

        has_form = _has_dosage_form(text)
        dose_match = _medication_dose_match(text)
        frequency = _parse_medication_frequency(text)
        route_match = _MEDICATION_ROUTE.search(text)
        name = _parse_medication_name(text)
        matched_reference = _drug_reference_match(name, reference)
        has_list_marker = bool(_LIST_ITEM.match(text))
        is_medication_candidate = (
            has_form
            or (
                (dose_match is not None or frequency is not None or route_match is not None)
                and name is not None
                and (in_medication_section or has_list_marker or name[0].isupper())
            )
            or (
                matched_reference is not None
                and (in_medication_section or has_list_marker or bool(name and name[0].isupper()))
            )
        )
        if not is_medication_candidate:
            continue

        if name is None:
            unparsed_segments.append(segment)
            reject(segment, None, "unparseable_candidate")
            continue
        non_drug_rule = _non_drug_rule(name)
        if non_drug_rule is not None:
            reject(segment, name, non_drug_rule)
            continue
        if not (has_form or dose_match is not None or matched_reference is not None):
            reject(segment, name, "missing_drug_evidence")
            continue

        parsed = parse_medication_segment(
            parse_segment,
            in_medication_section=in_medication_section,
            drug_reference=reference,
        )
        if parsed is None or parsed.name is None:
            unparsed_segments.append(segment)
            reject(segment, name, "unparseable_candidate")
        else:
            table_name = _table_medication_name(segment)
            medications.append(
                replace(
                    parsed,
                    segment=segment,
                    name=table_name or parsed.name,
                )
            )

    return MedicationLineScan(medications, unparsed_segments, rejected_candidates)


def _prescription_medication_names(text: str) -> list[str]:
    match = re.search(r"\bprescription\s+for\b", text, re.IGNORECASE)
    if match is None:
        return []
    clause = text[match.end() :]
    otherwise = re.search(r",?\s+and\s+otherwise\b", clause, re.IGNORECASE)
    if otherwise is not None:
        clause = clause[: otherwise.start()]
    first_name = re.match(r"\s*([A-Z][A-Za-z0-9-]*)\b", clause)
    names = [first_name.group(1)] if first_name is not None else []
    names.extend(re.findall(r"\band\s+([A-Z][A-Za-z0-9-]*)\b", clause))
    return list(dict.fromkeys(names))


def find_medication_lines(segments: list[Segment]) -> list[MedicationSource]:
    """Find source segments that match the medication line rules."""
    return scan_medication_lines(segments).medications


def _is_heading(segment: Segment) -> bool:
    stripped = segment.text.strip()
    return (
        stripped.endswith(":")
        or (stripped.isupper() and any(character.isalpha() for character in stripped))
        or _WOUND_CARE_STANDALONE.fullmatch(stripped) is not None
        or _INLINE_CARE_SECTION_HEADING.fullmatch(stripped) is not None
        or _STOP_MEDICATION_HEADING.match(stripped) is not None
        or _DOCTOR_SIGNATURE.match(stripped) is not None
        or _DASH_HEADING.fullmatch(stripped) is not None
    )


def _parse_follow_up_when(segment_text: str) -> str | None:
    dates = _follow_up_when_values(segment_text)
    return dates[0] if dates else None


def _follow_up_when_values(segment_text: str) -> list[str]:
    values = []
    for match in _FOLLOW_UP_DATE.finditer(segment_text):
        try:
            year = int(match.group("year"))
            if year < 100:
                year += 2000 if year < 70 else 1900
            month_name = match.group("month_name")
            if month_name:
                month_format = "%b" if len(month_name) <= 4 else "%B"
                value = (
                    datetime.strptime(
                        f"{match.group('day')} {month_name.rstrip('.')} {year}",
                        f"%d {month_format} %Y",
                    )
                    .date()
                    .isoformat()
                )
            else:
                value = date(
                    year,
                    int(match.group("month")),
                    int(match.group("day")),
                ).isoformat()
        except ValueError:
            continue
        if value not in values:
            values.append(value)
    if values:
        return values

    match = _FOLLOW_UP_WHEN.search(_normalize_whitespace(segment_text))
    if match is None:
        return []
    phrase = match.group(1).casefold()
    if phrase in {"tomorrow", "next week"}:
        return [phrase]
    return [re.sub(r"\s+", " ", phrase)]


def _group_follow_up_segments(
    segments: tuple[Segment, ...],
) -> list[tuple[list[Segment], str | None]]:
    groups: list[tuple[list[Segment], str | None]] = []
    for segment in segments:
        when_values = _follow_up_when_values(segment.text)
        if when_values:
            if groups and groups[-1][1] is None:
                groups[-1][0].append(segment)
                groups[-1] = (groups[-1][0], when_values[0])
                for when in when_values[1:]:
                    groups.append(([segment], when))
            else:
                groups.extend(([segment], when) for when in when_values)
        elif groups:
            groups[-1][0].append(segment)
        else:
            groups.append(([segment], None))
    return groups


def _split_run_on_medication(segment: Segment) -> list[Segment]:
    """Split a run-on line when at least two chunks parse as medications."""
    boundaries = list(_RUN_ON_MEDICATION_DELIMITER.finditer(segment.text))
    if not boundaries:
        return [segment]

    spans: list[tuple[int, int]] = []
    start = 0
    for boundary in boundaries:
        spans.append((start, boundary.start()))
        start = boundary.end()
    spans.append((start, len(segment.text)))

    chunks: list[Segment] = []
    parsed_count = 0
    for start, end in spans:
        raw_chunk = segment.text[start:end]
        left_trim = len(raw_chunk) - len(raw_chunk.lstrip())
        text = raw_chunk.strip()
        if not text:
            return [segment]
        chunk = Segment(
            segment.id,
            text,
            segment.start + start + left_trim,
            segment.start + start + left_trim + len(text),
        )
        parsed = parse_medication_segment(chunk, in_medication_section=True)
        if parsed is not None and parsed.name is not None:
            parsed_count += 1
        chunks.append(chunk)

    return chunks if parsed_count > 1 else [segment]


def number_segments(source_text: str) -> list[Segment]:
    """Split headings, list items, and sentences without losing source offsets."""
    segments: list[Segment] = []

    def add_segment(start: int, end: int) -> None:
        raw_text = source_text[start:end]
        left_trim = len(raw_text) - len(raw_text.lstrip())
        text = raw_text.strip()
        if text:
            segment_start = start + left_trim
            segments.append(
                Segment(
                    f"S{len(segments) + 1}",
                    text,
                    segment_start,
                    segment_start + len(text),
                )
            )

    def add_block(start: int, end: int, *, heading: bool) -> None:
        if heading:
            add_segment(start, end)
            return
        sentence_start = start
        for boundary in _SENTENCE_BOUNDARY.finditer(source_text, start, end):
            if _MEDICATION_FORM_ABBREVIATION.search(
                source_text[sentence_start : boundary.start()].rstrip()
            ):
                continue
            add_segment(sentence_start, boundary.start())
            sentence_start = boundary.end()
        add_segment(sentence_start, end)

    block_start: int | None = None
    block_end = 0
    block_is_heading = False

    def flush_block() -> None:
        nonlocal block_start
        if block_start is not None:
            add_block(block_start, block_end, heading=block_is_heading)
            block_start = None

    offset = 0
    for line in source_text.splitlines(keepends=True):
        content = line.rstrip("\r\n")
        stripped = content.strip()
        is_heading = bool(stripped) and (
            stripped.endswith(":")
            or (stripped.isupper() and any(character.isalpha() for character in stripped))
            or _WOUND_CARE_STANDALONE.fullmatch(stripped) is not None
            or _INLINE_CARE_SECTION_HEADING.fullmatch(stripped) is not None
            or _STOP_MEDICATION_HEADING.match(stripped) is not None
            or _DOCTOR_SIGNATURE.match(stripped) is not None
            or _DASH_HEADING.fullmatch(stripped) is not None
        )
        is_list_item = bool(_LIST_ITEM.match(content))
        is_table_line = stripped.startswith("|") or _TABLE_BORDER.match(content) is not None
        if not stripped:
            flush_block()
        elif (
            is_heading
            or is_list_item
            or is_table_line
            or _INLINE_LABEL.match(content)
            or _DOCTOR_SIGNATURE.match(stripped)
        ):
            flush_block()
            block_start = offset
            block_end = offset + len(content)
            block_is_heading = is_heading or _DOCTOR_SIGNATURE.match(stripped) is not None
            if block_is_heading:
                flush_block()
            elif is_table_line:
                flush_block()
        else:
            if block_start is None:
                block_start = offset
                block_is_heading = False
            block_end = offset + len(content)
        offset += len(line)
    flush_block()

    chunks = [
        section
        for segment in segments
        for chunk in _split_run_on_medication(segment)
        for section in _split_inline_care_sections(chunk)
    ]
    return [
        Segment(f"S{index}", segment.text, segment.start, segment.end)
        for index, segment in enumerate(chunks, start=1)
    ]


def _format_segments(segments: list[Segment]) -> str:
    return "\n".join(f"{segment.id}: {segment.text}" for segment in segments)


def _quote_for_ids(source_text: str, source_ids: list[str], segments: dict[str, Segment]) -> str:
    selected = [segments[segment_id] for segment_id in source_ids]
    start = min(segment.start for segment in selected)
    end = max(segment.end for segment in selected)
    return source_text[start:end]


def _trim_source_quote(quote: str, values: Mapping[str, Any]) -> str:
    """Keep a <=300-character verbatim window around source-supported values."""
    if len(quote) <= 300:
        return quote
    fields = ("name", "dose", "frequency", "route", "duration_text", "when", "text", "instruction")
    spans: list[tuple[int, int]] = []
    for field in fields:
        value = values.get(field)
        if not isinstance(value, str) or not value.strip():
            continue
        pattern = re.compile(r"\s+".join(re.escape(part) for part in value.split()), re.I)
        match = pattern.search(quote)
        if match and match.end() - match.start() <= 300:
            spans.append((match.start(), match.end()))

    start = spans[0][0] if spans else 0
    for span_start, span_end in spans[1:]:
        if max(start, span_start) < min(start + 300, span_end):
            start = min(start, span_start)
        elif span_start >= start + 300:
            continue
    return quote[start : start + 300]


def _resolve_extraction(
    extraction: _CarePlanExtraction,
    source_text: str,
    segments: dict[str, Segment],
) -> CarePlan:
    data: dict[str, Any] = extraction.model_dump()

    def resolve(value: Any) -> Any:
        if isinstance(value, dict):
            result = {
                key: resolve(item)
                for key, item in value.items()
                if key not in {"source_ids", "quote_override"}
            }
            if "source_ids" in value:
                segment_texts = [segments[segment_id].text for segment_id in value["source_ids"]]
                source_quote = value.get("quote_override") or _quote_for_ids(
                    source_text,
                    value["source_ids"],
                    segments,
                )
                result["source_quote"] = _trim_source_quote(source_quote, result)
                for key, item in result.items():
                    if isinstance(item, str):
                        result[key] = _missing_text(item)
                if "text" in result and result["text"] is None:
                    result["text"] = " ".join(segment_texts)
                if "instruction" in result and result["instruction"] is None:
                    result["instruction"] = " ".join(segment_texts)
                if "when" in result:
                    result["when"] = _missing_text(result["when"])
            return result
        if isinstance(value, list):
            return [resolve(item) for item in value]
        if isinstance(value, str):
            return _missing_text(value)
        return value

    return CarePlan.model_validate(resolve(data), context={"source_text": source_text})


def _used_segment_ids(extraction: _CarePlanExtraction) -> set[str]:
    items = [
        extraction.diagnosis_summary,
        *extraction.medications,
        *extraction.warnings,
        *extraction.follow_ups,
        *extraction.lifestyle_advice,
        *extraction.instructions,
        *extraction.condition_on_discharge,
        *extraction.diet,
        *extraction.stop_medicines,
        *extraction.wound_care,
        *extraction.other_advice,
        *extraction.allergies,
        *extraction.restrictions,
    ]
    return {segment_id for item in items for segment_id in item.source_ids}


def _medication_extraction(
    source: MedicationSource,
    segments: dict[str, Segment],
    drug_reference: Mapping[str, DrugReferenceEntry] | None = None,
) -> _MedicationExtraction | None:
    """Build a medication extraction exclusively from a deterministic parse."""
    parsed = source
    if parsed is None or parsed.name is None:
        return None
    return _MedicationExtraction.model_validate(
        {
            "source_ids": [parsed.segment.id],
            "name": parsed.name,
            "dose": parsed.dose,
            "frequency": parsed.frequency,
            "duration_days": parsed.duration_days,
            "duration_text": parsed.duration_text,
            "route": parsed.route,
            "with_food": parsed.with_food,
            "plain_language_purpose": parsed.plain_language_purpose,
            "explicit_times": list(parsed.explicit_times),
        },
        context={
            "segments": segments,
            "medication_ids": {parsed.segment.id},
            "drug_reference": drug_reference or {},
        },
    )


def _resume_home_medicine_extractions(
    segments: list[Segment],
    segments_by_id: dict[str, Segment],
    source_text: str,
) -> list[_QuotedTextExtraction]:
    items: list[_QuotedTextExtraction] = []
    for index, segment in enumerate(segments):
        match = _RESUME_HOME_MEDICINES.search(segment.text)
        if match is None:
            continue
        source_segments = [segment]
        text_parts = [_bullet_text(segment.text)]
        if not segment.text[match.end() :].strip(" \t:,-"):
            for candidate in segments[index + 1 :]:
                if _is_heading(candidate):
                    break
                if not (_medication_dose_match(candidate.text) or _has_dosage_form(candidate.text)):
                    break
                source_segments.append(candidate)
                text_parts.append(_bullet_text(candidate.text))
        quote_start = source_segments[0].start
        quote_end = source_segments[-1].end
        quote = source_text[quote_start:quote_end]
        if len(quote) > 300:
            match_position = segment.start + match.start()
            quote_start = max(quote_start, min(match_position, quote_end - 300))
            quote = source_text[quote_start : quote_start + 300]
        items.append(
            _QuotedTextExtraction.model_validate(
                {
                    "source_ids": [source_segment.id for source_segment in source_segments],
                    "quote_override": quote,
                    "text": " ".join(text_parts),
                },
                context={"segments": segments_by_id},
            )
        )
    return items


def _add_deterministic_items(
    extraction: _CarePlanExtraction,
    segments: list[Segment],
) -> _CarePlanExtraction:
    """Include unselected safety, care-instruction, and follow-up segments."""
    segments_by_id = {segment.id: segment for segment in segments}
    context = {"segments": segments_by_id}
    used_ids = _used_segment_ids(extraction)
    actionable_ids = {
        segment_id
        for item in [*extraction.medications, *extraction.warnings, *extraction.follow_ups]
        for segment_id in item.source_ids
    }
    warnings = list(extraction.warnings)
    follow_ups = [
        item.model_copy(
            update={
                "when": _parse_follow_up_when(
                    " ".join(segments_by_id[segment_id].text for segment_id in item.source_ids)
                )
            }
        )
        if _missing_text(item.when) is None
        else item
        for item in extraction.follow_ups
    ]
    lifestyle_advice = list(extraction.lifestyle_advice)
    other_advice = list(extraction.other_advice)
    other_advice_ids = {segment_id for item in other_advice for segment_id in item.source_ids}
    latest_heading = ""

    for segment in segments:
        if _is_heading(segment):
            latest_heading = segment.text.casefold()
            continue
        if _is_stopped_medication_line(segment):
            used_ids.add(segment.id)
            continue
        pain_advice = _PAIN_ADVICE_CUE.search(segment.text) or _PAIN_ADVICE_CUE.search(
            latest_heading
        )
        if pain_advice and segment.id not in other_advice_ids:
            other_advice.append(
                _QuotedTextExtraction.model_validate(
                    {"source_ids": [segment.id], "text": _bullet_text(segment.text)},
                    context=context,
                )
            )
            other_advice_ids.add(segment.id)
        if (
            SAFETY_CUE.search(segment.text)
            and not _CLINICAL_HISTORY_HEADING.search(latest_heading)
            and segment.id not in actionable_ids
            and segment.id not in used_ids
        ):
            warnings.append(
                _WarningExtraction.model_validate(
                    {"source_ids": [segment.id], "text": segment.text},
                    context=context,
                )
            )
            used_ids.add(segment.id)
            actionable_ids.add(segment.id)
            continue
        if segment.id in used_ids:
            continue
        if pain_advice:
            used_ids.add(segment.id)
            continue
        if "care instructions" in latest_heading or "lifestyle" in latest_heading:
            item = _QuotedTextExtraction.model_validate(
                {"source_ids": [segment.id], "text": _bullet_text(segment.text)},
                context=context,
            )
            lifestyle_advice.append(item)
            if _LIST_ITEM.match(segment.text) and not SAFETY_CUE.search(segment.text):
                other_advice.append(item)
            used_ids.add(segment.id)
        elif (
            _OTHER_ADVICE_HEADING.search(latest_heading)
            and _LIST_ITEM.match(segment.text)
            and not SAFETY_CUE.search(segment.text)
        ):
            other_advice.append(
                _QuotedTextExtraction.model_validate(
                    {"source_ids": [segment.id], "text": _bullet_text(segment.text)},
                    context=context,
                )
            )
            used_ids.add(segment.id)
        elif "follow" in latest_heading:
            for when in _follow_up_when_values(segment.text) or [None]:
                follow_ups.append(
                    _FollowUpExtraction.model_validate(
                        {
                            "source_ids": [segment.id],
                            "instruction": _bullet_text(segment.text),
                            "when": when,
                            "bring": _bring_items(segment.text),
                        },
                        context=context,
                    )
                )
            used_ids.add(segment.id)

    return extraction.model_copy(
        update={
            "warnings": warnings,
            "follow_ups": follow_ups,
            "lifestyle_advice": lifestyle_advice,
            "other_advice": other_advice,
        }
    )


def _bullet_text(text: str) -> str:
    return _LIST_ITEM.sub("", text, count=1).strip()


_DIAGNOSIS_CITATION = re.compile(r"\[(S\d+)\]", re.IGNORECASE)
_ALL_CAPS_HEADING_PREFIX = re.compile(r"\b[A-Z][A-Z0-9 &/()-]{2,}:\s*")


def _clean_diagnosis_summary(text: str) -> str:
    text = _DIAGNOSIS_CITATION.sub("", text)
    text = _ALL_CAPS_HEADING_PREFIX.sub("", text)
    text = re.sub(r"\s+,\s*", " ", text)
    text = re.sub(r"\s+([.,;:!?])", r"\1", text)
    return _deduplicate_diagnosis_sentences(text.strip(" \t\r\n,;:"))


def _deduplicate_diagnosis_sentences(text: str) -> str:
    sentences = [
        sentence.strip()
        for sentence in re.split(r"(?<=[.!?])\s+|\s*\n+\s*", text)
        if sentence.strip()
    ]
    retained: list[tuple[str, list[str]]] = []
    for sentence in sentences:
        words = [word for word in re.findall(r"[a-z0-9]+", sentence.casefold()) if word != "and"]
        if not words:
            continue
        matching_indices = [
            index
            for index, (_, prior_words) in enumerate(retained)
            if _contains_word_sequence(prior_words, words)
            or _contains_word_sequence(words, prior_words)
        ]
        if not matching_indices:
            retained.append((sentence, words))
            continue

        candidates = [retained[index] for index in matching_indices] + [(sentence, words)]
        best = max(candidates, key=lambda item: len(item[1]))
        for index in reversed(matching_indices):
            del retained[index]
        retained.insert(min(matching_indices), best)
    return " ".join(sentence for sentence, _ in retained)


def _contains_word_sequence(container: list[str], sequence: list[str]) -> bool:
    return any(
        container[index : index + len(sequence)] == sequence
        for index in range(len(container) - len(sequence) + 1)
    )


def _first_diagnosis_segments(segments: list[Segment]) -> list[Segment]:
    for index, segment in enumerate(segments):
        if _is_heading(segment) and re.search(r"\bdiagnos(?:is|es)\b", segment.text, re.IGNORECASE):
            diagnosis_body = []
            for candidate in segments[index + 1 :]:
                if _is_heading(candidate):
                    break
                diagnosis_body.append(candidate)
                if len(diagnosis_body) == 2:
                    break
            if diagnosis_body:
                return diagnosis_body

    diagnosis_segments = [
        segment
        for segment in segments
        if not _is_heading(segment)
        and re.search(r"\bdiagnos(?:is|es)\b", segment.text, re.IGNORECASE)
    ]
    candidates = diagnosis_segments or [segment for segment in segments if not _is_heading(segment)]
    selected: list[Segment] = []
    for segment in candidates:
        if selected and segment.end - selected[0].start > 300:
            break
        selected.append(segment)
    return selected or segments[:1]


def _diagnosis_extraction(
    raw_output: str,
    segments: list[Segment],
    segments_by_id: dict[str, Segment],
) -> _QuotedTextExtraction:
    fallback_segments = _first_diagnosis_segments(segments)
    fallback_ids = [segment.id for segment in fallback_segments]
    citations = list(
        dict.fromkeys(
            match.group(1).upper()
            for match in _DIAGNOSIS_CITATION.finditer(raw_output)
            if match.group(1).upper() in segments_by_id
        )
    )

    text = _clean_diagnosis_summary(raw_output)
    source_ids = citations
    if not text or not citations:
        text = _clean_diagnosis_summary(" ".join(segment.text for segment in fallback_segments))
        source_ids = fallback_ids

    ordered_ids = sorted(source_ids, key=lambda segment_id: segments_by_id[segment_id].start)
    bounded_ids: list[str] = []
    first_start = segments_by_id[ordered_ids[0]].start
    for segment_id in ordered_ids:
        if segments_by_id[segment_id].end - first_start > 300:
            break
        bounded_ids.append(segment_id)
    if not bounded_ids:
        bounded_ids = fallback_ids[:1]

    return _QuotedTextExtraction.model_validate(
        {"source_ids": bounded_ids, "text": text},
        context={"segments": segments_by_id},
    )


def extract_care_plan(
    source_text: str,
    *,
    client: OpenAI | None = None,
    raw_output_callback: Callable[[str], None] | None = None,
    drug_reference: Mapping[str, DrugReferenceEntry] | None = None,
) -> CarePlan | NeedsReview:
    """Extract a diagnosis summary and deterministically build the rest of the care plan."""
    if client is None:
        client = OpenAI(
            base_url=os.getenv("LLM_BASE_URL", "http://localhost:11434/v1"),
            api_key=os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY") or "ollama",
        )

    segments = number_segments(source_text)
    if not segments:
        return NeedsReview(
            needs_review=True,
            raw_model_output="",
            reason="The source summary contains no extractable text.",
        )
    segments_by_id = {segment.id: segment for segment in segments}
    reference = (
        drug_reference if drug_reference is not None else load_drug_reference(required=False)
    )
    medication_scan = scan_medication_lines(segments, drug_reference=reference)
    medication_sources = medication_scan.medications
    model = os.getenv("LLM_MODEL", "llama3.1:8b")
    user_prompt = (
        "Write only the diagnosis summary in two to three sentences. Cite the source segment "
        "IDs inline in square brackets, such as [S1]. Use no facts beyond the summary.\n\n"
        f"Numbered summary:\n{_format_segments(segments)}"
    )
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": DIAGNOSIS_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0,
    )
    content = response.choices[0].message.content
    raw_model_output = content if content is not None else ""
    if raw_output_callback is not None:
        raw_output_callback(raw_model_output)

    diagnosis = _diagnosis_extraction(raw_model_output, segments, segments_by_id)
    section_extractions: dict[str, list[Any]] = {
        "instructions": [],
        "diet": [],
        "warnings": [],
        "follow_ups": [],
        "condition_on_discharge": [],
        "wound_care": [],
        "other_advice": [],
        "allergies": [],
        "restrictions": [],
    }
    for section in _labelled_section_bodies(segments):
        if section.category == "stop_medicines":
            continue
        if section.category == "warnings":
            for body_segment in section.segments:
                quote = source_text[body_segment.start : body_segment.end]
                section_extractions["warnings"].append(
                    _WarningExtraction.model_validate(
                        {
                            "source_ids": [body_segment.id],
                            "quote_override": quote,
                            "text": _bullet_text(body_segment.text),
                        },
                        context={"segments": segments_by_id},
                    )
                )
            continue
        if section.category == "follow_ups":
            for body_group, when in _group_follow_up_segments(section.segments):
                group_start = body_group[0].start
                group_end = body_group[-1].end
                if group_end - group_start > 300:
                    body_groups = [
                        ([body_segment], _parse_follow_up_when(body_segment.text))
                        for body_segment in body_group
                    ]
                else:
                    body_groups = [(body_group, when)]
                for source_group, group_when in body_groups:
                    source_start = source_group[0].start
                    source_end = source_group[-1].end
                    quote = source_text[source_start:source_end]
                    if len(quote) > 300:
                        date_match = _FOLLOW_UP_DATE.search(quote)
                        anchor_start = date_match.start() if date_match else 0
                        window_start = max(0, anchor_start - 150)
                        window_start = min(window_start, len(quote) - 300)
                        quote = source_text[
                            source_start + window_start : source_start + window_start + 300
                        ]
                    instruction = " ".join(
                        _bullet_text(body_segment.text) for body_segment in source_group
                    )
                    section_extractions["follow_ups"].append(
                        _FollowUpExtraction.model_validate(
                            {
                                "source_ids": list(
                                    dict.fromkeys(body_segment.id for body_segment in source_group)
                                ),
                                "quote_override": quote,
                                "instruction": instruction,
                                "when": group_when,
                                "bring": _bring_items(instruction),
                            },
                            context={"segments": segments_by_id},
                        )
                    )
            continue
        if section.category in {"wound_care", "allergies", "restrictions"}:
            for body_segment in section.segments:
                quote = source_text[body_segment.start : body_segment.end]
                section_extractions[section.category].append(
                    _QuotedTextExtraction.model_validate(
                        {
                            "source_ids": [body_segment.id],
                            "quote_override": quote,
                            "text": _bullet_text(body_segment.text),
                        },
                        context={"segments": segments_by_id},
                    )
                )
            continue
        if section.category == "instructions" and any(
            _RESUME_HOME_MEDICINES.search(body_segment.text) for body_segment in section.segments
        ):
            body_groups = [section.segments]
        else:
            body_groups = [(body_segment,) for body_segment in section.segments]
        for body_group in body_groups:
            source_ids = [body_segment.id for body_segment in body_group]
            quote = source_text[body_group[0].start : body_group[-1].end]
            text = " ".join(_normalize_whitespace(body_segment.text) for body_segment in body_group)
            context = {"segments": segments_by_id}
            if section.category == "follow_ups":
                section_extractions[section.category].append(
                    _FollowUpExtraction.model_validate(
                        {
                            "source_ids": source_ids,
                            "quote_override": quote,
                            "instruction": text,
                            "when": _parse_follow_up_when(text),
                            "bring": _bring_items(text),
                        },
                        context=context,
                    )
                )
            else:
                section_extractions[section.category].append(
                    _QuotedTextExtraction.model_validate(
                        {
                            "source_ids": source_ids,
                            "quote_override": quote,
                            "text": text,
                        },
                        context=context,
                    )
                )
                if section.label == "discharge_instructions":
                    for body_segment in body_group:
                        original_segment = segments_by_id[body_segment.id]
                        if _LIST_ITEM.match(original_segment.text) and not SAFETY_CUE.search(
                            body_segment.text
                        ):
                            body_quote = source_text[body_segment.start : body_segment.end]
                            section_extractions["other_advice"].append(
                                _QuotedTextExtraction.model_validate(
                                    {
                                        "source_ids": [body_segment.id],
                                        "quote_override": body_quote,
                                        "text": body_segment.text,
                                    },
                                    context=context,
                                )
                            )

    medication_items: list[_MedicationExtraction] = []
    for source in medication_sources:
        medication = _medication_extraction(source, segments_by_id, reference)
        if medication is not None:
            medication_items.append(medication)
    diagnostic_warnings: list[_WarningExtraction] = []

    def add_diagnostic(segment: Segment, text: str) -> None:
        diagnostic_warnings.append(
            _WarningExtraction.model_validate(
                {
                    "source_ids": [segment.id],
                    "quote_override": segment.text[:300],
                    "text": text,
                    "diagnostic": True,
                },
                context={"segments": segments_by_id},
            )
        )

    for source in medication_sources:
        if source.dose is None:
            add_diagnostic(
                source.segment,
                f"Medication {source.name} in source segment {source.segment.id} "
                "has no parseable dose.",
            )
        if source.frequency is None:
            add_diagnostic(
                source.segment,
                f"Medication {source.name} in source segment {source.segment.id} "
                "has no parseable frequency.",
            )
    for segment in medication_scan.unparsed_segments:
        add_diagnostic(
            segment,
            f"Medication-like source segment {segment.id} was skipped because its "
            "details could not be parsed safely.",
        )

    extraction = _CarePlanExtraction.model_validate(
        {
            "diagnosis_summary": diagnosis.model_dump(),
            "medications": [medication.model_dump() for medication in medication_items],
            "warnings": [item.model_dump() for item in section_extractions["warnings"]],
            "follow_ups": [item.model_dump() for item in section_extractions["follow_ups"]],
            "lifestyle_advice": [],
            "instructions": [item.model_dump() for item in section_extractions["instructions"]],
            "condition_on_discharge": [
                item.model_dump() for item in section_extractions["condition_on_discharge"]
            ],
            "diet": [item.model_dump() for item in section_extractions["diet"]],
            "stop_medicines": [
                item.model_dump()
                for item in _stopped_medicine_extractions(segments, segments_by_id)
            ],
            "wound_care": [item.model_dump() for item in section_extractions["wound_care"]],
            "other_advice": [item.model_dump() for item in section_extractions["other_advice"]],
            "allergies": [item.model_dump() for item in section_extractions["allergies"]],
            "restrictions": [item.model_dump() for item in section_extractions["restrictions"]],
            "continue_previous_medications": _continues_previous_medicines(source_text),
        },
        context={
            "segments": segments_by_id,
            "medication_ids": {medication.source_ids[0] for medication in medication_items},
            "drug_reference": reference,
        },
    )
    existing_instruction_ids = {
        segment_id for item in extraction.instructions for segment_id in item.source_ids
    }
    resumed_medicine_items = [
        item
        for item in _resume_home_medicine_extractions(
            segments,
            segments_by_id,
            source_text,
        )
        if item.source_ids[0] not in existing_instruction_ids
    ]
    if resumed_medicine_items:
        extraction = extraction.model_copy(
            update={
                "instructions": [
                    *extraction.instructions,
                    *resumed_medicine_items,
                ]
            }
        )
    extraction = _add_deterministic_items(extraction, segments)
    if diagnostic_warnings:
        extraction = extraction.model_copy(
            update={"warnings": [*extraction.warnings, *diagnostic_warnings]}
        )
    return _resolve_extraction(extraction, source_text, segments_by_id)
