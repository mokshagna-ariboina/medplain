"""Source-to-output clinical traceability and provenance helpers for clinician review."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from medplain.planner import Segment, _is_heading, number_segments
from medplain.schema import CarePlan, Medication
from medplain.timing import (
    classify_timing_provenance,
    extract_explicit_clock_times,
    is_as_needed_frequency,
    medication_confirmed_times,
    medication_explicit_times,
    parse_confirmed_clock_times,
)

_PAGE_FORM_FEED = "\f"
_EXPLICIT_PAGE_MARKER = re.compile(
    r"(?:^|\n)\s*(?:---+|\*\*\*|\[)?\s*Page\s+(?P<page>\d+)(?:\s+of\s+\d+)?\s*(?:---+|\]|:)?\s*(?=\n|$)",
    re.IGNORECASE,
)


def detect_page_markers(source_text: str) -> list[tuple[int, int]]:
    """Return sorted (char_offset, page_number) only when source contains explicit page markers."""
    markers: list[tuple[int, int]] = []
    if _PAGE_FORM_FEED in source_text:
        page = 1
        markers.append((0, page))
        idx = 0
        while True:
            pos = source_text.find(_PAGE_FORM_FEED, idx)
            if pos < 0:
                break
            page += 1
            markers.append((pos + 1, page))
            idx = pos + 1
        return markers

    for match in _EXPLICIT_PAGE_MARKER.finditer(source_text):
        page_num = int(match.group("page"))
        markers.append((match.start(), page_num))
    markers.sort(key=lambda item: item[0])
    return markers


def page_number_for_offset(
    offset: int | None,
    page_markers: list[tuple[int, int]],
) -> int | None:
    """Resolve page number strictly from explicit markers; returns None if unpaginated."""
    if offset is None or not page_markers:
        return None
    current_page: int | None = None
    for marker_offset, page_num in page_markers:
        if marker_offset <= offset:
            current_page = page_num
        else:
            break
    return current_page


def locate_quote_evidence(
    source_text: str,
    quote: str | None,
    segments: list[Segment],
    page_markers: list[tuple[int, int]],
) -> dict[str, Any]:
    """Locate section heading, page number (if paginated), and segment IDs for a verbatim quote."""
    if not quote or not source_text:
        return {
            "grounded": False,
            "section": None,
            "page_number": None,
            "segment_ids": [],
            "source_quote": quote or "",
        }
    start = source_text.find(quote)
    if start < 0:
        return {
            "grounded": False,
            "section": None,
            "page_number": None,
            "segment_ids": [],
            "source_quote": quote,
        }
    end = start + len(quote)
    overlapping = [
        segment for segment in segments if start < segment.end and segment.start < end
    ]
    segment_ids = [segment.id for segment in overlapping]

    section_heading: str | None = None
    anchor_start = overlapping[0].start if overlapping else start
    for segment in segments:
        if segment.start > anchor_start:
            break
        if _is_heading(segment):
            section_heading = segment.text.rstrip(":- ").strip() or None

    return {
        "grounded": True,
        "section": section_heading,
        "page_number": page_number_for_offset(start, page_markers),
        "segment_ids": segment_ids,
        "source_quote": quote,
    }


def _display_optional(value: Any, empty_label: str = "Not specified") -> str:
    if value is None or value == "":
        return empty_label
    if isinstance(value, bool):
        return "Yes (with food)" if value else "No (without food)"
    if isinstance(value, list):
        return ", ".join(str(v) for v in value) if value else "None specified"
    return str(value)


def _medication_snapshot(med: Medication) -> dict[str, str]:
    duration = med.duration_text or (
        f"{med.duration_days} days" if med.duration_days is not None else ""
    )
    return {
        "name": med.name,
        "dose": med.dose or "",
        "route": med.route or "",
        "frequency": med.frequency or "",
        "explicit_times": ", ".join(medication_explicit_times(med)),
        "confirmed_times": ", ".join(medication_confirmed_times(med)),
        "duration": duration,
        "with_food": (
            "with food"
            if med.with_food is True
            else "without food"
            if med.with_food is False
            else ""
        ),
        "plain_language_purpose": med.plain_language_purpose or "",
    }


def _build_provenance_row(
    *,
    source_text: str,
    source_document: str,
    summary_id: str,
    segments: list[Segment],
    page_markers: list[tuple[int, int]],
    corrections: Mapping[str, Mapping[str, Any]],
    unverified_set: set[str],
    translations: Mapping[str, Any],
    field_path: str,
    field_label: str,
    extracted_value: Any,
    current_value: Any,
    source_quote: str | None,
    default_origin: str,
    editable_kind: str | None = None,
    note_override: str | None = None,
    telugu_key: str | None = None,
    require_presence: bool = False,
    empty_label: str = "Not specified",
    origin_when_corrected: str = "manually_corrected",
    raw_current_value: str | None = None,
    corrected_by_override: str | None = None,
    corrected_at_override: str | None = None,
) -> dict[str, Any]:
    """Construct one clinician-facing provenance record with evidence and status."""
    evidence = locate_quote_evidence(source_text, source_quote, segments, page_markers)
    correction = corrections.get(field_path)
    is_corrected = correction is not None or extracted_value != current_value

    if is_corrected:
        origin = origin_when_corrected
        review_status = "corrected"
    elif not evidence["grounded"] or (require_presence and not current_value):
        origin = default_origin
        review_status = "missing_evidence"
    elif (
        isinstance(current_value, str)
        and current_value.strip()
        and current_value.strip().casefold() in unverified_set
    ):
        origin = default_origin
        review_status = "needs_review"
    else:
        origin = default_origin
        review_status = "verified"

    te_entry = translations.get(telugu_key) if telugu_key else None
    telugu_text = getattr(te_entry, "text", None) if te_entry is not None else None
    if te_entry is not None and getattr(te_entry, "needs_translation_review", False):
        if review_status == "verified":
            review_status = "needs_review"

    raw_value = (
        raw_current_value
        if raw_current_value is not None
        else ("" if current_value is None else str(current_value))
    )
    return {
        "field_path": field_path,
        "field_label": field_label,
        "extracted_value": _display_optional(extracted_value, empty_label=empty_label),
        "current_value": _display_optional(current_value, empty_label=empty_label),
        "raw_current_value": raw_value,
        "is_corrected": is_corrected,
        "origin": origin,
        "review_status": review_status,
        "source_document": f"{source_document} ({summary_id})" if summary_id else source_document,
        "page_number": evidence["page_number"],
        "section": evidence["section"],
        "segment_ids": evidence["segment_ids"],
        "source_quote": evidence["source_quote"],
        "telugu_excerpt": telugu_text,
        "editable_kind": editable_kind,
        "note": note_override or (correction.get("note") if correction else None),
        "corrected_by": (
            corrected_by_override or (correction.get("reviewer") if correction else None)
        ),
        "corrected_at": (
            corrected_at_override or (correction.get("timestamp") if correction else None)
        ),
    }


def _append_medication_provenance(
    rows: list[dict[str, Any]],
    plan: CarePlan,
    baseline: CarePlan,
    slot_lookup: Mapping[int, Any],
    row_builder: Any,
) -> None:
    """Append provenance rows for every extracted medication and timing field."""
    for index, med in enumerate(plan.medications):
        orig_med = baseline.medications[index] if index < len(baseline.medications) else med
        orig_snap = _medication_snapshot(orig_med)
        curr_snap = _medication_snapshot(med)

        rows.append(
            row_builder(
                field_path=f"medications[{index}].name",
                field_label=f"Medicine {index + 1} · Name",
                extracted_value=orig_snap["name"],
                current_value=curr_snap["name"],
                source_quote=med.source_quote,
                default_origin="extracted",
                require_presence=True,
            )
        )
        rows.append(
            row_builder(
                field_path=f"medications[{index}].dose",
                field_label=f"{med.name} · Dose",
                extracted_value=orig_snap["dose"],
                current_value=curr_snap["dose"],
                source_quote=med.source_quote,
                default_origin=(
                    "transformed"
                    if med.dose and med.dose.casefold() not in med.source_quote.casefold()
                    else "extracted"
                ),
                editable_kind="text",
                require_presence=True,
            )
        )
        if med.route or orig_snap["route"]:
            rows.append(
                row_builder(
                    field_path=f"medications[{index}].route",
                    field_label=f"{med.name} · Route",
                    extracted_value=orig_snap["route"],
                    current_value=curr_snap["route"],
                    source_quote=med.source_quote,
                    default_origin="extracted",
                    editable_kind="text",
                )
            )
        timing_source = classify_timing_provenance(
            med.frequency,
            medication_explicit_times(med),
            slot_lookup.get(index),
            confirmed_times=medication_confirmed_times(med),
        )
        rows.append(
            row_builder(
                field_path=f"medications[{index}].frequency",
                field_label=f"{med.name} · Frequency",
                extracted_value=orig_snap["frequency"],
                current_value=curr_snap["frequency"],
                source_quote=med.source_quote,
                default_origin=(
                    "transformed"
                    if med.frequency and med.frequency.casefold() not in med.source_quote.casefold()
                    else "extracted"
                ),
                editable_kind="text",
                note_override=f"Timing classification: {timing_source}",
                telugu_key=f"medication_frequency:{index}",
                require_presence=True,
            )
        )
        explicit_placeholder = "Not specified (not inferred from OD/BD/TDS)"
        rows.append(
            row_builder(
                field_path=f"medications[{index}].explicit_times",
                field_label=f"{med.name} · Source explicit clock times",
                extracted_value=orig_snap["explicit_times"] or explicit_placeholder,
                current_value=curr_snap["explicit_times"] or explicit_placeholder,
                source_quote=med.source_quote,
                default_origin="extracted",
                note_override=(
                    "Exact clock times extracted only when explicitly written in the source; "
                    "never derived from OD/BD/TDS."
                ),
            )
        )
        if is_as_needed_frequency(med.frequency):
            rows.append(
                row_builder(
                    field_path=f"medications[{index}].confirmed_times",
                    field_label=f"{med.name} · Clinician-confirmed reminder times",
                    extracted_value="Not applicable (SOS / PRN)",
                    current_value="Disabled for SOS / PRN medicines",
                    raw_current_value="",
                    source_quote=med.source_quote,
                    default_origin="extracted",
                    editable_kind=None,
                    note_override=(
                        "SOS / PRN / as-needed medicines never receive fixed clock reminders."
                    ),
                )
            )
        else:
            confirmed_note = (
                f"Clinician-confirmed administration clock time(s) "
                f"({med.confirmed_times_by or 'Clinician'} at "
                f"{med.confirmed_times_at or 'recorded time'}); "
                "source quote and original frequency remain unchanged."
                if curr_snap["confirmed_times"]
                else (
                    "Optional: enter exact clock times (e.g. 08:00, 20:00 or 8:00 AM, 8:00 PM) "
                    "confirmed by clinician to enable patient reminders. "
                    "Leave blank to keep frequency without invented reminder times."
                )
            )
            rows.append(
                row_builder(
                    field_path=f"medications[{index}].confirmed_times",
                    field_label=f"{med.name} · Clinician-confirmed reminder times",
                    extracted_value=orig_snap["confirmed_times"],
                    current_value=curr_snap["confirmed_times"],
                    raw_current_value=curr_snap["confirmed_times"],
                    source_quote=med.source_quote,
                    default_origin="extracted",
                    editable_kind="confirmed_times",
                    note_override=confirmed_note,
                    empty_label="Not confirmed (no reminder times set)",
                    origin_when_corrected=(
                        "clinician_confirmed"
                        if curr_snap["confirmed_times"]
                        else "manually_corrected"
                    ),
                    corrected_by_override=med.confirmed_times_by,
                    corrected_at_override=med.confirmed_times_at,
                )
            )
        rows.append(
            row_builder(
                field_path=f"medications[{index}].duration",
                field_label=f"{med.name} · Duration",
                extracted_value=orig_snap["duration"] or "Not specified",
                current_value=curr_snap["duration"] or "Not specified",
                source_quote=med.source_quote,
                default_origin="transformed" if curr_snap["duration"] else "extracted",
                editable_kind="text",
                telugu_key=f"medication_duration:{index}",
            )
        )
        if med.with_food is not None or orig_med.with_food is not None:
            rows.append(
                row_builder(
                    field_path=f"medications[{index}].with_food",
                    field_label=f"{med.name} · Food instruction",
                    extracted_value=orig_med.with_food,
                    current_value=med.with_food,
                    source_quote=med.source_quote,
                    default_origin="extracted",
                    editable_kind="bool_food",
                    telugu_key=f"medication_food:{index}",
                )
            )
        if med.plain_language_purpose or orig_med.plain_language_purpose:
            rows.append(
                row_builder(
                    field_path=f"medications[{index}].plain_language_purpose",
                    field_label=f"{med.name} · Plain-language purpose",
                    extracted_value=orig_snap["plain_language_purpose"],
                    current_value=curr_snap["plain_language_purpose"],
                    source_quote=med.source_quote,
                    default_origin="transformed",
                    note_override=(
                        "Purpose enriched from drug reference glossary "
                        "when matched by medication name."
                    ),
                    telugu_key=f"medication_purpose:{index}",
                )
            )


def _append_section_provenance(
    rows: list[dict[str, Any]],
    plan: CarePlan,
    baseline: CarePlan,
    row_builder: Any,
) -> None:
    """Append provenance rows for patient warnings, instructions, and follow-ups."""
    warning_idx = 0
    for index, warning in enumerate(plan.warnings):
        if warning.diagnostic:
            continue
        orig_warn = baseline.warnings[index] if index < len(baseline.warnings) else warning
        rows.append(
            row_builder(
                field_path=f"warnings[{index}].text",
                field_label=f"Warning {warning_idx + 1}",
                extracted_value=orig_warn.text,
                current_value=warning.text,
                source_quote=warning.source_quote,
                default_origin="extracted",
                editable_kind="text",
                telugu_key=f"warning:{warning_idx}",
                require_presence=True,
            )
        )
        warning_idx += 1

    section_specs = (
        ("stop_medicines", "Medicine to stop", "stop_medicine"),
        ("allergies", "Allergy", "allergy"),
        ("restrictions", "Restriction", "restriction"),
        ("diet", "Diet", "diet"),
        ("lifestyle_advice", "Lifestyle advice", "lifestyle_advice"),
        ("wound_care", "Wound care", "wound_care"),
        ("instructions", "Instruction", "instruction"),
        ("other_advice", "Other advice", "other_advice"),
        ("condition_on_discharge", "Condition on discharge", "condition_on_discharge"),
    )
    for collection_name, label, te_prefix in section_specs:
        items = getattr(plan, collection_name)
        orig_items = getattr(baseline, collection_name)
        for index, item in enumerate(items):
            orig_item = orig_items[index] if index < len(orig_items) else item
            rows.append(
                row_builder(
                    field_path=f"{collection_name}[{index}].text",
                    field_label=f"{label} {index + 1}",
                    extracted_value=orig_item.text,
                    current_value=item.text,
                    source_quote=item.source_quote,
                    default_origin="extracted",
                    editable_kind="text",
                    telugu_key=f"{te_prefix}:{index}",
                    require_presence=True,
                )
            )

    for index, follow_up in enumerate(plan.follow_ups):
        orig_fu = baseline.follow_ups[index] if index < len(baseline.follow_ups) else follow_up
        rows.append(
            row_builder(
                field_path=f"follow_ups[{index}].instruction",
                field_label=f"Follow-up {index + 1}",
                extracted_value=orig_fu.instruction,
                current_value=follow_up.instruction,
                source_quote=follow_up.source_quote,
                default_origin="extracted",
                editable_kind="text",
                telugu_key=f"follow_up:{index}",
                require_presence=True,
            )
        )
        if follow_up.when or orig_fu.when:
            rows.append(
                row_builder(
                    field_path=f"follow_ups[{index}].when",
                    field_label=f"Follow-up {index + 1} · Timing",
                    extracted_value=orig_fu.when,
                    current_value=follow_up.when,
                    source_quote=follow_up.source_quote,
                    default_origin="transformed",
                    editable_kind="text",
                    telugu_key=f"follow_up_when:{index}",
                )
            )


def build_plan_provenance(
    plan: CarePlan,
    source_text: str,
    *,
    summary_id: str = "",
    source_document: str = "Pasted discharge summary",
    original_plan: CarePlan | None = None,
    corrections: Mapping[str, Mapping[str, Any]] | None = None,
    timetable: list[dict[str, Any]] | None = None,
    unverified_tokens: tuple[str, ...] = (),
    telugu_translations: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Build clinician-facing traceability rows for every important care-plan instruction."""
    baseline = original_plan or plan
    segments = number_segments(source_text)
    page_markers = detect_page_markers(source_text)
    corrections_map = corrections or {}
    unverified_set = {token.casefold() for token in unverified_tokens}
    translations = telugu_translations or {}

    def row_builder(**kwargs: Any) -> dict[str, Any]:
        return _build_provenance_row(
            source_text=source_text,
            source_document=source_document,
            summary_id=summary_id,
            segments=segments,
            page_markers=page_markers,
            corrections=corrections_map,
            unverified_set=unverified_set,
            translations=translations,
            **kwargs,
        )

    rows: list[dict[str, Any]] = [
        row_builder(
            field_path="diagnosis_summary.text",
            field_label="Diagnosis summary",
            extracted_value=baseline.diagnosis_summary.text,
            current_value=plan.diagnosis_summary.text,
            source_quote=plan.diagnosis_summary.source_quote,
            default_origin="extracted",
            editable_kind="text",
            telugu_key="diagnosis_summary",
            require_presence=True,
        )
    ]
    slot_lookup = {
        index: entry.get("slots")
        for index, entry in enumerate(timetable or [])
        if isinstance(entry, dict)
    }
    _append_medication_provenance(rows, plan, baseline, slot_lookup, row_builder)
    _append_section_provenance(rows, plan, baseline, row_builder)
    return rows


_PATH_INDEX_RE = re.compile(
    r"^(?P<collection>[a-z_]+)\[(?P<index>\d+)\]\.(?P<attr>[a-z_]+)$"
)


def _validate_updated_plan(updated: CarePlan, source_text: str) -> CarePlan:
    return CarePlan.model_validate(
        updated.model_dump(exclude_unset=True),
        context={"source_text": source_text},
    )


def apply_plan_correction(
    plan: CarePlan,
    source_text: str,
    field_path: str,
    new_value: str,
    *,
    confirmed_by: str | None = None,
    confirmed_at: str | None = None,
) -> tuple[CarePlan, str]:
    """Return an updated validated CarePlan and the previous display value for `field_path`."""
    cleaned = new_value.strip()
    if field_path == "diagnosis_summary.text":
        if not cleaned:
            raise ValueError("Diagnosis summary cannot be blank.")
        previous = plan.diagnosis_summary.text
        updated = plan.model_copy(
            update={
                "diagnosis_summary": plan.diagnosis_summary.model_copy(update={"text": cleaned})
            }
        )
        return _validate_updated_plan(updated, source_text), previous

    match = _PATH_INDEX_RE.fullmatch(field_path)
    if match is None:
        raise ValueError(f"Unsupported correction field path: {field_path}")

    collection_name = match.group("collection")
    index = int(match.group("index"))
    attr = match.group("attr")

    if collection_name == "medications":
        if index < 0 or index >= len(plan.medications):
            raise ValueError(f"Medication index out of range: {index}")
        meds = list(plan.medications)
        target = meds[index]
        if attr == "dose":
            previous = target.dose or ""
            updated_med = target.model_copy(update={"dose": cleaned or None})
        elif attr == "route":
            previous = target.route or ""
            updated_med = target.model_copy(update={"route": cleaned or None})
        elif attr == "frequency":
            previous = target.frequency or ""
            is_prn = is_as_needed_frequency(cleaned)
            explicit_times = [] if is_prn else list(extract_explicit_clock_times(cleaned))
            freq_update: dict[str, Any] = {
                "frequency": cleaned or None,
                "explicit_times": explicit_times,
            }
            if is_prn:
                freq_update["confirmed_times"] = []
                freq_update["confirmed_times_by"] = None
                freq_update["confirmed_times_at"] = None
            updated_med = target.model_copy(update=freq_update)
        elif attr == "confirmed_times":
            previous = ", ".join(target.confirmed_times)
            if is_as_needed_frequency(target.frequency):
                raise ValueError(
                    "SOS / PRN / as-needed medicines cannot have clinician-confirmed "
                    "fixed clock times."
                )
            confirmed_times = list(parse_confirmed_clock_times(cleaned))
            updated_med = target.model_copy(
                update={
                    "confirmed_times": confirmed_times,
                    "confirmed_times_by": confirmed_by if confirmed_times else None,
                    "confirmed_times_at": confirmed_at if confirmed_times else None,
                }
            )
        elif attr == "duration":
            previous = target.duration_text or (
                f"{target.duration_days} days" if target.duration_days is not None else ""
            )
            day_match = re.fullmatch(r"(?:for\s+)?(\d+)\s+days?", cleaned, re.IGNORECASE)
            duration_days = int(day_match.group(1)) if day_match else None
            updated_med = target.model_copy(
                update={
                    "duration_text": cleaned or None,
                    "duration_days": duration_days,
                }
            )
        elif attr == "with_food":
            previous = (
                "true"
                if target.with_food is True
                else "false"
                if target.with_food is False
                else "unknown"
            )
            lowered = cleaned.casefold()
            with_food = (
                True
                if lowered in {"true", "yes", "with food"}
                else False
                if lowered in {"false", "no", "without food"}
                else None
            )
            updated_med = target.model_copy(update={"with_food": with_food})
        else:
            raise ValueError(f"Unsupported medication correction attribute: {attr}")
        meds[index] = updated_med
        updated = plan.model_copy(update={"medications": meds})
        return _validate_updated_plan(updated, source_text), previous

    if collection_name == "follow_ups":
        if index < 0 or index >= len(plan.follow_ups):
            raise ValueError(f"Follow-up index out of range: {index}")
        items = list(plan.follow_ups)
        target_fu = items[index]
        if attr == "instruction":
            if not cleaned:
                raise ValueError("Follow-up instruction cannot be blank.")
            previous = target_fu.instruction
            items[index] = target_fu.model_copy(update={"instruction": cleaned})
        elif attr == "when":
            previous = target_fu.when or ""
            items[index] = target_fu.model_copy(update={"when": cleaned or None})
        else:
            raise ValueError(f"Unsupported follow-up attribute: {attr}")
        updated = plan.model_copy(update={"follow_ups": items})
        return _validate_updated_plan(updated, source_text), previous

    if collection_name in {
        "warnings",
        "stop_medicines",
        "allergies",
        "restrictions",
        "diet",
        "lifestyle_advice",
        "wound_care",
        "instructions",
        "other_advice",
        "condition_on_discharge",
    } and attr == "text":
        collection = list(getattr(plan, collection_name))
        if index < 0 or index >= len(collection):
            raise ValueError(f"{collection_name} index out of range: {index}")
        if not cleaned:
            raise ValueError(f"{collection_name} item text cannot be blank.")
        target_item = collection[index]
        previous = target_item.text
        collection[index] = target_item.model_copy(update={"text": cleaned})
        updated = plan.model_copy(update={collection_name: collection})
        return _validate_updated_plan(updated, source_text), previous

    raise ValueError(f"Unsupported correction field path: {field_path}")
