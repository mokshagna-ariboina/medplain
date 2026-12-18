# MedPlan Architecture

This document details MedPlan's responsibility separation, runtime pipelines, and design trade-offs. Setup instructions and CLI commands are documented in [README.md](README.md).

---

## 1. Layer Separation ("Organized for Change")

MedPlan separates codebase responsibilities across four distinct concerns:

| Layer | Backend Modules (`src/medplain/`) | Patient App (`patient-app/src/`) |
| --- | --- | --- |
| **A. Interface** | `web.py` (FastAPI routes, CSRF/session auth, Pydantic request/response DTOs), `cli.py`, `templates/`, `static/` | `app/` routes (`+html.tsx`, `+not-found.tsx`, `login.tsx`, `(tabs)/_layout.tsx`, `plan.tsx`, `timetable.tsx`, `fridge-sheet.tsx`, `voice.tsx`), `components/PatientScreen.tsx` |
| **B. Core Logic** | `planner.py`, `timing.py`, `check.py`, `safety.py`, `render_english.py`, `render_telugu.py`, `render_utils.py`, `telugu_terms.py`, `translate_te.py`, `readability.py`, `provenance.py`, `fridge_sheet.py`, `submit.py` | `accountNavigation.ts`, `carePlanBundle.ts`, `planSections.ts`, `fridgeSheetPdf.ts`, `timetableClassification.ts`, `notificationPlanner.ts`, `hooks/planLanguage.ts`, `speechText.ts`, `patientCopy.ts` |
| **C. Data + AI** | `schema.py` (`CarePlan`, `Medication`), `model.py` (Gemini/Groq/Ollama router + response cache), `patient_store.py` (JSONL account repository with soft-delete tombstones), `review.py` (JSONL audit logs), `organizer_data.py`, `paths.py` | `demoAccounts.ts`, `data/*.json`, `state/SessionContext.tsx`, `notificationService.ts` (Expo Notifications + AsyncStorage adapters) |
| **D. Tests** | `tests/` (extraction, schema, timing, faithfulness, translation, readability, provenance, confirmed times, review, store, API, dashboard navigation, PDF) | `patient-app/tests/` (navigation/isolation, API parsing, care-plan rendering, fridge-sheet PDF resolution, held/revoked/deleted state, timetable classification, notification eligibility/timezone, speech) |

**Key decoupling boundaries:**
- Core clinical rules (`planner.py`, `timing.py`, `check.py`, `readability.py`, `provenance.py`) have zero FastAPI or HTTP dependencies and run deterministically in unit tests.
- Patient-account persistence and release serialization reside in `patient_store.py`, keeping `web.py` route handlers focused on request validation, auth/CSRF, and template/JSON responses while supporting injected PDF builders (`fridge_pdf_builder`) for testing.
- Patient notification safety rules (`notificationPlanner.ts`) are completely decoupled from native `expo-notifications` calls (`notificationService.ts`), enabling fast pure-TypeScript Node tests.

---

## 2. Discharge Summary Processing Pipeline

```mermaid
flowchart TD
    S[Raw Discharge Text] --> SEG[planner.py: number_segments + sectioning]
    SEG --> LLM[model.py: Multi-provider Structured Extraction\nGemini -> Groq or Ollama]
    LLM --> VAL[schema.py: CarePlan Validation\nVerbatim source_quote checks]
    VAL -->|Validation fails twice| NR[NeedsReview Hold]
    VAL -->|Valid CarePlan| TR[translate_te.py: Telugu Batch Translation\nwith digit/unit/medical-term guards]
    TR --> EN[render_english.py]
    TR --> TE[render_telugu.py]
    EN --> CHK[check.py: check_faithfulness]
    TE --> CHK
    EN --> REN[readability.py: English Readability]
    TE --> RTE[readability.py: Telugu Readability]
    VAL --> TM[timing.py: Explicit Clock & Date Parsing]
    CHK --> PRV[provenance.py: Source Evidence Rows]
    TM --> PRV
    CHK -->|Verified or Reviewed| PDF[fridge_sheet.py: ReportLab + HarfBuzz PDF]
    CHK -->|Unverified & Unreviewed| HOLD[Withhold Artifacts / Require /review]
```

---

## 3. Clinician Review, Correction & Revocation Lifecycle

```mermaid
stateDiagram-v2
    [*] --> Extracted: POST /run
    Extracted --> Verified: Both EN & TE faithfulness checks pass
    Extracted --> FlaggedHeld: Faithfulness or translation issue detected

    FlaggedHeld --> Editable: Clinician inspects provenance & readability
    Editable --> Verified: POST /correct resolves issue or confirms clock times
    Editable --> FlaggedHeld: Issues remain
    FlaggedHeld --> SignedOffReleased: POST /review records named reviewer + note

    Verified --> AssignedReady: POST /assign -> patient_store (verified=true)
    SignedOffReleased --> AssignedReady: POST /assign -> reviews.jsonl match
    FlaggedHeld --> AssignedHeld: POST /assign -> status="failed" on /api/patients

    AssignedReady --> Revoked: POST /patients/{id}/revoke
    Revoked --> AssignedReady: POST /patients/{id}/restore (if verified/reviewed)
    AssignedReady --> SoftDeleted: POST /patients/{id}/delete (tombstone; non-restorable)
    Revoked --> SoftDeleted: POST /patients/{id}/delete
```

- **Patient protection guarantee:** Whenever `patient_store.patient_generation()` sees `revoked == True`, `deleted == True`, or an unreviewed `verified == False` record, deleted accounts are omitted from active lists and `/api/patients`, while held/revoked accounts return `status: "failed"` with **no** `english`, `telugu`, `timetable`, `pdf`, or `carePlan` keys. When a clinician revokes or deletes an already-released account, the patient app's next refresh immediately clears stale verified state (or logs out deleted accounts) and cancels reminders.
- **Post-assignment navigation safety:** After `POST /assign` succeeds (`index.html`), the confirmation box provides navigation-only links (`Back to Dashboard` -> `GET /`, `View Assigned Patients` -> `#assigned-accounts`) rather than buttons tied to form submission, preventing duplicate account creation.

---

## 4. Local Notification Scheduling & Cancellation

```mermaid
flowchart TD
    B[Active PatientBundle + Opt-in Flag] --> G1{bundle.review.verified?}
    G1 -->|false / revoked / signed out| CANCEL[Cancel all medplan:* triggers]
    G1 -->|true| G2{User optedIn?}
    G2 -->|false| CANCEL
    G2 -->|true| FILTER[Filter Medications via notificationPlanner.ts]
    FILTER --> EX1{SOS / PRN / as_needed?}
    EX1 -->|Yes| SKIP1[Excluded]
    EX1 -->|No| EX2{timingSource is explicit_clock\nor clinician_confirmed with HH:MM?}
    EX2 -->|No e.g. OD/BD/TDS inferred| SKIP2[Excluded]
    EX2 -->|Yes| EX3{Active local date window?}
    EX3 -->|Expired| SKIP3[Excluded]
    EX3 -->|Valid| SCHED[Compute tz-aware signature & schedule\nvia notificationService.ts with generic text]
```

- **Timezone handling:** `notificationPlanner.ts` builds local calendar trigger dates without UTC conversion or hardcoded `Asia/Kolkata` offsets, and `getLocalTimezoneKey(now)` includes zone/UTC offset in the schedule signature while `SessionContext.tsx` listens for `AppState` `'active'` transitions so timezone shifts cleanly cancel stale triggers and reschedule in the device's new local time.

---

## 5. Persistence & Prototype Trade-Offs

- **Why JSONL instead of PostgreSQL/MongoDB?** For a single-host hackathon prototype (`uvicorn` single process + `.cache/patient-accounts.jsonl` + `reviews.jsonl`), atomic temp-file writes guarded by `threading.RLock` eliminate database setup friction for reviewers while keeping audit logs human-inspectable. Multi-worker production deployment would require migrating `patient_store.py` and `review.py` to an ACID database such as PostgreSQL.
- **Why local notifications instead of remote push (FCM/APNs)?** Discharge reminders rely purely on the released care plan already synced to the patient's device, avoiding third-party push servers carrying sensitive health payloads and keeping reminders working offline after initial sync.
- **Readability scope:** `readability.py` calculates transparent lexical/structural signals (sentence length, jargon/abbreviations, untranslated cues). It does **not** use ML readability models or claim clinical comprehension validation.
