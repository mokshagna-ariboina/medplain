# Contributing to MedPlan

Thank you for contributing to MedPlan (`medplain`). Please follow these engineering and clinical-safety guidelines when making changes.

## Core Principles

1. **Preserve safety gates:** Never weaken faithfulness checks (`src/medplain/check.py`), bypass human review sign-off (`src/medplain/review.py`), expose held/revoked artifacts on `GET /api/patients`, or fabricate clinical values/clock times/source quotes.
2. **Respect layer boundaries:**
   - Keep HTTP/Jinja2/Expo UI concerns in `web.py` / `patient-app/src/app/`.
   - Keep pure clinical, timing, readability, provenance, and notification rules independent of network/UI frameworks so they stay unit-testable.
   - Keep persistence isolated in `patient_store.py`, `review.py`, and storage adapters.
3. **Never commit secrets or generated local artifacts:** Keep `.env`, `patient-app/.env`, `.cache/`, `reviews.jsonl`, and generated `*.jsonl` prediction files untracked.
4. **No test dilution:** Add regression tests alongside every fix or behavior change; never skip tests or disable lint rules to get a green build.

## Setup & Verification Checklist

Run the full test and lint suite before committing or opening a pull request:

```powershell
# Backend checks (from repo root)
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .

# Patient app checks (from patient-app/)
Set-Location patient-app
node --test
npx tsc --noEmit
npx expo lint
```

### Node Native TypeScript Note (`patient-app/tests/`)

Pure TypeScript modules tested directly with `node --test` (`carePlanBundle.ts`, `demoAccounts.ts`, `fridgeSheetPdf.ts`, `notificationPlanner.ts`, `planSections.ts`, `speechText.ts`, `timetableClassification.ts`) must avoid runtime extensionless cross-file imports; use `import type` when importing TypeScript types across files.
