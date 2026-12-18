"""Pydantic schemas for care plans extracted from discharge summaries."""

import re

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator

_LEADING_LIST_MARKER = re.compile(r"^\s*[-*]\s+")
_CLOCK_24H_STRICT = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
_AS_NEEDED_FREQ = re.compile(r"\b(?:p\.?\s*r\.?\s*n\.?|sos|as\s+needed)\b", re.IGNORECASE)


def _strip_leading_list_markers(value: str) -> str:
    while _LEADING_LIST_MARKER.match(value):
        value = _LEADING_LIST_MARKER.sub("", value, count=1)
    return value


class SourceQuotedModel(BaseModel):
    """Base model that verifies its quote against the original source text."""

    model_config = ConfigDict(extra="forbid")

    source_quote: str = Field(min_length=1, max_length=300)

    @model_validator(mode="before")
    @classmethod
    def strip_list_markers(cls, value: object) -> object:
        if not isinstance(value, dict):
            return value
        cleaned = dict(value)
        for field_name, field_value in cleaned.items():
            if field_name == "source_quote":
                continue
            if isinstance(field_value, str):
                cleaned[field_name] = _strip_leading_list_markers(field_value)
            elif isinstance(field_value, list):
                cleaned[field_name] = [
                    _strip_leading_list_markers(item) if isinstance(item, str) else item
                    for item in field_value
                ]
        return cleaned

    @model_validator(mode="after")
    def quote_is_in_source(self, info: ValidationInfo) -> "SourceQuotedModel":
        source_text = (info.context or {}).get("source_text")
        if not isinstance(source_text, str):
            raise ValueError("validation context must include the raw source text as 'source_text'")
        if self.source_quote not in source_text:
            raise ValueError("source_quote must be a verbatim substring of source_text")
        return self


class QuotedText(SourceQuotedModel):
    """Text extracted from a source, with its supporting verbatim quote."""

    text: str = Field(min_length=1)


class Medication(SourceQuotedModel):
    """A medication instruction from a discharge summary."""

    name: str = Field(min_length=1)
    dose: str | None = None
    frequency: str | None = None
    duration_days: int | None = None
    duration_text: str | None = None
    route: str | None = None
    with_food: bool | None = None
    plain_language_purpose: str | None = None
    explicit_times: list[str] = Field(default_factory=list)
    confirmed_times: list[str] = Field(default_factory=list)
    confirmed_times_by: str | None = None
    confirmed_times_at: str | None = None

    @field_validator("confirmed_times", mode="after")
    @classmethod
    def validate_confirmed_times(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for raw in values:
            item = raw.strip()
            if not _CLOCK_24H_STRICT.fullmatch(item):
                raise ValueError(
                    f"confirmed_times entries must use 24-hour HH:MM format, got {raw!r}"
                )
            if item not in seen:
                seen.add(item)
                cleaned.append(item)
        return cleaned

    @model_validator(mode="after")
    def validate_confirmed_times_not_as_needed(self) -> "Medication":
        if self.confirmed_times and self.frequency and _AS_NEEDED_FREQ.search(self.frequency):
            raise ValueError(
                "SOS / PRN / as-needed medicines cannot have clinician-confirmed fixed clock times."
            )
        if not self.confirmed_times:
            self.confirmed_times_by = None
            self.confirmed_times_at = None
        return self


class WarningItem(SourceQuotedModel):
    """A warning or symptom requiring attention."""

    text: str = Field(min_length=1)
    diagnostic: bool = False


class FollowUp(SourceQuotedModel):
    """A follow-up instruction."""

    instruction: str = Field(min_length=1)
    when: str | None = Field(default=None, min_length=1)
    bring: list[str] = Field(default_factory=list)


class CarePlan(BaseModel):
    """Structured care plan extracted from a hospital discharge summary."""

    model_config = ConfigDict(extra="forbid")

    diagnosis_summary: QuotedText
    medications: list[Medication]
    warnings: list[WarningItem]
    follow_ups: list[FollowUp]
    lifestyle_advice: list[QuotedText]
    instructions: list[QuotedText] = Field(default_factory=list)
    condition_on_discharge: list[QuotedText] = Field(default_factory=list)
    diet: list[QuotedText] = Field(default_factory=list)
    stop_medicines: list[QuotedText] = Field(default_factory=list)
    wound_care: list[QuotedText] = Field(default_factory=list)
    other_advice: list[QuotedText] = Field(default_factory=list)
    allergies: list[QuotedText] = Field(default_factory=list)
    restrictions: list[QuotedText] = Field(default_factory=list)
    continue_previous_medications: bool = False
