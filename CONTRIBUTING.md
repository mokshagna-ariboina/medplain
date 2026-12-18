# Contributing to MedPlan

Thank you for contributing to MedPlan (`medplain`). Please follow these engineering and clinical-safety guidelines when making changes.

## Core Principles

1. **Preserve safety gates:** Never weaken faithfulness checks (`src/medplain/check.py`), bypass human review sign-off (`src/medplain/review.py`), expose held/revoked/deleted artifacts on `GET /api/patients`, infer exact clock times from `OD`/`BD`/`TDS`, confirm fixed clock times on `SOS`/`PRN` medicines, or fabricate clinical values/source quotes.
2. **Preserve navigation and selector framing:** Keep the patient initial screen framed as `"Demo Mode — Select a Synthetic Patient"`, remove any in-session account-switching controls inside `(tabs)/`, ensure logout cancels scheduled local notifications and returns to `/login`, and keep clinician post-assignment links (`Back to Dashboard` and `View Assigned Patients`) navigation-only.
3. **Respect layer boundaries:**
   - Keep HTTP/Jinja2/Expo UI concerns in `web.py` / `patient-app/src/app/`.
   - Keep pure clinical, timing, readability, provenance, navigation, and notification rules independent of network/UI frameworks so they stay unit-testable.
   - Keep persistence isolated in `patient_store.py`, `review.py`, and storage adapters.
4. **Never commit secrets or generated local artifacts:** Keep `.env`, `patient-app/.env`, `.cache/`, `reviews.jsonl`, `review-pending.jsonl`, `patient-accounts.jsonl`, and generated `*.jsonl` prediction files untracked (except the intentional committed deliverable `submission/H2_predictions.jsonl`).
5. **No test dilution:** Add regression tests alongside every fix or behavior change; never skip tests or disable lint rules to get a green build.

## Setup & Verification Checklist

Run the full test and lint suite before committing or opening a pull request:

```powershell
# Backend checks (from repo root)
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m pip check

# Patient app checks (from patient-app/)
Set-Location patient-app
node --test tests\*.test.mjs
npx tsc --noEmit
npx expo lint

# Git hygiene check (from repo root)
git diff --check
```

### Node Native TypeScript Note (`patient-app/tests/`)

Pure TypeScript modules tested directly with `node --test` (`accountNavigation.ts`, `carePlanBundle.ts`, `demoAccounts.ts`, `fridgeSheetPdf.ts`, `notificationPlanner.ts`, `planSections.ts`, `speechText.ts`, `timetableClassification.ts`) must avoid runtime extensionless cross-file imports; use `import type` when importing TypeScript types across files.
