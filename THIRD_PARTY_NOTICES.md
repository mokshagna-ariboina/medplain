# Third-Party Notices, Originality & AI Usage Declaration

This document provides the originality statement, runtime AI/API disclosures, AI coding-assistant disclosures, and open-source dependency license inventory for **MedPlan** (Zenith 2K26 — HC-02).

---

## A. Original Team-Developed Application Code

The application logic, clinical safety architecture, clinician dashboard, and MedPlan-specific patient experience under `src/medplain/`, `tests/`, and `patient-app/src/` (outside starter-template scaffolding noted below) were developed specifically for Zenith 2K26 HC-02 by the MedPlan team.

- **Git history contributors recorded in repository (`git shortlog -sn HEAD`):** `Adarsh-engu` (`58` commits), `mokshagna-ariboina` (`3` commits), `RajaM1234` (`1` commit).
- **Pending team verification:** *[Team to confirm full member names, team ID mapping for `ZE26H18`, and exact individual module ownership before final judging.]*
- **Non-copied guarantee:** No application code was copied from previous hackathons or competing teams.

---

## B. Starter Templates & Pre-Existing Assets

1. **Expo Patient App Scaffolding (`patient-app/`):**
   - Initialized using standard Expo / Expo Router starter scaffolding.
   - Covered by the Expo MIT License included at [`patient-app/LICENSE`](patient-app/LICENSE) (`Copyright (c) 2015-present 650 Industries, Inc. (aka Expo)`).
   - Unused template assets remaining for reference: `patient-app/assets/fonts/SpaceMono-Regular.ttf` (unused; `expo-web-browser` unused package was removed during cleanup).
2. **Bundled Font Software (`src/medplain/static/fonts/`):**
   - **Noto Sans Telugu** (`noto-sans-telugu.ttf`, `noto-sans-telugu-bold.ttf`, `noto-sans-telugu.woff2`) — SIL Open Font License, Version 1.1; license text included at [`src/medplain/static/fonts/OFL.txt`](src/medplain/static/fonts/OFL.txt).
   - **Web UI Fonts:** `ibm-plex-mono.woff2`, `ibm-plex-sans.woff2`, and `source-serif-4.woff2` (dashboard web typography assets).
3. **Competition Pack Schema/Data Integration (`organizer_data.py`):**
   - Reads the organiser-provided dataset directory (`H2_DATA_DIR`, not redistributed in this repository) strictly via environment configuration for offline evaluation and glossary enrichment (`drug_reference.csv`).

---

## C. Runtime AI Models & External APIs

MedPlan optionally calls external OpenAI-compatible inference APIs at runtime when configured in `.env`:

- **Google Gemini API** (`GEMINI_BASE_URL` / `GEMINI_API_KEY`, default extraction model `gemini-3.5-flash` with fallback to `gemini-3.5-flash-lite`) — used via the `openai` Python SDK for structured care-plan extraction and Telugu translation.
- **Groq API** (`GROQ_BASE_URL` / `GROQ_API_KEY`, default `openai/gpt-oss-120b` / `openai/gpt-oss-20b`) — configured fallback LLM provider.
- **Local OpenAI-compatible / Ollama endpoint** (`LLM_BASE_URL`, default `http://localhost:11434/v1` / `llama3.1:8b`) — optional local fallback for CLI/direct `extract_care_plan` usage.

No proprietary or bundled model weights are distributed in this repository.

---

## D. AI Coding-Assistant Disclosure

During development, quality refactoring, and documentation preparation of this repository, team members utilized AI coding assistants (**ChatGPT** and **Google Antigravity**):

- **How AI assistants were used:** Architecture review, Python/TypeScript cleanup suggestions, test-case drafting (`pytest` and `node --test`), clinician readability/provenance and confirmed-timing workflows, post-assignment dashboard navigation, Expo Router SSR web hydration fix (`+html.tsx`), notification scheduler/timezone logic, and documentation drafting (`README.md`, `ARCHITECTURE.md`, `CONTRIBUTING.md`, `THIRD_PARTY_NOTICES.md`).
- **Verification process:** Every AI-assisted edit, extracted clinical rule, safety check, and license metadata claim was reviewed by the team and verified against automated regression tests (`pytest`, `ruff`, `pip check`, `node --test`, `tsc --noEmit`, `expo lint`) and local package metadata.

---

## E. Open-Source Dependencies & Verified Licenses

All licenses below were verified directly against installed package metadata (`.venv` Python package metadata and `patient-app/node_modules/*/package.json`):

### Python Backend Packages (`pyproject.toml` & Runtime Web Stack)

| Package | Version | Role | Declared License |
| --- | --- | --- | --- |
| `fastapi` | `0.168.2` | Web API & HTTP routing | MIT |
| `starlette` | `1.10.0` | ASGI core, sessions, static files | BSD-3-Clause |
| `pydantic` | `2.14.4` | Schema & verbatim-quote validation | MIT |
| `openai` | `2.54.0` | OpenAI-compatible LLM SDK | Apache-2.0 |
| `httpx` | `0.29.0` | Direct HTTP error handling & TestClient | BSD-3-Clause |
| `python-dotenv` | `1.2.4` | `.env` configuration loader | BSD-3-Clause |
| `reportlab` | `4.5.1` | Fridge-sheet PDF layout | BSD license (ReportLab Inc.) |
| `uharfbuzz` | `0.57.0` | Complex Telugu glyph shaping (`[shaping]`) | Apache-2.0 |
| `pillow` | `13.0.0` | ReportLab imaging support | MIT-CMU |
| `uvicorn` | `0.58.0` | ASGI server | BSD-3-Clause |
| `jinja2` | `3.1.6` | Clinician HTML templates | BSD |
| `python-multipart` | `0.0.36` | Clinician file upload & form parsing | Apache-2.0 |
| `itsdangerous` | `2.2.0` | Signed session cookies (`SessionMiddleware`) | BSD |
| `pytest` *(dev)* | `9.2.0` | Backend automated tests | MIT |
| `ruff` *(dev)* | `0.17.7` | Backend linter & style checker | MIT |

### Patient App JavaScript / TypeScript Packages (`patient-app/package.json`)

| Package | Installed Version | Role | Declared License |
| --- | --- | --- | --- |
| `expo` | `58.1.3` | Managed Expo runtime | MIT |
| `expo-router` | `58.1.0` | File-based navigation | MIT |
| `react` / `react-dom` | `19.3.0` | UI library / React DOM peer | MIT |
| `react-native` | `0.88.2` | Native mobile runtime | MIT |
| `react-native-web` | `0.21.4` | Web preview compatibility | MIT |
| `@react-native-async-storage/async-storage` | `2.2.0` | Local preference & schedule storage | MIT |
| `expo-notifications` | `58.1.12` | Local reminder triggers & Android channels | MIT |
| `expo-speech` | `58.0.4` | Text-to-speech playback (`en-IN` / `te-IN`) | MIT |
| `expo-file-system` | `58.0.18` | Cache & PDF preview sharing | MIT |
| `expo-constants` | `58.0.16` | Expo/Notifications runtime config peer | MIT |
| `expo-linking` | `58.0.17` | Deep-link peer for Expo Router | MIT |
| `expo-font` | `58.0.12` | Expo/Symbols peer dependency | MIT |
| `expo-splash-screen` | `58.0.15` | Native launch screen | MIT |
| `expo-status-bar` | `58.0.6` | Status bar styling | MIT |
| `expo-symbols` | `58.0.5` | Router starter icon peer | MIT |
| `react-native-safe-area-context` | `5.11.1` | Safe-area layout | MIT |
| `react-native-screens` | `4.31.0` | Native navigation screens | MIT |
| `react-native-reanimated` | `4.7.1` | Expo Router peer dependency | MIT |
| `react-native-worklets` | `0.13.0` | Reanimated / Router peer dependency | MIT |
| `@types/react` *(dev)* | `19.3.4` | React TypeScript definitions | MIT |
| `eslint` *(dev)* | `9.39.5` | Code linting | MIT |
| `eslint-config-expo` *(dev)* | `58.0.4` | Expo ESLint ruleset | MIT |
| `typescript` *(dev)* | `6.0.3` | Static type checking | Apache-2.0 |
