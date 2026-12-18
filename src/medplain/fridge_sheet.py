"""Deterministic, print-ready one-page fridge sheet rendering."""

import html
import re
from datetime import date
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFError, TTFont
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from medplain import review
from medplain.check import check_faithfulness
from medplain.render_english import render_english
from medplain.schema import CarePlan, FollowUp, Medication
from medplain.timing import (
    classify_timing_provenance,
    extract_medication_date_window,
    medication_confirmed_times,
    medication_explicit_times,
)

_PATIENT_NAME = re.compile(r"^\s*(?:patient|name)\s*[:\-]\s*([^|\r\n]+)", re.I | re.M)
_HEADER_HOSPITAL = re.compile(r"^\s*([A-Z][A-Z0-9 &.,'/-]{2,}?)(?:\s*/|$)")
_SUMMARY_ID = re.compile(r"\bH2S-[A-Z0-9]+\b", re.I)
_VISIT_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_NUMBER = re.compile(r"\d+(?:[.,:/-]\d+)*")
_VISIT_LOCATION = re.compile(
    r"\b([A-Z][A-Za-z& /-]*(?:OPD|clinic|hospital))\b",
    re.I,
)

_FREQUENCY_MAP: tuple[tuple[re.Pattern[str], tuple[int, ...]], ...] = (
    (re.compile(r"\b(?:SOS|PRN|as\s+needed)\b", re.I), (3,)),
    (
        re.compile(r"\b(?:OD|once\s+daily|once\s+a\s+day)\b|^\s*daily\s*$", re.I),
        (0,),
    ),
    (re.compile(r"\b(?:BD|BID|twice\s+daily|twice\s+a\s+day)\b", re.I), (0, 2)),
    (
        re.compile(r"\b(?:TDS|TID|three\s+times\s+daily|three\s+times\s+a\s+day)\b", re.I),
        (0, 1, 2),
    ),
    (re.compile(r"\b(?:HS|at\s+night|every\s+night)\b", re.I), (2,)),
)
_TIMING_COLUMNS = ("Morning", "Afternoon", "Night")
_TIME_HEADINGS_TE = ("ఉదయం", "మధ్యాహ్నం", "రాత్రి")
_WARNING_TELUGU: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bchest\s+pain\b", re.I), "ఛాతీ నొప్పి"),
    (
        re.compile(r"\b(?:difficulty|trouble)\s+breathing\b|\bbreathless", re.I),
        "శ్వాస తీసుకోవడంలో ఇబ్బంది",
    ),
    (re.compile(r"\b(?:persistent\s+)?vomit(?:ing)?\b", re.I), "వాంతులు ఆగకపోవడం"),
    (
        re.compile(r"\b(?:high|elevated)\s+(?:home\s+)?blood\s+sugar\b", re.I),
        "రక్తంలో చక్కెర ఎక్కువగా ఉండడం",
    ),
    (re.compile(r"\bfever\b", re.I), "జ్వరం"),
    (re.compile(r"\bbleed(?:ing)?\b", re.I), "రక్తస్రావం"),
    (re.compile(r"\bsevere\s+headache\b|\bheadache\b", re.I), "తీవ్రమైన తలనొప్పి"),
    (re.compile(r"\bseizures?\b|\bfits\b", re.I), "మూర్ఛ"),
    (re.compile(r"\bfaint(?:ing)?\b", re.I), "మూర్ఛపోవడం"),
    (re.compile(r"\bblurr(?:ed|ing)\s+(?:of\s+)?vision\b", re.I), "చూపు మసకబారడం"),
    (re.compile(r"\bupper\s+abdom(?:en|inal)\s+pain\b", re.I), "పై కడుపులో నొప్పి"),
    (re.compile(r"\bBP\s*\d{2,3}/\d{2,3}[^.;]*", re.I), "బీపీ ఎక్కువగా ఉండడం"),
    (re.compile(r"\bnot\s+feeding\s+well\b|\bpoor\s+feeding\b", re.I), "బిడ్డ సరిగా పాలు తాగకపోవడం"),
    (re.compile(r"\bvery\s+sleepy\b|\blethargy\b", re.I), "బిడ్డ చాలా నిద్రమత్తుగా ఉండడం"),
    (re.compile(r"\byellow(?:ish)?\s+skin\b", re.I), "చర్మం పసుపుగా మారడం"),
    (re.compile(r"\blow\s+mood\b|\bhopeless(?:ness)?\b", re.I), "చాలా నిరాశగా అనిపించడం"),
    (re.compile(r"\bunable\s+to\s+sleep\b|\binsomnia\b", re.I), "నిద్ర పట్టకపోవడం"),
    (
        re.compile(r"\bthoughts?\s+of\s+harming\s+(?:self|yourself)\b", re.I),
        "మీకు హాని చేయాలనే ఆలోచనలు రావడం",
    ),
    (
        re.compile(r"\bharming\s+(?:self|yourself)\s+or\s+baby\b", re.I),
        "మీకు లేదా బిడ్డకు హాని చేయాలనే ఆలోచనలు రావడం",
    ),
    (re.compile(r"\bwound[^.;]*\bredness\b|\bredness[^.;]*\bwound\b", re.I), "గాయం ఎర్రబడడం"),
    (re.compile(r"\bswelling\b", re.I), "వాపు"),
    (re.compile(r"\bpus\b|\bdischarge\b", re.I), "చీము లేదా స్రావం"),
    (re.compile(r"\bclots?\b", re.I), "రక్తం గడ్డలు"),
    (
        re.compile(r"\bmore\s+than\s+1\s+pad\b|\bsoaking\s+more\s+than\s+1\s+pad\b", re.I),
        "ఒక గంటలో ఒకటి కంటే ఎక్కువ ప్యాడ్ తడిసేంత",
    ),
    (
        re.compile(r"\bin\s+case\s+of\s+emergency\b|\bemergency\s+contact\b", re.I),
        "అత్యవసరమైతే Casualtyని సంప్రదించండి",
    ),
)

_INK = colors.HexColor("#172033")
_MUTED = colors.HexColor("#475569")
_GRID = colors.HexColor("#94A3B8")
_PALE_BLUE = colors.HexColor("#EAF2FA")
_WARNING_BG = colors.HexColor("#FFF4E5")
_WARNING_BORDER = colors.HexColor("#B45309")
_TELUGU_FONT_PATH = Path(__file__).resolve().parent / "static" / "fonts" / "noto-sans-telugu.ttf"
_TELUGU_BOLD_FONT_PATH = (
    Path(__file__).resolve().parent / "static" / "fonts" / "noto-sans-telugu-bold.ttf"
)


@lru_cache(maxsize=1)
def _register_fonts() -> tuple[str, str]:
    for font_path in (_TELUGU_FONT_PATH, _TELUGU_BOLD_FONT_PATH):
        if not font_path.is_file():
            raise RuntimeError(f"The bundled Telugu font is missing: {font_path}")

    regular_name = "MedplainTelugu"
    bold_name = "MedplainTeluguBold"
    try:
        if regular_name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(
                TTFont(regular_name, str(_TELUGU_FONT_PATH), shapable=True)
            )
        if bold_name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(
                TTFont(bold_name, str(_TELUGU_BOLD_FONT_PATH), shapable=True)
            )
    except (OSError, TTFError, ValueError) as error:
        raise RuntimeError(
            "The bundled Telugu font could not be loaded: "
            f"{_TELUGU_FONT_PATH} or {_TELUGU_BOLD_FONT_PATH}"
        ) from error

    pdfmetrics.registerFontFamily(
        regular_name,
        normal=regular_name,
        bold=bold_name,
        italic=regular_name,
        boldItalic=bold_name,
    )
    return regular_name, bold_name


def summary_id_from_text(source_text: str, fallback: str = "pasted-summary") -> str:
    """Return a source ID found in the summary, or a stable caller-provided fallback."""
    match = _SUMMARY_ID.search(source_text)
    return match.group(0).upper() if match else fallback


def _patient_and_hospital(source_text: str) -> tuple[str | None, str | None]:
    name_match = _PATIENT_NAME.search(source_text)
    name = name_match.group(1).strip(" \t-") if name_match else None
    if name:
        name = re.sub(r"\s*\|\s*.*$", "", name).strip()

    first_line = next((line.strip() for line in source_text.splitlines() if line.strip()), "")
    hospital_match = _HEADER_HOSPITAL.match(first_line)
    hospital = hospital_match.group(1).strip(" /") if hospital_match else None
    if hospital and hospital.casefold() in {"diagnosis", "discharge summary", "summary"}:
        hospital = None
    return name or None, hospital or None


def _escape(value: str) -> str:
    return html.escape(value, quote=False)


def _bilingual_label(telugu: str, english: str) -> str:
    return (
        f"<font name='MedplainTeluguBold'>{_escape(telugu)}</font> / "
        f"{_escape(english)}"
    )


def _display_dose(value: str | None) -> str:
    return re.sub(r"\b1\s+tablets\b", "1 tablet", value or "", flags=re.IGNORECASE)


def _frequency_columns(frequency: str | None) -> tuple[int, ...] | None:
    if not frequency:
        return None
    return next(
        (columns for pattern, columns in _FREQUENCY_MAP if pattern.search(frequency)),
        None,
    )


def medicine_time_cells(medication: Medication) -> tuple[str, str, str, str] | None:
    """Return Morning/Afternoon/Night/As-needed cells, or None when unmapped."""
    columns = _frequency_columns(medication.frequency)
    if columns is None:
        return None
    dose = medication.dose or "—"
    cells = tuple(dose if index in columns else "" for index in range(4))
    return cells[0], cells[1], cells[2], cells[3]


def build_timetable(
    plan: CarePlan,
    *,
    source_text: str = "",
    fallback_start_date: str | None = None,
) -> list[dict[str, Any]]:
    """Return the medicine schedule with conservative timing provenance for patient clients."""
    entries = []
    for medication in plan.medications:
        cells = medicine_time_cells(medication)
        slots = (
            {
                "morning": cells[0],
                "afternoon": cells[1],
                "night": cells[2],
                "asNeeded": cells[3],
            }
            if cells is not None
            else None
        )
        duration = medication.duration_text or (
            f"{medication.duration_days} days"
            if medication.duration_days is not None
            else ""
        )
        explicit_times = medication_explicit_times(medication)
        confirmed_times = medication_confirmed_times(medication)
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
            fallback_start_date=fallback_start_date,
        )
        entries.append(
            {
                "medicine": medication.name,
                "dose": medication.dose or "",
                "frequency": medication.frequency or "",
                "duration": duration,
                "slots": slots,
                "explicitTimes": explicit_times,
                "confirmedTimes": confirmed_times,
                "confirmedTimesBy": medication.confirmed_times_by if confirmed_times else None,
                "confirmedTimesAt": medication.confirmed_times_at if confirmed_times else None,
                "timingSource": timing_source,
                "startDate": start_date,
                "endDate": end_date,
            }
        )
    return entries


def _time_phrase_te(frequency: str | None) -> str:
    columns = _frequency_columns(frequency)
    if columns == (0,):
        return "ఉదయం"
    if columns == (0, 2):
        return "ఉదయం, రాత్రి"
    if columns == (0, 1, 2):
        return "ఉదయం, మధ్యాహ్నం, రాత్రి"
    if columns == (3,):
        return "అవసరమైనప్పుడు"
    if columns == (2,):
        return "రాత్రి"
    return "వైద్యుడిని అడగండి"


def _how_to_take(medication: Medication) -> tuple[str, str]:
    source = medication.source_quote
    route = (medication.route or "").casefold()
    if route in {"po", "oral", "by mouth"}:
        english_parts = ["by mouth"]
        telugu_parts = ["నోటితో"]
    elif route in {"iv", "intravenous", "intravenously"}:
        english_parts = ["into a vein"]
        telugu_parts = ["సిరలో"]
    elif route in {"im", "intramuscular", "intramuscularly"}:
        english_parts = ["into a muscle"]
        telugu_parts = ["కండరంలో"]
    elif route in {"subcu", "subcutaneously"}:
        english_parts = ["under the skin"]
        telugu_parts = ["చర్మం కింద"]
    else:
        english_parts = []
        telugu_parts = []

    food_match = re.search(
        r"\b(?:after|before|with)\s+(?:food|meals?|dinner|breakfast|lunch)\b",
        source,
        re.I,
    )
    if food_match:
        food_phrase = food_match.group(0).casefold()
        if food_phrase.startswith("after"):
            english_parts.append("after food")
            telugu_parts.append("భోజనం తర్వాత")
        elif food_phrase.startswith("before"):
            english_parts.append("before food")
            telugu_parts.append("భోజనం ముందు")
        else:
            english_parts.append("with food")
            telugu_parts.append("భోజనంతో")
    elif medication.with_food is True:
        english_parts.append("with food")
        telugu_parts.append("భోజనంతో")
    elif medication.with_food is False:
        english_parts.append("without food")
        telugu_parts.append("భోజనం లేకుండా")

    frequency = medication.frequency
    telugu_frequency = _time_phrase_te(frequency)
    if frequency and telugu_frequency != "వైద్యుడిని అడగండి":
        english_parts.append(frequency)
        telugu_parts.append(telugu_frequency)

    if not english_parts:
        english = "Take as prescribed."
        telugu = "వైద్యుడు చెప్పినట్లు తీసుకోండి."
    else:
        english = "Take " + ", ".join(english_parts) + "."
        telugu = "మీరు " + " ".join(telugu_parts) + " తీసుకోండి."
    return english, telugu


def _medicine_row(
    medication: Medication,
    include_telugu: bool,
    styles: dict[str, ParagraphStyle],
) -> tuple[Any, ...]:
    direction_en, direction_te = _how_to_take(medication)
    name = f"<b>{_escape(medication.name)}</b>"
    details = f"{name}<br/>{_escape(direction_en)}"
    if include_telugu:
        details += f"<br/><font name='MedplainTelugu' size='10'>{_escape(direction_te)}</font>"
    row: list[Any] = [Paragraph(details, styles["cell"])]
    cells = medicine_time_cells(medication) or ("", "", "", "")
    row.extend(
        Paragraph(_escape(_display_dose(cell)), styles["cell_center"])
        for cell in cells[: len(_TIMING_COLUMNS)]
    )
    return tuple(row)


def _warning_translation(text: str) -> str:
    parts = [translation for pattern, translation in _WARNING_TELUGU if pattern.search(text)]
    parts = list(dict.fromkeys(parts))
    translated = ", ".join(parts) if parts else text
    for number in _NUMBER.findall(text):
        if number not in translated:
            translated += f" ({number})"
    return translated


def _follow_up_line(item: FollowUp) -> str:
    date_match = _VISIT_DATE.search(item.when or "") or _VISIT_DATE.search(item.instruction)
    visit_date = date_match.group(0) if date_match else (item.when or "Date not stated")
    location_match = None
    for part in reversed(re.split(r"\s*[-–—]\s*", item.instruction)):
        location_match = _VISIT_LOCATION.search(part)
        if location_match:
            break
    where = location_match.group(1).strip() if location_match else "where not stated"
    line = f"{visit_date} - {where}"
    if item.bring:
        line += f" - Bring: {', '.join(item.bring)}"
    return line


def _styles() -> dict[str, ParagraphStyle]:
    regular, _ = _register_fonts()
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "FridgeTitle",
            parent=base["Title"],
            fontName="Helvetica-Bold",
            fontSize=20,
            leading=23,
            textColor=_INK,
            alignment=TA_LEFT,
            spaceAfter=2,
        ),
        "subtitle": ParagraphStyle(
            "FridgeSubtitle",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=10,
            leading=12,
            textColor=_MUTED,
            spaceAfter=3,
        ),
        "heading": ParagraphStyle(
            "FridgeHeading",
            parent=base["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=12,
            leading=14,
            textColor=_INK,
            spaceBefore=5,
            spaceAfter=3,
        ),
        "cell": ParagraphStyle(
            "FridgeCell",
            parent=base["BodyText"],
            fontName="Helvetica",
            fontSize=10,
            leading=12,
            textColor=_INK,
            alignment=TA_LEFT,
            spaceAfter=0,
        ),
        "cell_center": ParagraphStyle(
            "FridgeCellCentered",
            parent=base["BodyText"],
            fontName="Helvetica",
            fontSize=10,
            leading=12,
            textColor=_INK,
            alignment=TA_CENTER,
            spaceAfter=0,
        ),
        "table_header": ParagraphStyle(
            "FridgeTableHeader",
            parent=base["BodyText"],
            fontName="Helvetica-Bold",
            fontSize=10,
            leading=12,
            textColor=_INK,
            alignment=TA_CENTER,
        ),
        "warning_title": ParagraphStyle(
            "FridgeWarningTitle",
            parent=base["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=14,
            leading=15,
            textColor=_WARNING_BORDER,
            spaceAfter=3,
        ),
        "warning": ParagraphStyle(
            "FridgeWarning",
            parent=base["BodyText"],
            fontName="Helvetica",
            fontSize=14,
            leading=15,
            textColor=_INK,
            spaceAfter=2,
        ),
        "warning_te": ParagraphStyle(
            "FridgeWarningTelugu",
            parent=base["BodyText"],
            fontName=regular,
            fontSize=14,
            leading=15,
            textColor=_INK,
            spaceAfter=3,
        ),
        "small": ParagraphStyle(
            "FridgeSmall",
            parent=base["BodyText"],
            fontName="Helvetica",
            fontSize=10,
            leading=12,
            textColor=_INK,
        ),
    }


def _make_story(
    plan: CarePlan,
    source_text: str,
    summary_id: str,
    generated_on: date,
    *,
    include_telugu: bool,
    cell_padding: float,
    review_attribution: str = "",
) -> list[Any]:
    styles = _styles()
    patient, hospital = _patient_and_hospital(source_text)
    story: list[Any] = [
        Paragraph(
            _bilingual_label("మీ రిఫ్రిజిరేటర్‌పై ఉంచండి", "Keep this on your fridge"),
            styles["title"],
        ),
        Paragraph(
            " &nbsp;·&nbsp; ".join(
                value for value in (patient, hospital) if value
            )
            or (
                "<font name='MedplainTelugu'>కుటుంబ మందుల ప్రణాళిక</font> "
                "/ Family medicine schedule"
            ),
            styles["subtitle"],
        ),
    ]
    if review_attribution:
        story.append(Paragraph(_escape(review_attribution), styles["small"]))

    story.append(
        Paragraph(_bilingual_label("మందుల సమయాలు", "Medicine schedule"), styles["heading"])
    )
    if plan.medications:
        header = [
            Paragraph(
                "<font name='MedplainTeluguBold'>మందు</font><br/>Medicine",
                styles["table_header"],
            ),
            *(
                Paragraph(
                    f"<font name='MedplainTeluguBold'>{_TIME_HEADINGS_TE[index]}</font>"
                    f"<br/>{_escape(heading)}",
                    styles["table_header"],
                )
                for index, heading in enumerate(_TIMING_COLUMNS)
            ),
        ]
        rows = [header]
        ask_doctor: list[str] = []
        as_needed: list[Medication] = []
        for medication in plan.medications:
            columns = _frequency_columns(medication.frequency)
            if columns == (3,):
                as_needed.append(medication)
            elif columns is None:
                direction_en, direction_te = _how_to_take(medication)
                frequency_text = (
                    f" Frequency as written: {_escape(medication.frequency)}."
                    if medication.frequency
                    else ""
                )
                ask_doctor.append(
                    f"<b>{_escape(medication.name)}</b> "
                    f"{_escape(_display_dose(medication.dose) or '—')} — "
                    f"{_escape(direction_en)}"
                    f"{frequency_text}"
                    + (
                        f"<br/><font name='MedplainTelugu' size='10'>"
                        f"{_escape(direction_te)}</font>"
                        if include_telugu
                        else ""
                    )
                )
            else:
                rows.append(list(_medicine_row(medication, include_telugu, styles)))
        if ask_doctor:
            for medication_details in ask_doctor:
                rows.append(
                    [
                        Paragraph(
                            "<b><font name='MedplainTeluguBold'>వైద్యుడిని అడగండి</font> "
                            "/ Ask the doctor:</b> "
                            + medication_details,
                            styles["cell"],
                        ),
                        *(
                            Paragraph("", styles["cell_center"])
                            for _ in range(len(_TIMING_COLUMNS))
                        ),
                    ]
                )
        if len(rows) > 1:
            page_width = A4[0] - 24 * mm
            medicine_width = 210
            time_width = (page_width - medicine_width) / len(_TIMING_COLUMNS)
            widths = [medicine_width] + [time_width] * len(_TIMING_COLUMNS)
            table = Table(rows, colWidths=widths, repeatRows=1, hAlign="LEFT", splitByRow=1)
            table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), _PALE_BLUE),
                        ("TEXTCOLOR", (0, 0), (-1, -1), _INK),
                        ("GRID", (0, 0), (-1, -1), 0.45, _GRID),
                        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                        ("LEFTPADDING", (0, 0), (-1, -1), cell_padding),
                        ("RIGHTPADDING", (0, 0), (-1, -1), cell_padding),
                        ("TOPPADDING", (0, 0), (-1, -1), cell_padding),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), cell_padding),
                    ]
                )
            )
            story.append(table)
        if as_needed:
            story.append(
                Paragraph(
                    _bilingual_label("అవసరమైనప్పుడు మందులు", "As-needed medicines"),
                    styles["heading"],
                )
            )
            for medication in as_needed:
                direction_en, direction_te = _how_to_take(medication)
                details = (
                    f"<b>{_escape(medication.name)}</b> "
                    f"{_escape(_display_dose(medication.dose) or '—')} — "
                    f"{_escape(direction_en)}"
                )
                if include_telugu:
                    details += (
                        f"<br/><font name='MedplainTelugu' size='10'>"
                        f"{_escape(direction_te)}</font>"
                    )
                story.append(Paragraph(details, styles["cell"]))
    else:
        story.append(
            Paragraph(
                _bilingual_label("డిశ్చార్జ్ మందులు లేవు", "No discharge medicines listed."),
                styles["small"],
            )
        )

    story.append(
        Paragraph(
            "Times are a display aid; the prescription's own wording is authoritative.",
            styles["small"],
        )
    )

    stopped = [
        re.sub(
            r"^\s*(?:[-*•]|\d+[.)])\s*",
            "",
            item.source_quote,
        ).strip()
        for item in plan.stop_medicines
        if item.text.strip()
    ]
    if stopped:
        story.extend(
            [
                Spacer(1, 3),
                Paragraph(
                    f"<b><font name='MedplainTeluguBold'>ఆపండి</font> / Stop these:</b> "
                    f"{_escape('; '.join(stopped))}",
                    styles["small"],
                ),
            ]
        )
    if plan.continue_previous_medications:
        story.append(
            Paragraph(
                "<font name='MedplainTelugu'>"
                "ఇప్పటికే వాడుతున్న మందులను మునుపటిలాగే కొనసాగించండి.</font> "
                "/ Continue the medicines you were already taking as before.",
                styles["small"],
            )
        )

    warnings = [item.text for item in plan.warnings if not item.diagnostic]
    if warnings:
        warning_rows: list[list[Any]] = [
            [
                Paragraph(
                    _bilingual_label(
                        "వెంటనే ఆసుపత్రికి వెళ్లండి",
                        "Go to hospital straight away if:",
                    ),
                    styles["warning_title"],
                )
            ]
        ]
        english_warning_text = "<br/>".join("• " + _escape(warning) for warning in warnings)
        warning_rows.append(
            [Paragraph("English: " + english_warning_text, styles["warning"])]
        )
        if include_telugu:
            telugu_warning_text = "<br/>".join(
                "• " + _escape(_warning_translation(warning)) for warning in warnings
            )
            warning_rows.append(
                [Paragraph("తెలుగు: " + telugu_warning_text, styles["warning_te"])]
            )
        warning_table = Table(
            warning_rows,
            colWidths=[A4[0] - 24 * mm],
            hAlign="LEFT",
        )
        warning_table.setStyle(
            TableStyle(
                [
                    ("BOX", (0, 0), (-1, -1), 1.3, _WARNING_BORDER),
                    ("BACKGROUND", (0, 0), (-1, -1), _WARNING_BG),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 7),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                    ("TOPPADDING", (0, 0), (-1, -1), 2),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ]
            )
        )
        story.extend([Spacer(1, 5), warning_table])

    if plan.follow_ups:
        follow_up_heading = Paragraph(
            _bilingual_label("తదుపరి సందర్శనలు", "Follow-up visits"),
            styles["heading"],
        )
        follow_up_heading.keepWithNext = 1
        story.append(follow_up_heading)
        for item in plan.follow_ups:
            story.append(Paragraph("• " + _escape(_follow_up_line(item)), styles["small"]))

    if not include_telugu:
        story.append(
            Paragraph(
                "Telugu table and warning text omitted to keep this sheet to one page.",
                styles["small"],
            )
        )

    return story


def _build_pdf(
    plan: CarePlan,
    source_text: str,
    summary_id: str,
    generated_on: date,
    *,
    include_telugu: bool,
    cell_padding: float,
    review_attribution: str = "",
) -> tuple[bytes, int]:
    story = _make_story(
        plan,
        source_text,
        summary_id,
        generated_on,
        include_telugu=include_telugu,
        cell_padding=cell_padding,
        review_attribution=review_attribution,
    )
    output = BytesIO()
    page_count = 0

    def draw_footer(canvas: Any, document: Any) -> None:
        nonlocal page_count
        page_count += 1
        canvas.saveState()
        canvas.setStrokeColor(_GRID)
        canvas.setLineWidth(0.5)
        canvas.line(12 * mm, 16 * mm, A4[0] - 12 * mm, 16 * mm)
        canvas.setFont("Helvetica", 8)
        footer = f"Source: {summary_id}  |  Generated: {generated_on.isoformat()}"
        if not include_telugu:
            footer += "  |  Telugu omitted to fit one page"
        canvas.setFillColor(_MUTED)
        canvas.drawString(12 * mm, 10 * mm, footer)
        canvas.restoreState()

    document = SimpleDocTemplate(
        output,
        pagesize=A4,
        rightMargin=12 * mm,
        leftMargin=12 * mm,
        topMargin=10 * mm,
        bottomMargin=21 * mm,
        title=f"Fridge sheet - {summary_id}",
        author="medplain",
        pageCompression=1,
    )
    document.build(story, onFirstPage=draw_footer, onLaterPages=draw_footer)
    return output.getvalue(), page_count


def build_fridge_sheet_pdf(
    plan: CarePlan,
    source_text: str,
    summary_id: str,
    *,
    generated_on: date | None = None,
    review_attribution: str = "",
    review_flags: tuple[str, ...] = (),
) -> bytes:
    """Build a single-page A4 PDF without making any model calls."""
    generated_on = generated_on or date.today()
    report = check_faithfulness(plan, render_english(plan), source_text)
    flags = tuple(dict.fromkeys((*review.report_flags(report), *review_flags)))
    record = review.authorize_export(
        summary_id,
        flags,
        review_path=review.REVIEW_LOG_PATH,
        pending_path=review.PENDING_REVIEW_PATH,
    )
    notice = review_attribution or review.review_attribution(record)
    for include_telugu, padding in ((True, 2.0), (True, 0.7), (False, 0.7)):
        pdf, page_count = _build_pdf(
            plan,
            source_text,
            summary_id,
            generated_on,
            include_telugu=include_telugu,
            cell_padding=padding,
            review_attribution=notice,
        )
        if page_count == 1:
            return pdf
    raise ValueError(
        "Fridge sheet content cannot fit on one A4 page at the required minimum font sizes."
    )
