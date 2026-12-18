# MedPlan (`medplain`)

**MedPlan** is a bilingual (English + Telugu) hospital discharge-summary processing and patient-care application developed for **Zenith 2K26 — Healthcare Challenge HC-02 ("Discharge Summary to Patient-Understandable Care Plan")**.

It converts clinical discharge summaries into structured, plain-language patient care plans grounded in verbatim source quotes, checks rendered English and Telugu plans for faithfulness (never adding, dropping, or inventing medical instructions), computes transparent linguistic readability assessments, enforces clinician review/correction/revocation gates, and delivers approved plans, medication timetables, single-page fridge sheets, voice playback, and opt-in local reminders in an Expo React Native patient app.

> **Clinician-assisting prototype notice:** MedPlan is positioned strictly as a clinician-assisting workflow with human-in-the-loop review and safety escalation, built for synthetic/authorised test data. It is not clinically validated or certified as a medical device.

---

## Table of Contents

- [HC-02 Problem Statement & Solution](#hc-02-problem-statement--solution)
- [Features (Clinician & Patient)](#features-clinician--patient)
- [System Architecture](#system-architecture)
- [Technology Stack](#technology-stack)
- [Repository & Submission ZIP Structure](#repository--submission-zip-structure)
- [Fresh-Clone Setup (Windows PowerShell)](#fresh-clone-setup-windows-powershell)
- [Backend & Patient-App Startup](#backend--patient-app-startup)
- [Environment Configuration & Local Storage](#environment-configuration--local-storage)
- [End-to-End Demo Workflow](#end-to-end-demo-workflow)
- [HTTP API Documentation](#http-api-documentation)
- [Medication Timing & Notification Safeguards](#medication-timing--notification-safeguards)
- [English & Telugu Translation, Faithfulness & Provenance](#english--telugu-translation-faithfulness--provenance)
- [Readability Assessment & Fridge Sheet PDF](#readability-assessment--fridge-sheet-pdf)
- [Verification Commands & Observed Results](#verification-commands--observed-results)
- [Known Limitations & Security Boundaries](#known-limitations--security-boundaries)
- [Team Contributions, AI Tools & Licences](#team-contributions-ai-tools--licences)

---

## HC-02 Problem Statement & Solution

Hospital discharge summaries frequently use terse clinical shorthand (`OD`, `BD`, `TDS`, `SOS`, `x 1/12`, `½-0-½`), brand-embedded strengths, hospital-only inpatient drugs (`used_at_discharge = no`), and compact dosage tables that patients and caregivers struggle to interpret safely across language barriers. Generic summarisation carries unacceptable clinical safety risks: fabricated clock times, altered doses, dropped `STOP` warnings, or mistranslated numbers.

**How MedPlan addresses HC-02:**
1. **Grounded schema extraction (`CarePlan`):** Every clinical item (`diagnosis_summary`, `medications`, `warnings`, `stop_medicines`, `follow_ups`, `diet`, `lifestyle_advice`, `instructions`, `wound_care`, `other_advice`, `allergies`, `restrictions`, `condition_on_discharge`) requires a verbatim `source_quote` substring checked by Pydantic validation.
2. **Deterministic + guarded multilingual pipeline:** Deterministic English/Telugu rendering (`render_english.py`, `render_telugu.py`) pairs with validated batch Telugu translation (`translate_te.py`) that retains medicine names in Latin script and numbers/dates in Western digits.
3. **Human-in-the-loop gate & traceability:** Automated faithfulness (`check.py`) and readability (`readability.py`) checks run before release. Flagged outputs stay withheld until a signed-in clinician inspects source provenance (`provenance.py`), records logged edits or confirmed clock times (`/correct`), and signs off (`/review`).
4. **Patient-facing delivery (`patient-app/`):** Provides the patient-safe structured care plan, conservative non-inferred medication timetable, single-page Telugu + English PDF fridge sheet, OS text-to-speech playback, and opt-in local notifications.

---

## Features (Clinician & Patient)

### Clinician Web Dashboard (`src/medplain/web.py`)
- Session-cookie and CSRF-protected clinician login/logout (`/clinician/login`, `/clinician/logout`).
- Paste or `.txt` discharge summary upload (`/run`).
- English & Telugu faithfulness verification highlighting untraceable tokens and unused safety lines.
- Separate English (Flesch-Kincaid Grade) and Telugu (akshara & sentence length) readability panels with explicit non-clinical-accuracy disclaimer.
- Source-to-output provenance panel linking fields to source sections, explicit page numbers (when present in text), segment IDs, and verbatim quotes.
- Logged clinician corrections (`/correct`) preserving original extracted values alongside session audit history, including dedicated `confirmed_times` entry/clearing (blocked for `SOS`/`PRN` medicines).
- Clinician sign-off gate (`/review`) and patient account creation (`/assign`) with navigation-only post-assignment links (**Back to Dashboard** and **View Assigned Patients**).
- Active assigned-patient management supporting Hold/Revoke (`/patients/{id}/revoke`), Restore (`/patients/{id}/restore`), and non-restorable soft-delete with preserved JSONL audit history (`/patients/{id}/delete`).

### Patient App (`patient-app/`)
- Explicit `"Demo Mode — Select a Synthetic Patient"` account selector supporting bundled offline accounts (**Patient A · తెలుగు**, **Patient B · English**) and live FastAPI server accounts via `GET /api/patients`.
- Per-session patient isolation with localized header logout (`Log out` / `లాగ్ అవుట్`) returning to `/login` and cancelling active reminders (no in-session account switching control).
- Held/revoked safety screen translating internal review flags into patient-friendly copy without exposing restricted plan content.
- Bilingual English/Telugu structured **Plan** view supporting both structured `carePlan` payloads and narrative-only fallback bundles, with mismatch-safe Telugu alignment (`planSections.ts`).
- Conservative **Timetable** view separating source-explicit clock times and clinician-confirmed reminder times from unscheduled `OD`/`BD`/`TDS` frequencies, `SOS`/`PRN` as-needed medicines, and unmapped intervals.
- **Fridge sheet** tab opening server-generated base64 PDFs or the bundled Patient B PDF asset (`assets/fridge-sheets/patient-b.pdf`).
- **Voice** tab (`expo-speech`) with clean paragraph normalization and automatic `Speech.stop()` on patient change, language switch, or screen unmount.
- Opt-in **Local Medication Notifications** (`expo-notifications`) strictly gated on verified plans and explicit or clinician-confirmed `HH:MM` clock times.

---

## System Architecture

```mermaid
flowchart LR
    C[Clinician Browser] -->|/run, /correct, /review, /assign, /patients/*| W[FastAPI Web Interface\nweb.py + Jinja2]
    W --> P[Core Logic\nplanner, timing, check, render,\nreadability, provenance, fridge_sheet]
    P <-->|OpenAI SDK / HTTPX| AI[External LLMs\nGemini -> Groq / Ollama fallback]
    W <--> PS[JSONL Persistence\npatient_store.py & review.py]
    PS -->|.cache/*.jsonl, reviews.jsonl| FS[(Local Disk)]
    P -->|ReportLab + uharfbuzz + Noto Telugu| PDF[Fridge Sheet PDF]
    W -->|GET /api/patients & POST /api/plan| API[Patient JSON API]
    API -->|carePlan, english, telugu, timetable, pdf| APP[Expo Patient App\nSessionContext + Screens]
    APP --> NOTIF[notificationPlanner.ts\n-> Expo Local Triggers]
```

See [ARCHITECTURE.md](ARCHITECTURE.md) for detailed layer separation (`Interface`, `Core Logic`, `Data + AI`, `Tests`), pipeline diagrams, review/soft-delete lifecycles, and JSONL trade-off notes.

---

## Technology Stack

| Layer | Technologies Used (Verified in `pyproject.toml`, `.venv`, `patient-app/package.json`) |
| --- | --- |
| **Backend Web & CLI** | Python >=3.11, FastAPI (`0.168.2`), Starlette (`1.10.0`), Uvicorn (`0.58.0`), Jinja2 (`3.1.6`), `python-multipart`, `itsdangerous` (`2.2.0`) |
| **Validation & Extraction** | Pydantic v2 (`2.14.4`), `openai` Python SDK (`2.54.0`), `httpx` (`0.29.0`), `python-dotenv` (`1.2.4`) |
| **PDF & Script Shaping** | ReportLab (`4.5.1`), `uharfbuzz` (`0.57.0`), Pillow (`13.0.0`), bundled **Noto Sans Telugu** (SIL OFL 1.1) |
| **Local Persistence** | JSONL files guarded with `threading.RLock` and temp-file replacement (`.cache/patient-accounts.jsonl`, `.cache/review-pending.jsonl`, `reviews.jsonl`) |
| **Patient App** | React (`19.3.0`), React Native (`0.88.2`), Expo (`~58.1.3`), Expo Router (`~58.1.0`), TypeScript (`~6.0.3`), `@react-native-async-storage/async-storage` (`2.2.0`), `expo-speech` (`~58.0.4`), `expo-file-system` (`~58.0.18`), `expo-notifications` (`58.1.12`), `expo-constants` |
| **Testing & Linting** | `pytest` (`9.2.0`), `ruff` (`0.17.7`), Node test runner (`node --test`), `tsc --noEmit`, `npx expo lint` (ESLint `9.39.5` + `eslint-config-expo`) |

---

## Repository & Submission ZIP Structure

### Git Repository Layout (Running from Fresh Clone)
```text
Medplan/
├── pyproject.toml                # Backend package metadata, [dev]/[web] extras, pytest & ruff config
├── .env.example                  # Backend & LLM provider config template (no real secrets)
├── .gitignore                    # Ignores secrets, .venv, .cache, node_modules, .expo, build outputs; keeps submission/
├── run_web.cmd                   # Windows PowerShell helper to start FastAPI on 0.0.0.0:8000
├── ARCHITECTURE.md               # Responsibility map, pipeline diagrams & trade-offs
├── CONTRIBUTING.md               # Safety invariants, layer guidelines & verification checklist
├── THIRD_PARTY_NOTICES.md        # Originality, AI coding-assistant disclosures & package licences
├── submission/
│   └── H2_predictions.jsonl      # Preserved 300-line HC-02 JSONL deliverable from team commit ae95dd0
├── src/medplain/
│   ├── web.py                    # FastAPI app, CSRF/session auth, HTML routes, /api/plan, /api/patients
│   ├── planner.py                # Source segmentation, deterministic parsing, LLM extraction & glossary merge
│   ├── schema.py                 # Pydantic CarePlan & Medication models (with source_quote & confirmed_times validation)
│   ├── timing.py                 # Explicit clock parser, confirmed_times parser, date windows, carePlan serialization
│   ├── check.py & safety.py      # Numeric/measure/date/safety-sentence faithfulness checks
│   ├── provenance.py             # Source section/page/quote mapping & clinician correction application
│   ├── readability.py            # Separate EN (Flesch-Kincaid Grade) & TE (akshara/sentence) readability scoring
│   ├── translate_te.py           # Batched Telugu translation with digit/unit/Latin-drug verification guards
│   ├── render_english.py, render_telugu.py, render_utils.py, telugu_terms.py
│   ├── fridge_sheet.py           # Timetable builder & ReportLab + HarfBuzz single-page bilingual PDF generator
│   ├── patient_store.py          # JSONL account repository, release-gate serialization, revoke/restore/soft-delete
│   ├── review.py                 # Pending flags & clinician approval logs
│   ├── model.py                  # Gemini / Groq / Ollama OpenAI-compatible router, retry & cache
│   ├── submit.py                 # HC-02 prediction export builder & schema validator
│   ├── organizer_data.py, paths.py, cli.py, __main__.py
│   ├── templates/                # index.html, clinician_login.html
│   └── static/                   # medplain.css, medplain.js, Noto Sans Telugu fonts + OFL.txt
├── tests/                        # 341 backend pytest tests & synthetic fixtures
└── patient-app/
    ├── package.json, package-lock.json, app.json, .env.example, LICENSE
    ├── assets/fridge-sheets/patient-b.pdf
    ├── scripts/generate_demo_data.py
    ├── src/
    │   ├── accountNavigation.ts, carePlanBundle.ts, planSections.ts, demoAccounts.ts
    │   ├── fridgeSheetPdf.ts, timetableClassification.ts, speechText.ts, patientCopy.ts, theme.ts
    │   ├── notificationPlanner.ts, notificationService.ts
    │   ├── hooks/ (planLanguage.ts, useCurrentPatientBundle.ts)
    │   ├── state/SessionContext.tsx
    │   ├── components/PatientScreen.tsx
    │   └── app/ (+html.tsx, +not-found.tsx, _layout.tsx, index.tsx, login.tsx, (tabs)/*)
    └── tests/                    # 39 pure TypeScript unit tests run via node --test
```

### Target Zenith 2K26 Archive Structure (`ZE26H18_HC-02.zip`)
When packaging for Zenith 2K26 from a fresh GitHub clone, the ZIP archive places:
- `README.md` and `.gitignore` at the **ZIP root**
- `submission/H2_predictions.jsonl` at the **ZIP root** (explicitly required by HC-02; `300` UTF-8 JSONL lines matching the HC-02 `test` output schema)
- `FULL_CODE/` containing the full repository source (`src/`, `tests/`, `patient-app/`, `pyproject.toml`, `.env.example`, `run_web.cmd`, `ARCHITECTURE.md`, `CONTRIBUTING.md`, `THIRD_PARTY_NOTICES.md`) so commands work directly after changing into `FULL_CODE/` (`Set-Location FULL_CODE`). All secrets, `.venv/`, `node_modules/`, `.expo/`, `.cache/`, runtime `.jsonl` logs, and `.git/` are excluded.

---

## Fresh-Clone Setup (Windows PowerShell)

### Prerequisites
- **Python 3.11+** (`python --version`)
- **Node.js 20+ and npm** (verified on Node `v24.15.0`)
- Optional LLM credentials in `.env` (`GEMINI_API_KEY` and/or `GROQ_API_KEY`, or local Ollama on `http://localhost:11434/v1`) for live extraction/translation; deterministic unit tests, web tests, and bundled demo accounts work offline without an API key.

### 1. Backend Installation
```powershell
git clone <repository-url>
Set-Location Medplan

py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev,web]"

Copy-Item .env.example .env
```
*(If running from an extracted `ZE26H18_HC-02.zip`, first `Set-Location FULL_CODE` before running the setup steps above.)*

### 2. Patient App Installation
```powershell
Set-Location patient-app
npm ci
Copy-Item .env.example .env
```

---

## Backend & Patient-App Startup

### Start the Clinician Dashboard & Patient API
From repository root (or `FULL_CODE/`):
```powershell
.\.venv\Scripts\python.exe -m uvicorn medplain.web:app --host 0.0.0.0 --port 8000
# Or run helper: .\run_web.cmd
```
Open `http://127.0.0.1:8000` in your browser (redirects unauthenticated sessions to `/clinician/login`). Default demo login credentials in `.env.example`: `clinician` / `medplain-demo`.

### Start the Expo Patient App
```powershell
Set-Location patient-app
# To sync live accounts from a phone on the same Wi-Fi, set in patient-app/.env:
# EXPO_PUBLIC_MEDPLAIN_API_URL=http://<YOUR_LAPTOP_LAN_IP>:8000
# Or for same-laptop browser testing:
# EXPO_PUBLIC_MEDPLAIN_API_URL=http://127.0.0.1:8000
npx expo start
# Or for web preview:
npx expo start --web
```
Leave `EXPO_PUBLIC_MEDPLAIN_API_URL` unset in `patient-app/.env` to use offline bundled demo plans (`Patient A · తెలుగు`, `Patient B · English`).

### CLI Commands (Optional)
```powershell
.\.venv\Scripts\python.exe -m medplain run tests\fixtures\discharge_001.txt --lang te --translate --fridge output\fridge.pdf
.\.venv\Scripts\python.exe -m medplain review --id H2S-EXAMPLE --reviewer "Dr. Name" --note "Verified against summary."
```
*(Prediction generation/checking via `medplain submit --split dev/test` requires setting `H2_DATA_DIR` to the externally distributed organiser pack containing `data/test_ids.csv` and `data/drug_reference.csv`, which is not bundled in this repository.)*

---

## Environment Configuration & Local Storage

### Environment Variables
Inspect [`.env.example`](.env.example) and [`patient-app/.env.example`](patient-app/.env.example):

| Variable | Component | Purpose |
| --- | --- | --- |
| `LLM_PROVIDER_ORDER` | Backend | Provider failover sequence (default `gemini,groq`) |
| `GEMINI_API_KEY` / `GEMINI_API_KEYS` | Backend | Google Gemini OpenAI-compatible key(s) |
| `GEMINI_BASE_URL`, `GEMINI_MODEL`, `GEMINI_TRANSLATE_MODEL` | Backend | Gemini endpoint (`generativelanguage.googleapis.com`) & models (`gemini-3.5-flash` / `gemini-3.5-flash-lite`) |
| `GROQ_API_KEY`, `GROQ_BASE_URL`, `GROQ_MODEL`, `GROQ_TRANSLATE_MODEL` | Backend | Groq fallback endpoint (`api.groq.com`) & models (`openai/gpt-oss-120b` / `openai/gpt-oss-20b`) |
| `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` | Backend CLI/Direct | Optional local OpenAI-compatible / Ollama endpoint (`http://localhost:11434/v1`) |
| `MEDPLAIN_CLINICIAN_USER`, `MEDPLAIN_CLINICIAN_PASSWORD` | Web UI | Clinician dashboard credentials (override before shared demos) |
| `MEDPLAIN_SESSION_SECRET` | Web UI | Session signing secret for `SessionMiddleware` |
| `H2_DATA_DIR` | Submission CLI | External path to organiser pack (`data/`) if running `submit` |
| `EXPO_PUBLIC_MEDPLAIN_API_URL` | Patient App | Optional FastAPI base URL for syncing assigned accounts |

### Local Storage Locations (Git-Ignored)
- `.cache/patient-accounts.jsonl` — Clinician-assigned accounts, `plan_json`, `original_plan_json`, `correction_history`, revocation flags, and soft-delete tombstones.
- `.cache/review-pending.jsonl` & `reviews.jsonl` — Pending flags and named clinician review sign-offs.
- `.cache/gemini/` & `.cache/translate/` — Disk response caches for LLM calls.
- Device `AsyncStorage` — Per-patient selected language, reminder opt-in flag, and active trigger metadata (`@patient-app/notifications:opt-in:*`).

---

## End-to-End Demo Workflow

1. **Clinician sign-in:** Open `http://127.0.0.1:8000` -> log in with clinician credentials at `/clinician/login`.
2. **Generate & verify (`POST /run`):** Paste or upload a `.txt` discharge summary. Backend extracts structured fields (`CarePlan`), translates into Telugu, renders English/Telugu plans, runs `check_faithfulness`, computes EN/TE readability scores, builds source provenance rows, and holds unverified runs behind `/review`.
3. **Clinician provenance inspection & edits (`POST /correct`):** Clinician reviews section/page/quote evidence, optionally fixes values, or enters explicit clock times on non-`SOS`/`PRN` medications (`confirmed_times`), logging the clinician/timestamp/note while keeping original extracted values and `explicit_times` intact.
4. **Release sign-off (`POST /review`) & account assignment (`POST /assign`):** Clinician clears held plans with a named review note, assigns the plan to a demo patient name, and uses the navigation-only **Back to Dashboard** (`GET /`) or **View Assigned Patients** (`#assigned-accounts`) links. Clinicians can later Hold/Revoke, Restore, or Soft-Delete any assigned server account.
5. **Patient experience (`patient-app/`):** Patient chooses an account from **`Demo Mode — Select a Synthetic Patient`** (`/login`), views English or Telugu Care Plan sections, inspects conservative Timetable groups, opens the single-page Fridge Sheet PDF, listens via Voice playback, or opts into local clock reminders where supported. Selecting **Log out** (`లాగ్ అవుట్`) clears scheduled triggers and returns to `/login`.

---

## HTTP API Documentation

| Endpoint | Auth & CSRF | Request / Response Behavior |
| --- | --- | --- |
| `GET /` | Session cookie | Clinician dashboard HTML; redirects unauthenticated visitors to `/clinician/login` (`303`) |
| `GET` / `POST /clinician/login` | Env credentials | Sign-in form and cookie establishment (`itsdangerous` via Starlette `SessionMiddleware`) |
| `POST /clinician/logout` | Session + CSRF | Clears clinician session |
| `POST /run` | Session + CSRF | Executes extraction, translation, faithfulness, readability, and provenance |
| `POST /correct` | Session + CSRF | Applies correction (`text`, `bool_food`, or `confirmed_times`), logs history, revalidates faithfulness/approval, updates assigned record |
| `POST /review` | Session + CSRF | Records clinician approval in `reviews.jsonl` and generates fridge sheet PDF |
| `POST /assign` | Session + CSRF | Appends new `patient-created-<uuid>` record to `.cache/patient-accounts.jsonl` |
| `POST /patients/{id}/revoke` | Session + CSRF | Marks server account `revoked=True`; immediately withholds content on `/api/patients` |
| `POST /patients/{id}/restore` | Session + CSRF | Clears revocation (returns `409 Conflict` for soft-deleted accounts) |
| `POST /patients/{id}/delete` | Session + CSRF | Soft-deletes non-bundled account (keeps JSONL history, excludes from UI & `/api/patients`) |
| `GET /api/patients` | Unauthenticated *(local demo)* | Returns `{"patients": [...]}` with `generation.status === "ready"` (delivering `carePlan`, `english`, `telugu`, `timetable`, `pdf`) or `status === "failed"` with no clinical content when held/revoked |
| `POST /api/plan` | Unauthenticated *(local demo)* | Runs pipeline and returns `carePlan` & artifacts only when `faithfulness_status === "verified"`; returns `flagged` without `carePlan` or prose otherwise |

---

## Medication Timing & Notification Safeguards

1. **No clock inference from frequencies:** `timing.py` classifies `OD`, `BD`, `TDS`, and `"daily"` without source clock times as `timing_source = "inferred"`. `timetableClassification.ts` displays these under **"Daily frequency (time of day not specified)"** without inventing clock times or fixed slots.
2. **Source vs clinician-confirmed separation:** Source-written times (`"at 8:00 AM"`, `"20:00"`) remain strictly in `explicit_times` (`timing_source = "explicit_clock"`). Optional clinician-entered times (`"08:00, 20:00"` via provenance edits) are stored separately in `confirmed_times` alongside `confirmed_times_by` and `confirmed_times_at` (`timing_source = "clinician_confirmed"`), preserving original `source_quote`, `frequency`, and `explicit_times`.
3. **Mandatory `SOS` / `PRN` exclusion:** Any `"SOS"`, `"PRN"`, or `"as needed"` medication stays in a distinct **As-needed medicines** section, rejects `confirmed_times` at Pydantic schema validation and `/correct` (`HTTP 400`), clears timing fields automatically if frequency is edited to `SOS`/`PRN`, and never schedules recurring reminders.
4. **Opt-in, private, local-timezone reminders (`notificationPlanner.ts`):**
   - Schedules only when plan is verified/released, device supports local notifications, OS permission is granted, patient explicitly opts in, and medicine has verified `explicit_clock` or `clinician_confirmed` `HH:MM` triggers within its active date window.
   - Lock-screen copy stays generic (no drug or diagnosis names).
   - Uses local device calendar time and embeds `getLocalTimezoneKey(now)` in the notification signature while re-reconciling on `AppState` `'active'` transitions — never converts schedule hours to UTC or hardcodes IST.
   - Cancels device triggers on opt-out, permission denial, account removal, plan hold/revocation, deletion, or Logout.

---

## English & Telugu Translation, Faithfulness & Provenance

- **Latin drug & Western digit guardrails (`translate_te.py`, `render_telugu.py`):** Prompt instructions and automated validators verify Telugu outputs preserve Latin-script medication names, Western digits, units, and canonical dates. Failed or unverified Telugu items fall back conservatively to verbatim quotes and flag for review rather than fabricating translations.
- **Structured Telugu alignment (`planSections.ts`):** Pairs structured `carePlan` entries with rendered Telugu sections by count/heading and explicitly aborts translation pairing on mismatched counts or ambiguous fallback lines rather than shifting a wrong Telugu instruction onto the wrong medicine or section.
- **Faithfulness (`check.py`):** Checks rendered numbers, dates, unit conversions (`1 g = 1000 mg`), frequency terms, food cues, safety sentences (`safety.py`), and unused instruction coverage.
- **Provenance (`provenance.py`):** Links fields to source section headings, optional page markers (`Page N` / `\f`), segment IDs, verbatim quotes, original extracted values, and clinician audit timestamps (`"missing_evidence"` if untraceable — never fabricated).

---

## Readability Assessment & Fridge Sheet PDF

- **Readability (`readability.py` & `submit.py`):**
  - English output uses Flesch-Kincaid Grade Level alongside flags for long sentences, clinical jargon (`anticoagulant`, `hyperglycemia`, etc.), and unexpanded abbreviations (`OD`, `BD`, `PRN`, etc.).
  - Telugu readability intentionally avoids applying English syllable heuristics to Telugu script; instead it measures sentence length, Telugu akshara-cluster word complexity (`_TELUGU_AKSHARA`), formal literary words (`ఔషధం`, `సేవించండి`, etc.), clinical abbreviations, and untranslated English instruction cues. Both include an explicit linguistic readability disclaimer stating they do not measure clinical accuracy.
- **One-page Fridge Sheet (`fridge_sheet.py` & `fridge-sheet.tsx`):**
  - Uses ReportLab + `uharfbuzz` + bundled **Noto Sans Telugu** to generate a single-page A4 bilingual printable PDF with medicines, doses, stop-medicines, warnings, and follow-ups (only released once verified or clinician-approved).
  - Patient app renders server base64 PDFs via `expo-file-system` / Web Blob download and bundled [patient-b.pdf](patient-app/assets/fridge-sheets/patient-b.pdf) via Expo asset resolution (`fridgeSheetPdf.ts`).

---

## Verification Commands & Observed Results

The full verification suite was executed cleanly against the repository:

| Check | Exact Command | Observed Result |
| --- | --- | --- |
| **Backend tests** | `.\.venv\Scripts\python.exe -m pytest -q` | **341 passed, 0 failed** (1 httpx/starlette deprecation warning) |
| **Backend linter** | `.\.venv\Scripts\python.exe -m ruff check .` | **All checks passed!** |
| **Python packages** | `.\.venv\Scripts\python.exe -m pip check` | **No broken requirements found.** |
| **Patient app tests** | `Set-Location patient-app; node --test tests\*.test.mjs` | **39 passed, 0 failed** |
| **TypeScript check** | `Set-Location patient-app; npx tsc --noEmit` | **Passed** (exit code `0`) |
| **Expo ESLint** | `Set-Location patient-app; npx expo lint` | **Passed** (exit code `0`) |
| **Git diff hygiene** | `git diff --check` | **Passed** (verified alongside Stage B3 completion) |

**What is NOT externally scored here:** Because the organiser dataset (`data/`) and external `evaluate.py` script are not redistributed in this repository (`medplain submit --check` reports missing external `test_ids.csv` when `H2_DATA_DIR` is absent), **no external automated evaluator score is claimed** in this documentation.

---

## Known Limitations & Security Boundaries

1. **Prototype patient API boundary:** `GET /api/patients` and `POST /api/plan` are unauthenticated endpoints (`CORS` allows `*`) designed for local demo devices and trusted LAN workshops using synthetic data — do **not** expose this backend directly on the public internet without adding patient authentication/TLS and restricting origins.
2. **Clinician credentials in `.env.example`:** Demo username/password defaults (`clinician` / `medplain-demo`) must be replaced with strong secrets via `.env` for any shared environment.
3. **JSONL single-process persistence:** `.cache/patient-accounts.jsonl` and `reviews.jsonl` assume single-worker `uvicorn`; multi-worker server scaling would require migrating persistence to PostgreSQL or another ACID database.
4. **Notification runtime boundary:** `notificationPlanner.ts` scheduling and cancellation logic is verified through mocked unit tests; native Android OS notification channel alarms, lock-screen rendering, `expo-speech` audio hardware playback, and native PDF intent viewers depend on device OS permissions and Expo development builds / Android verification rather than headless Node tests.
5. **Minor demo data/fallback notes:** Pre-existing `.cache/patient-accounts.jsonl` entry `Adarsh` contains legacy citation markers (`[S8, S9]`) in its persisted diagnosis text; Patient A's bundled held fallback displays English flag text inside Telugu mode; and bottom tab labels truncate slightly below `320px` width in narrow web emulation.

---

## Team Contributions, AI Tools & Licences

- **Verified Git repository commit contributors (`git shortlog -sn HEAD`):**
  - `Adarsh-engu` — 58 commits
  - `mokshagna-ariboina` — 3 commits
  - `RajaM1234` — 1 commit
- **Pending team confirmation:** *[Team to confirm full member names, team ID mapping (`ZE26H18`), and exact per-member module ownership breakdown before final submission.]*
- **AI tools & open-source licences:** See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for full disclosures of external LLM APIs (Gemini, Groq, optional Ollama), AI coding assistants used during development/documentation (ChatGPT and Google Antigravity), bundled SIL OFL 1.1 Telugu fonts (`src/medplain/static/fonts/OFL.txt`), Expo starter scaffolding (`patient-app/LICENSE`), and installed dependency licences.
