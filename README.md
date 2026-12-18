# MedPlan (`medplain`)

**MedPlan** is a bilingual (English + Telugu) hospital discharge-summary processing and patient-care application built for **Zenith 2K26 — Healthcare Challenge HC-02**.

It extracts structured clinical instructions from free-text hospital discharge summaries, ties every clinical fact to a verbatim quote in the original summary, validates patient-facing renders for faithfulness, computes transparent linguistic readability scores, enforces a clinician review and revocation safety gate, and delivers approved plans, printable fridge sheets, voice playback, medication timetables, and conservative opt-in reminders in an Expo React Native patient app.

> **Prototype notice:** MedPlan is a hackathon prototype designed for synthetic or properly authorized test summaries. It is not clinically validated or certified as a medical device, and must not replace professional clinical judgment.

---

## Table of Contents

- [Problem Statement & Who It Serves](#problem-statement--who-it-serves)
- [Features](#features)
- [System Architecture Overview](#system-architecture-overview)
- [Technology Stack](#technology-stack)
- [Repository Layout & Module Responsibilities](#repository-layout--module-responsibilities)
- [End-to-End Data Flow](#end-to-end-data-flow)
- [HTTP API Endpoints](#http-api-endpoints)
- [Fresh-Clone Setup (Windows PowerShell)](#fresh-clone-setup-windows-powershell)
- [Environment Configuration](#environment-configuration)
- [Data Storage Locations](#data-storage-locations)
- [Running the Applications & CLI](#running-the-applications--cli)
- [Testing & Code Quality Commands](#testing--code-quality-commands)
- [Clinical Safety, Traceability, Readability & Notifications](#clinical-safety-traceability-readability--notifications)
- [Security Boundaries & Known Limitations](#security-boundaries--known-limitations)
- [Team Contributions & Originality](#team-contributions--originality)
- [Further Documentation](#further-documentation)

---

## Problem Statement & Who It Serves

Hospital discharge summaries are often dense, abbreviation-heavy documents (for example `OD`, `BD`, `TDS`, `SOS`) that patients and caregivers struggle to understand—especially across language barriers such as English and Telugu. Plain LLM summarization introduces hallucination risk (invented doses, guessed clock times, dropped stop-medicine warnings).

**MedPlan solves this by:**
1. Grounding every extracted instruction in the original discharge text (`CarePlan` + `source_quote`).
2. Running deterministic and automated faithfulness verification before release.
3. Holding unverified or flagged plans behind a clinician review, edit, and revocation gate.
4. Delivering clear English and Telugu plans, conservative medication timetables, Telugu-capable printable PDF fridge sheets, speech playback, and opt-in local phone reminders.

**Intended users:**
- **Clinicians / Discharge Reviewers:** Upload summaries in the browser dashboard, inspect source provenance and readability warnings, apply logged corrections, approve flagged plans, or assign/revoke patient accounts.
- **Patients & Caregivers:** Open the mobile/web patient app to view released English/Telugu instructions, a non-inferred medication timetable, a printable fridge sheet PDF, voice playback, and optional exact-time local notifications.

---

## Features

- **Grounded structured extraction:** Extracts diagnosis summary, medications (`dose`, `route`, `frequency`, `explicit_times`, `duration`, `with_food`, `plain_language_purpose`), stop-medicines, allergies, restrictions, diet, activity, lifestyle, wound care, general instructions, follow-ups (with `when` and `bring` items), other advice, and discharge condition into Pydantic v2 `CarePlan` models.
- **Bilingual English + Telugu rendering & translation guard:** Renders deterministic English/Telugu structures paired with validated Telugu translations (`translate_te.py`) that preserve digits, drug names, and clinical units.
- **Faithfulness & safety checker (`check.py`):** Verifies numbers, safety segments, and unused instruction coverage; flags unverified outputs for clinician sign-off.
- **Clinical traceability & corrections (`provenance.py`):** Maps structured fields back to source sections, optional page markers (`Page N` / `\f`), segment IDs, and verbatim quotes; records timestamped clinician edits while preserving originally extracted values.
- **Readability assessment (`readability.py`):** Computes separate English and Telugu linguistic readability scores and flags jargon, dense sentences, clinical abbreviations, and untranslated English cues (explicitly labeled as linguistic readability, not medical accuracy).
- **Clinician oversight dashboard (`web.py` + Jinja2):** Password-authenticated, signed-cookie + CSRF-protected clinician dashboard supporting `.txt` upload/paste, review sign-off, field correction, patient account assignment, and revocation/restoration.
- **Patient Expo app (`patient-app/`):** Account selection with bundled offline demo plans (Patient A Telugu, Patient B English) and `GET /api/patients` server synchronization, Plan view, safety-partitioned Timetable, PDF Fridge Sheet viewer, Expo Speech playback, and opt-in local medication notifications.

---

## System Architecture Overview

```mermaid
flowchart LR
    C[Clinician Browser] -->|/run, /correct, /review, /assign, /revoke| W[FastAPI Web Interface\nweb.py + Jinja2]
    W --> P[Core Logic\nplanner, timing, check,\nrender, readability, provenance]
    P <-->|OpenAI SDK / HTTPX| AI[External LLMs\nGemini -> Groq or Ollama]
    W <--> PS[JSONL Stores\npatient_store.py & review.py]
    PS -->|.cache/*.jsonl, reviews.jsonl| FS[(Local Disk)]
    P -->|ReportLab + uharfbuzz + Noto Telugu| PDF[Fridge Sheet PDF]
    W -->|GET /api/patients & POST /api/plan| API[Patient JSON API]
    API -->|carePlan, english, telugu, timetable, pdf| APP[Expo Patient App\nSessionContext + Screens]
    APP --> NOTIF[notificationPlanner.ts\n-> Expo Notifications Local Triggers]
```

See [ARCHITECTURE.md](ARCHITECTURE.md) for detailed responsibility separation, discharge-processing flowcharts, notification scheduling diagrams, and review/revocation lifecycles.

---

## Technology Stack

| Layer | Technologies Used (Verified) |
| --- | --- |
| **Backend Language & Web** | Python >=3.11, FastAPI (`0.168.2`), Starlette (`1.10.0`), Uvicorn (`0.58.0`), Jinja2 (`3.1.6`), `python-multipart`, `itsdangerous` |
| **Schemas & Validation** | Pydantic v2 (`2.14.4`) with `source_text` verbatim-quote context validation |
| **LLM & HTTP Clients** | `openai` Python SDK (`2.54.0`), `httpx` (`0.29.0`), `python-dotenv` (`1.2.4`) |
| **PDF & Telugu Shaping** | ReportLab (`4.5.1`), `uharfbuzz` (`0.57.0`), Pillow (`13.0.0`), bundled **Noto Sans Telugu** (SIL OFL 1.1) |
| **Persistence** | Local append/atomic-replace JSONL files (`.cache/patient-accounts.jsonl`, `.cache/review-pending.jsonl`, `reviews.jsonl`) |
| **Patient App** | React Native (`0.88.2`), Expo (`~58.1.3`), React (`19.3.0`), TypeScript (`~6.0.3`), Expo Router (`~58.1.0`), AsyncStorage (`2.2.0`), `expo-speech`, `expo-file-system`, `expo-notifications`, `expo-constants` |
| **Testing & Linting** | `pytest` (`9.2.0`), `ruff` (`0.17.7`), Node built-in test runner (`node --test` on Node `v24.15.0` with native TS stripping), `tsc --noEmit`, `npx expo lint` (ESLint `9.x` + `eslint-config-expo`) |

---

## Repository Layout & Module Responsibilities

### Backend (`src/medplain/`)

- **Interface:**
  - `web.py`: FastAPI endpoints (`GET /api/patients`, `POST /api/plan`, clinician login/logout, `/run`, `/assign`, `/review`, `/correct`, `/patients/{id}/revoke`, `/patients/{id}/restore`), session/CSRF verification, Jinja2 rendering.
  - `cli.py`, `__main__.py`: CLI commands (`run`, `review`, `submit`).
  - `templates/` (`index.html`, `clinician_login.html`) & `static/` (`medplain.css`, `medplain.js`, Telugu fonts).
- **Core Medical Logic:**
  - `planner.py`: Sectioning, segment numbering, deterministic medication/instruction extraction, LLM structured extraction, and reference glossary enrichment.
  - `timing.py`: Explicit 12h/24h clock parsing (`explicit_clock` vs `explicit_period`/`inferred`/`as_needed`/`unmapped`), discharge-date/duration windows, diet vs activity separation, and patient-safe `carePlan` serialization.
  - `check.py` & `safety.py`: Numeric/safety faithfulness verification and summary error reporting.
  - `render_english.py`, `render_telugu.py`, `render_utils.py`, `telugu_terms.py`: Deterministic patient-friendly rendering in English and Telugu.
  - `translate_te.py`: Batch Telugu LLM translation with numeric/terminology validation guards.
  - `readability.py`: English and Telugu linguistic readability analysis.
  - `provenance.py`: Source-to-output provenance rows and clinician correction application.
  - `fridge_sheet.py`: ReportLab + HarfBuzz bilingual timetable & fridge-sheet PDF generator.
  - `submit.py`: Organiser prediction JSONL export and strict validation checks.
- **Data + AI:**
  - `schema.py`: Typed Pydantic v2 `CarePlan` and sub-models with source-quote grounding validators.
  - `model.py`: Multi-provider OpenAI-compatible client (`GEMINI_API_KEY`, `GROQ_API_KEY`, or `LLM_BASE_URL` / Ollama fallback), key rotation, retry/backoff, and disk response cache.
  - `patient_store.py`: Atomic JSONL repository for assigned/created patient accounts, revocation state, and release-gated API serialization.
  - `review.py`: Pending flag and human review JSONL log persistence.
  - `organizer_data.py` & `paths.py`: Safe path traversal-checked organiser data loader (`H2_DATA_DIR`).

### Patient App (`patient-app/src/`)

- **Interface (`app/` & `components/`):**
  - `app/_layout.tsx`, `app/login.tsx`, `app/(tabs)/plan.tsx`, `timetable.tsx`, `fridge-sheet.tsx`, `voice.tsx`, `components/PatientScreen.tsx`.
- **Core Logic & Pure Modules:**
  - `carePlanBundle.ts`, `planSections.ts`, `fridgeSheetPdf.ts`: Backward-compatible structured `carePlan` bundle builder, held/revoked gating + refresh state reconciler, EN/TE structured section presentation with mismatch-safe alignment, and base64/bundled fridge-sheet PDF helpers.
  - `timetableClassification.ts`: Safe partitioning into confirmed explicit-time entries, non-specified daily frequency entries (OD/BD/TDS never get fake clock slots), SOS/PRN as-needed entries, and unmapped timing.
  - `notificationPlanner.ts`: Pure local notification eligibility planner (explicit clock times only, no SOS/PRN, respects start/end/duration, privacy-safe generic text, idempotent reconciliation).
  - `hooks/planLanguage.ts`, `speechText.ts`, `patientCopy.ts`, `theme.ts`: Bilingual copy builders, speech cleaning, and patient-friendly flag localization.
- **Data + Device Adapters:**
  - `demoAccounts.ts`, `data/plans.ts`, `data/patient-a.json`, `data/patient-b.json`: Bundled demo accounts and `GET /api/patients` client.
  - `state/SessionContext.tsx`: Patient session, AsyncStorage preference persistence, and notification sync orchestration.
  - `notificationService.ts`: Thin Expo Notifications + AsyncStorage device adapter.

---

## End-to-End Data Flow

1. Clinician signs in at `/clinician/login` and submits a discharge summary via `/run`.
2. `run_pipeline()` executes `extract_care_plan()` -> `translate_plan_items()` -> `_evaluate_plan_into_result()` (`render_english`, `render_telugu`, `check_faithfulness`, `assess_english_readability`, `assess_telugu_readability`, `build_timetable`, `build_plan_provenance`, and `review.authorize_export`).
3. If flagged (`review_required=True`), patient PDF/artifacts are withheld until `/review` records a named clinician sign-off (`reviews.jsonl`). Optional edits via `/correct` re-run faithfulness, provenance, and readability checks while keeping the original extracted values.
4. Clinician assigns the summary via `/assign` (`patient_store.py` -> `.cache/patient-accounts.jsonl`).
5. The Expo patient app fetches `GET /api/patients` (`demoAccounts.ts`), merges bundled Patient A/B with server accounts, checks `generation.status === 'ready'`, renders English/Telugu care plans, classifies timetable items conservatively, opens server-generated base64 or bundled Patient B fridge-sheet PDFs (`fridge-sheet.tsx`), plays localized TTS audio (`voice.tsx`), and—only if the user opts in and explicit clock times exist—schedules privacy-safe local triggers (`notificationPlanner.ts` -> `notificationService.ts`).
6. If a clinician revokes an account (`POST /patients/{id}/revoke`) or a re-evaluation fails, the next `GET /api/patients` returns `generation.status = "failed"`, immediately clearing verified patient views and canceling device reminders (`reconcilePatientNotifications`).

---

## HTTP API Endpoints

| Method & Path | Auth / Gate | Purpose |
| --- | --- | --- |
| `GET /` | Clinician session cookie | Clinician dashboard (`index.html`) |
| `GET/POST /clinician/login` | Env credentials | Clinician dashboard authentication |
| `POST /clinician/logout` | Session + CSRF | Clear clinician session (rejects invalid CSRF when signed in) |
| `POST /run` | Clinician + CSRF | Run extraction, faithfulness, readability, and provenance |
| `POST /correct` | Clinician + CSRF | Apply logged clinician edit, preserve original value, sync assigned account |
| `POST /review` | Clinician + CSRF | Sign off flagged plan to authorize export |
| `POST /assign` | Clinician + CSRF | Persist summary to `.cache/patient-accounts.jsonl` |
| `POST /patients/{id}/revoke` | Clinician + CSRF | Hold/revoke an assigned patient account |
| `POST /patients/{id}/restore` | Clinician + CSRF | Clear manual revocation (subject to safety gate; rejects deleted accounts with 409) |
| `POST /patients/{id}/delete` | Clinician + CSRF | Soft-delete a server-created account from active use while preserving JSONL audit history |
| `POST /api/plan` | Unauthenticated (local demo) | Direct JSON extraction endpoint returning `carePlan`, `english_plan`, `telugu_plan`, `timetable`, and `fridge_sheet`; withholds `carePlan` and all artifacts if `faithfulness_status == "flagged"` |
| `GET /api/patients` | Unauthenticated (local demo) | Returns patient account list (`id`, `name`, `dataId`, `language`, `generation` with optional `carePlan`, `english`, `telugu`, `timetable`, `pdf`); never leaks held/revoked content |

---

## Fresh-Clone Setup (Windows PowerShell)

### Prerequisites

- **Python 3.11+** (`python --version`)
- **Node.js 20+ / npm** (tested with Node `v24.15.0`)
- An LLM credential in `.env` (`GEMINI_API_KEY` or `GROQ_API_KEY`) **or** local Ollama running on `http://localhost:11434/v1` (for direct `extract_care_plan` calls)
- Optional: **Expo Go** or Android Emulator / Development Build for device testing (`expo-notifications` local scheduling behavior differs between Expo Go and development builds on modern SDKs; see [Limitations](#security-boundaries--known-limitations))

### 1. Backend Setup

```powershell
git clone <repository-url>
Set-Location Medplan

py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev,web]"

Copy-Item .env.example .env
```

Edit `.env` to add your local `GEMINI_API_KEY` / `GROQ_API_KEY` and change `MEDPLAIN_SESSION_SECRET` / clinician password if needed.

### 2. Patient App Setup

```powershell
Set-Location patient-app
npm ci
Copy-Item .env.example .env
```

If testing from a physical phone over Wi-Fi, set `EXPO_PUBLIC_MEDPLAIN_API_URL=http://<YOUR_LAPTOP_LAN_IP>:8000` in `patient-app/.env` (or export `$env:EXPO_PUBLIC_MEDPLAIN_API_URL` before running Expo). Leave unset to use bundled offline demo accounts (`Patient A · తెలుగు`, `Patient B · English`).

---

## Environment Configuration

See [`.env.example`](.env.example) and [`patient-app/.env.example`](patient-app/.env.example) for full templates:

| Variable | Component | Purpose |
| --- | --- | --- |
| `LLM_PROVIDER_ORDER` | Backend | Provider failover sequence (default `gemini,groq`) |
| `GEMINI_API_KEY` / `GEMINI_API_KEYS` | Backend | Google Gemini OpenAI-compatible key(s) |
| `GEMINI_BASE_URL`, `GEMINI_MODEL`, `GEMINI_TRANSLATE_MODEL` | Backend | Gemini endpoint & extraction/translation models |
| `GROQ_API_KEY`, `GROQ_BASE_URL`, `GROQ_MODEL`, `GROQ_TRANSLATE_MODEL` | Backend | Groq fallback endpoint & models |
| `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` | Backend CLI/Direct | Optional local OpenAI-compatible / Ollama override for `extract_care_plan` |
| `MEDPLAIN_CLINICIAN_USER`, `MEDPLAIN_CLINICIAN_PASSWORD` | Web UI | Clinician dashboard login credentials (demo defaults exist in `.env.example`) |
| `MEDPLAIN_SESSION_SECRET` | Web UI | Cookie signing secret (override for non-local use) |
| `H2_DATA_DIR` | Submission CLI | Root path containing `data/dev_ids.csv`, `data/test_ids.csv`, `data/summaries/`, `data/drug_reference.csv` |
| `EXPO_PUBLIC_MEDPLAIN_API_URL` | Patient App | Optional FastAPI base URL (`http://<LAN_IP>:8000`) |

---

## Data Storage Locations

All persistence in this prototype is local and Git-ignored:

- `.cache/patient-accounts.jsonl`: Clinician-assigned patient accounts, structured plans, and revocation flags (`patient_store.py`).
- `.cache/gemini/` and `.cache/translate/`: Disk cache for LLM extraction and translation responses (`model.py`, `translate_te.py`).
- `.cache/review-pending.jsonl`: Pending flag records awaiting human sign-off (`review.py`).
- `reviews.jsonl`: Named clinician approval log (`review.py`).
- Device `AsyncStorage`: Patient language preference and per-account notification opt-in / active schedule metadata (`SessionContext.tsx`, `notificationService.ts`).

---

## Running the Applications & CLI

**Start the FastAPI clinician dashboard & patient API (from repo root):**

```powershell
.\.venv\Scripts\python.exe -m uvicorn medplain.web:app --host 0.0.0.0 --port 8000
# Or run: .\run_web.cmd
```

Open `http://localhost:8000` on the host machine (auto-redirects to `/clinician/login`).

**Run the Expo Patient App (from `patient-app/`):**

```powershell
Set-Location patient-app
npx expo start
```

**Run CLI commands (from repo root):**

```powershell
python -m medplain run tests\fixtures\discharge_001.txt --lang te --translate --fridge output\fridge.pdf
python -m medplain review --id H2S-EXAMPLE --reviewer "Dr. Name" --note "Verified against summary."
python -m medplain submit --split dev --out dev_predictions.jsonl --resume --strict
python -m medplain submit --check --file submission\H2_predictions.jsonl
```

---

## Testing & Code Quality Commands

From repository root (`.venv` activated or explicit python path):

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
```

From `patient-app/`:

```powershell
node --test
npx tsc --noEmit
npx expo lint
```

---

## Clinical Safety, Traceability, Readability & Notifications

- **Clinician review gate:** Plans with unverified tokens, missing required safety sections, or translation failures remain `FLAGGED` / `status: "failed"` on `GET /api/patients` until reviewed via `/review` (or CLI `medplain review`). Assigned plans can be revoked anytime via `POST /patients/{id}/revoke`.
- **Source traceability (`provenance.py`):** Displays extracted vs clinician-edited values, quote grounding, section headings, explicit page numbers (if present in source), segment IDs, and timestamped audit events. Missing quotes are marked `missing_evidence` rather than fabricated.
- **Linguistic readability (`readability.py`):** English scoring penalizes long sentences, polysyllabic/jargon words, and unexpanded clinical abbreviations. Telugu scoring avoids applying English syllable heuristics and instead inspects Telugu sentence length, akshara-cluster word complexity, formal register terms, abbreviations, and untranslated English phrasing.
- **Safe medication timetable & local reminders:**
  - `OD` / `BD` / `TDS` without explicit times remain in a **"Daily frequency (time of day not specified)"** section—exact clock times are never fabricated.
  - `SOS` / `PRN` / "as needed" medicines always stay in a separate **"As-needed medicines"** section and are never scheduled for recurring reminders.
  - Local reminders (`notificationPlanner.ts` + `notificationService.ts`) are opt-in, privacy-conscious (generic lock-screen text hiding medicine/diagnosis names), timezone-local, idempotent across refreshes, and auto-canceled when signed out, switched, held, or revoked.

---

## Security Boundaries & Known Limitations

- **Local prototype boundary:** `GET /api/patients` and `POST /api/plan` do not carry per-patient JWT/OAuth credentials (`CORS` allows `*`) because account selection simulates a patient already logged into a demo clinic device. **Do not host this unauthenticated backend on the public internet**; restrict usage to localhost or a trusted demo Wi-Fi with synthetic data.
- **Clinician dashboard defaults:** `.env.example` provides demo credentials (`clinician` / `medplain-demo`) and instructs setting strong credentials + `MEDPLAIN_SESSION_SECRET` before shared demos.
- **JSONL storage concurrency:** JSONL atomic replacement (`patient_store.py`) with `RLock` protects single-process FastAPI deployments, not multi-worker (`--workers N`) deployments.
- **Physical-device notification testing required:** All 24 unit tests for `notificationPlanner.ts` mock `expo-notifications`; actual Android notification channel delivery, lock-screen visibility, and Expo Go vs Development Build behavior require physical-device verification on Android.

---

## Team Contributions & Originality

- **Recorded Git contributors (`git shortlog`):** `Adarsh-engu` (58 commits), `mokshagna-ariboina` (2 commits), `RajaM1234` (1 commit). *[Team to confirm exact module ownership split across team members prior to judge Q&A.]*
- **Originality & AI usage declaration:** See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for the complete breakdown of original team code, runtime LLM APIs, third-party open-source packages/licenses, bundled starter template/fonts, and AI coding-assistant disclosures.

---

## Further Documentation

- [ARCHITECTURE.md](ARCHITECTURE.md) — Layer separation, component diagrams, lifecycle flows, and JSONL trade-off analysis.
- [CONTRIBUTING.md](CONTRIBUTING.md) — Development standards, safe testing practices, and change checklist.
- [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) — Originality statement, AI usage disclosures, and verified package license inventory.
