import type {
  AccountSyncStatus,
  DemoAccount,
  PatientDataId,
  PatientLanguage,
  PatientSyncResult,
  PlanGeneration,
} from './demoAccounts';
import type {
  BackendCarePlan,
  FollowUp,
  Medication,
  PatientBundle,
  QuotedText,
  WarningItem,
} from './types/carePlan';

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function cleanOptionalString(value: unknown): string | null {
  if (typeof value !== 'string') return null;
  const trimmed = value.trim();
  return trimmed ? trimmed : null;
}

function normalizeQuotedList(items: unknown): QuotedText[] {
  if (!Array.isArray(items)) return [];
  const result: QuotedText[] = [];
  for (const item of items) {
    if (typeof item === 'string') {
      const trimmed = item.trim();
      if (trimmed) result.push({ text: trimmed, source_quote: trimmed });
    } else if (isRecord(item) && typeof item.text === 'string' && item.text.trim()) {
      result.push({
        text: item.text.trim(),
        source_quote:
          typeof item.source_quote === 'string' ? item.source_quote : item.text.trim(),
      });
    }
  }
  return result;
}

function normalizeWarnings(items: unknown): WarningItem[] {
  if (!Array.isArray(items)) return [];
  const result: WarningItem[] = [];
  for (const item of items) {
    if (typeof item === 'string') {
      const trimmed = item.trim();
      if (trimmed) result.push({ text: trimmed, source_quote: trimmed });
    } else if (isRecord(item) && typeof item.text === 'string' && item.text.trim()) {
      if (item.diagnostic === true) continue;
      result.push({
        text: item.text.trim(),
        source_quote:
          typeof item.source_quote === 'string' ? item.source_quote : item.text.trim(),
        ...(typeof item.diagnostic === 'boolean' ? { diagnostic: item.diagnostic } : {}),
      });
    }
  }
  return result;
}

function normalizeMedications(items: unknown): Medication[] {
  if (!Array.isArray(items)) return [];
  const result: Medication[] = [];
  for (const item of items) {
    if (!isRecord(item) || typeof item.name !== 'string' || !item.name.trim()) continue;
    result.push({
      name: item.name.trim(),
      dose: cleanOptionalString(item.dose),
      frequency: cleanOptionalString(item.frequency),
      duration_days:
        typeof item.duration_days === 'number' && Number.isFinite(item.duration_days)
          ? item.duration_days
          : null,
      duration_text: cleanOptionalString(item.duration_text),
      route: cleanOptionalString(item.route),
      with_food: typeof item.with_food === 'boolean' ? item.with_food : null,
      source_quote: typeof item.source_quote === 'string' ? item.source_quote : '',
      plain_language_purpose: cleanOptionalString(item.plain_language_purpose),
      explicit_times: Array.isArray(item.explicit_times)
        ? item.explicit_times.filter((entry): entry is string => typeof entry === 'string' && Boolean(entry.trim()))
        : undefined,
      confirmed_times: Array.isArray(item.confirmed_times)
        ? item.confirmed_times.filter((entry): entry is string => typeof entry === 'string' && Boolean(entry.trim()))
        : undefined,
      confirmed_times_by: cleanOptionalString(item.confirmed_times_by),
      confirmed_times_at: cleanOptionalString(item.confirmed_times_at),
      timing_source:
        item.timing_source === 'explicit_clock' ||
        item.timing_source === 'clinician_confirmed' ||
        item.timing_source === 'explicit_period' ||
        item.timing_source === 'inferred' ||
        item.timing_source === 'as_needed' ||
        item.timing_source === 'unmapped'
          ? item.timing_source
          : undefined,
      start_date: cleanOptionalString(item.start_date),
      end_date: cleanOptionalString(item.end_date),
    });
  }
  return result;
}

function normalizeFollowUps(items: unknown): FollowUp[] {
  if (!Array.isArray(items)) return [];
  const result: FollowUp[] = [];
  for (const item of items) {
    if (!isRecord(item) || typeof item.instruction !== 'string' || !item.instruction.trim()) {
      continue;
    }
    const rawBring = Array.isArray(item.bring)
      ? item.bring.filter((entry): entry is string => typeof entry === 'string' && Boolean(entry.trim())).map((entry) => entry.trim())
      : undefined;
    result.push({
      instruction: item.instruction.trim(),
      when: cleanOptionalString(item.when),
      ...(rawBring && rawBring.length > 0 ? { bring: rawBring } : {}),
      source_quote:
        typeof item.source_quote === 'string' ? item.source_quote : item.instruction.trim(),
    });
  }
  return result;
}

function normalizeDiagnosisSummary(carePlan: BackendCarePlan, fallbackDiagnosis: string): QuotedText {
  const raw = carePlan.diagnosisSummary ?? carePlan.diagnosis_summary;
  if (isRecord(raw) && typeof raw.text === 'string' && raw.text.trim()) {
    return {
      text: raw.text.trim(),
      source_quote: typeof raw.source_quote === 'string' ? raw.source_quote : '',
    };
  }
  return { text: fallbackDiagnosis, source_quote: '' };
}

function hasAnyStructuredField(carePlan: BackendCarePlan): boolean {
  return Boolean(
    carePlan.diagnosisSummary ||
      carePlan.diagnosis_summary ||
      carePlan.medications?.length ||
      carePlan.warnings?.length ||
      carePlan.followUps?.length ||
      carePlan.follow_ups?.length ||
      carePlan.lifestyleAdvice?.length ||
      carePlan.lifestyle_advice?.length ||
      carePlan.activity?.length ||
      carePlan.instructions?.length ||
      carePlan.diet?.length ||
      carePlan.stopMedicines?.length ||
      carePlan.stop_medicines?.length ||
      carePlan.woundCare?.length ||
      carePlan.wound_care?.length ||
      carePlan.otherAdvice?.length ||
      carePlan.other_advice?.length ||
      carePlan.allergies?.length ||
      carePlan.restrictions?.length ||
      carePlan.conditionOnDischarge?.length ||
      carePlan.condition_on_discharge?.length ||
      typeof carePlan.continuePreviousMedications === 'boolean' ||
      typeof carePlan.continue_previous_medications === 'boolean',
  );
}

function hasBundledStructuredFields(bundle: PatientBundle): boolean {
  return Boolean(
    bundle.medications.length ||
      bundle.warnings.length ||
      bundle.followUps.length ||
      bundle.lifestyleAdvice.length ||
      bundle.activity?.length ||
      bundle.instructions.length ||
      bundle.diet.length ||
      bundle.stopMedicines.length ||
      bundle.woundCare.length ||
      bundle.otherAdvice?.length ||
      bundle.allergies?.length ||
      bundle.restrictions?.length ||
      bundle.conditionOnDischarge?.length ||
      bundle.continuePreviousMedications,
  );
}

export function heldPatientBundle(
  id: PatientDataId,
  language: PatientLanguage,
  flags: readonly string[] = [],
): PatientBundle {
  return {
    id,
    language,
    review: {
      verified: false,
      flags: [...flags],
      reviewer: null,
      timestamp: null,
    },
    diagnosisSummary: { text: '', source_quote: '' },
    medications: [],
    warnings: [],
    followUps: [],
    lifestyleAdvice: [],
    activity: [],
    instructions: [],
    diet: [],
    stopMedicines: [],
    woundCare: [],
    otherAdvice: [],
    allergies: [],
    restrictions: [],
    conditionOnDischarge: [],
    continuePreviousMedications: false,
    hasStructuredCarePlan: false,
    patientText: '',
    timetable: [],
    fridgeSheet: {
      title: 'Fridge sheet',
      diagnosis: '',
      medicines: [],
      warnings: [],
      stopMedicines: [],
      followUps: [],
      continuePreviousMedications: false,
    },
    sourceText: '',
    fridgePdf: null,
  };
}

export function generatedBundle(
  id: PatientBundle['id'],
  language: PatientLanguage,
  diagnosis: string,
  sourceText: string,
  plan: Extract<PlanGeneration, { status: 'ready' }>,
): PatientBundle {
  const carePlan = plan.carePlan;
  const hasStructuredCarePlan = carePlan ? hasAnyStructuredField(carePlan) : false;
  const diagnosisSummary = carePlan
    ? normalizeDiagnosisSummary(carePlan, diagnosis)
    : { text: diagnosis, source_quote: '' };
  const medications = carePlan ? normalizeMedications(carePlan.medications) : [];
  const warnings = carePlan ? normalizeWarnings(carePlan.warnings) : [];
  const followUps = carePlan
    ? normalizeFollowUps(carePlan.followUps ?? carePlan.follow_ups)
    : [];
  const lifestyleAdvice = carePlan
    ? normalizeQuotedList(carePlan.lifestyleAdvice ?? carePlan.lifestyle_advice)
    : [];
  const activity = carePlan ? normalizeQuotedList(carePlan.activity) : [];
  const instructions = carePlan ? normalizeQuotedList(carePlan.instructions) : [];
  const diet = carePlan ? normalizeQuotedList(carePlan.diet) : [];
  const stopMedicines = carePlan
    ? normalizeQuotedList(carePlan.stopMedicines ?? carePlan.stop_medicines)
    : [];
  const woundCare = carePlan
    ? normalizeQuotedList(carePlan.woundCare ?? carePlan.wound_care)
    : [];
  const otherAdvice = carePlan
    ? normalizeQuotedList(carePlan.otherAdvice ?? carePlan.other_advice)
    : [];
  const allergies = carePlan ? normalizeQuotedList(carePlan.allergies) : [];
  const restrictions = carePlan ? normalizeQuotedList(carePlan.restrictions) : [];
  const conditionOnDischarge = carePlan
    ? normalizeQuotedList(carePlan.conditionOnDischarge ?? carePlan.condition_on_discharge)
    : [];
  const continuePreviousMedications = Boolean(
    carePlan?.continuePreviousMedications ?? carePlan?.continue_previous_medications,
  );
  const planIssuedDate = cleanOptionalString(carePlan?.planIssuedDate ?? carePlan?.plan_issued_date);

  return {
    id,
    language,
    review: { verified: true, flags: [], reviewer: null, timestamp: null },
    diagnosisSummary,
    medications,
    warnings,
    followUps,
    lifestyleAdvice,
    activity,
    instructions,
    diet,
    stopMedicines,
    woundCare,
    otherAdvice,
    allergies,
    restrictions,
    conditionOnDischarge,
    continuePreviousMedications,
    hasStructuredCarePlan,
    planIssuedDate,
    patientText: language === 'te' ? plan.telugu : plan.english,
    patientTextEn: plan.english,
    patientTextTe: plan.telugu,
    timetable: plan.timetable,
    sourceText,
    fridgePdf: plan.pdf,
    fridgeSheet: {
      title: 'Fridge sheet',
      diagnosis: diagnosisSummary.text,
      medicines: plan.timetable,
      warnings: warnings.map((item) => item.text),
      stopMedicines,
      followUps,
      continuePreviousMedications,
    },
  };
}

export function resolvePatientBundleForAccount(
  id: PatientDataId | null,
  accounts: readonly DemoAccount[],
  base: PatientBundle | undefined,
): PatientBundle | undefined {
  if (!id) return undefined;
  const account = accounts.find((item) => item.dataId === id);
  if (!account) return undefined;

  const plan = account.generation;
  if (plan?.status === 'ready') {
    return generatedBundle(
      id,
      account.language,
      account.diagnosis ?? base?.diagnosisSummary.text ?? account.name,
      base?.sourceText ?? '',
      plan,
    );
  }
  if (plan?.status === 'failed') {
    return heldPatientBundle(id, account.language, plan.flags ?? []);
  }
  if (base) {
    return {
      ...base,
      hasStructuredCarePlan:
        typeof base.hasStructuredCarePlan === 'boolean'
          ? base.hasStructuredCarePlan
          : hasBundledStructuredFields(base),
    };
  }
  return heldPatientBundle(id, account.language, []);
}

export interface RefreshAccountsOutcome {
  accounts: DemoAccount[];
  refreshedCurrentUser: DemoAccount | null | undefined;
  syncStatus: AccountSyncStatus;
  serverCreatedCount: number;
  error: string | null;
}

export async function refreshAccountsState(
  previousAccounts: readonly DemoAccount[],
  currentPatientId: PatientDataId | null,
  fetcher: () => Promise<DemoAccount[] | PatientSyncResult>,
  mergeAccounts: (serverAccounts: readonly DemoAccount[]) => DemoAccount[],
): Promise<RefreshAccountsOutcome> {
  try {
    const loaded = await fetcher();
    const isSyncResult = !Array.isArray(loaded);
    const merged = isSyncResult ? mergeAccounts(loaded.accounts) : mergeAccounts(loaded);
    const serverCreatedCount = merged.filter((account) => account.isCreated).length;
    const syncStatus: AccountSyncStatus = isSyncResult
      ? loaded.status
      : serverCreatedCount > 0
        ? 'synced'
        : 'empty';
    const refreshedCurrentUser = currentPatientId
      ? merged.find((account) => account.dataId === currentPatientId) ?? null
      : undefined;
    return {
      accounts: merged,
      refreshedCurrentUser,
      syncStatus,
      serverCreatedCount: isSyncResult ? loaded.serverCreatedCount : serverCreatedCount,
      error: null,
    };
  } catch (error) {
    return {
      accounts: [...previousAccounts],
      refreshedCurrentUser: undefined,
      syncStatus: 'error',
      serverCreatedCount: previousAccounts.filter((account) => account.isCreated).length,
      error: error instanceof Error ? error.message : String(error),
    };
  }
}
