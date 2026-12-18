import type { PatientLanguage } from './demoAccounts';
import type { FollowUp, Medication, PatientBundle, QuotedText } from './types/carePlan';

export interface PlanScreenCopy {
  heading: string;
  subheading: string;
  noPlanTitle: string;
  noPlanBody: string;
  missingTeBody: string;
  diagnosis: string;
  medicines: string;
  explicitTimes: string;
  confirmedTimes: string;
  withFood: string;
  withoutFood: string;
  allergies: string;
  restrictions: string;
  stopMedicines: string;
  previousMedicines: string;
  previousMedicinesBody: string;
  warnings: string;
  followUp: string;
  bring: string;
  woundCare: string;
  diet: string;
  activityLifestyle: string;
  instructions: string;
  otherAdvice: string;
  conditionOnDischarge: string;
  durationDays: (days: number) => string;
  fromDate: (start: string) => string;
  dateRange: (start: string, end: string) => string;
}

export const PLAN_SCREEN_COPY: Record<PatientLanguage, PlanScreenCopy> = {
  en: {
    heading: 'Your plan',
    subheading: 'Your discharge care plan',
    noPlanTitle: 'Plan',
    noPlanBody: 'No verified plan is available for this account.',
    missingTeBody:
      'ఈ బండిల్‌లో తెలుగు ప్రణాళిక లేదు. Englishలో చూపించడానికి English ఎంచుకోండి.',
    diagnosis: 'Diagnosis',
    medicines: 'Your medicines',
    explicitTimes: 'Explicit times',
    confirmedTimes: 'Clinician-confirmed times',
    withFood: 'Take with food',
    withoutFood: 'Take without food',
    allergies: 'Allergies',
    restrictions: 'Restrictions',
    stopMedicines: 'Medicines to stop',
    previousMedicines: 'Previous medicines',
    previousMedicinesBody: 'Continue the medicines you were already taking as before.',
    warnings: 'When to get help',
    followUp: 'Follow-up',
    bring: 'Bring',
    woundCare: 'Wound care',
    diet: 'Diet',
    activityLifestyle: 'Activity & lifestyle',
    instructions: 'General instructions',
    otherAdvice: 'Other advice',
    conditionOnDischarge: 'Condition on discharge',
    durationDays: (days) => `For ${days} days`,
    fromDate: (start) => `From ${start}`,
    dateRange: (start, end) => `${start} to ${end}`,
  },
  te: {
    heading: 'మీ ప్రణాళిక',
    subheading: 'డిశ్చార్జ్ తర్వాత మీ సంరక్షణ ప్రణాళిక',
    noPlanTitle: 'మీ ప్రణాళిక',
    noPlanBody: 'ఈ ఖాతాకు నిర్ధారించిన ప్రణాళిక లేదు.',
    missingTeBody:
      'ఈ బండిల్‌లో తెలుగు ప్రణాళిక లేదు. Englishలో చూపించడానికి English ఎంచుకోండి.',
    diagnosis: 'రోగనిర్ధారణ',
    medicines: 'మీ మందులు',
    explicitTimes: 'నిర్దిష్ట సమయాలు',
    confirmedTimes: 'వైద్యులు నిర్ధారించిన సమయాలు',
    withFood: 'భోజనంతో తీసుకోండి',
    withoutFood: 'భోజనం లేకుండా తీసుకోండి',
    allergies: 'అలెర్జీలు',
    restrictions: 'నియంత్రణలు',
    stopMedicines: 'ఆపాల్సిన మందులు',
    previousMedicines: 'మునుపటి మందులు',
    previousMedicinesBody: 'ఇప్పటికే వాడుతున్న మందులను మునుపటిలాగే కొనసాగించండి.',
    warnings: 'జాగ్రత్తగా ఉండండి',
    followUp: 'తదుపరి సందర్శన',
    bring: 'తీసుకురావాల్సినవి',
    woundCare: 'గాయం సంరక్షణ',
    diet: 'ఆహారం',
    activityLifestyle: 'కార్యకలాపాలు & జీవనశైలి',
    instructions: 'సాధారణ సూచనలు',
    otherAdvice: 'ఇతర సూచనలు',
    conditionOnDischarge: 'డిశ్చార్జ్ సమయంలో స్థితి',
    durationDays: (days) => `${days} రోజులు`,
    fromDate: (start) => `${start} నుండి`,
    dateRange: (start, end) => `${start} నుండి ${end}`,
  },
};

export interface DailyHabitLine {
  hasDietPrefix: boolean;
  text: string;
}

export interface TeluguRenderSections {
  diagnosis: string;
  diagnosisFallback: string;
  medications: string[];
  stopMedicines: string[];
  allergies: string[];
  restrictions: string[];
  warnings: string[];
  instructions: string[];
  woundCare: string[];
  otherAdvice: string[];
  followUps: string[];
  followUpBrings: (string | undefined)[];
  diet: string[];
  lifestyleAdvice: string[];
  dailyHabits: DailyHabitLine[];
  conditionOnDischarge: string[];
}

const TE_SECTION_HEADINGS: readonly { heading: string; key: keyof Omit<TeluguRenderSections, 'diagnosis' | 'diagnosisFallback' | 'diet' | 'lifestyleAdvice' | 'followUpBrings' | 'dailyHabits'> | 'dailyHabits' }[] = [
  { heading: 'మీ మందులు', key: 'medications' },
  { heading: 'ఆపాల్సిన మందులు', key: 'stopMedicines' },
  { heading: 'అలెర్జీలు', key: 'allergies' },
  { heading: 'నియంత్రణలు', key: 'restrictions' },
  { heading: 'మునుపటి మందులు', key: 'instructions' }, // tracked only as boundary marker
  { heading: 'జాగ్రత్తగా ఉండండి', key: 'warnings' },
  { heading: 'సూచనలు', key: 'instructions' },
  { heading: 'గాయం సంరక్షణ', key: 'woundCare' },
  { heading: 'ఇతర సూచనలు', key: 'otherAdvice' },
  { heading: 'తదుపరి సందర్శన', key: 'followUps' },
  { heading: 'రోజువారీ అలవాట్లు', key: 'dailyHabits' },
  { heading: 'డిశ్చార్జ్ సమయంలో', key: 'conditionOnDischarge' },
];

/**
 * Extract sections emitted by `src/medplain/render_telugu.py` using its fixed Telugu headings.
 * Never fabricates translations or infers missing items.
 */
export function extractTeluguRenderSections(patientTextTe: string | undefined): TeluguRenderSections {
  const result: TeluguRenderSections = {
    diagnosis: '',
    diagnosisFallback: '',
    medications: [],
    stopMedicines: [],
    allergies: [],
    restrictions: [],
    warnings: [],
    instructions: [],
    woundCare: [],
    otherAdvice: [],
    followUps: [],
    followUpBrings: [],
    diet: [],
    lifestyleAdvice: [],
    dailyHabits: [],
    conditionOnDischarge: [],
  };
  if (!patientTextTe) return result;

  type SectionState =
    | keyof Omit<TeluguRenderSections, 'diet' | 'lifestyleAdvice' | 'followUpBrings' | 'dailyHabits'>
    | 'dailyHabits'
    | 'skipContinue';
  let current: SectionState | null = null;
  let lastDailyTarget: 'diet' | 'lifestyleAdvice' | null = null;
  const followUpItems: string[] = [];

  for (const rawLine of patientTextTe.split(/\r?\n/)) {
    const trimmed = rawLine.trim();
    if (!trimmed) continue;

    if (trimmed.startsWith('మీ ఆరోగ్యం:')) {
      result.diagnosis = trimmed.slice('మీ ఆరోగ్యం:'.length).trim();
      current = 'diagnosis';
      lastDailyTarget = null;
      continue;
    }

    if (trimmed === 'మునుపటి మందులు') {
      current = 'skipContinue';
      lastDailyTarget = null;
      continue;
    }

    const matchedHeading = TE_SECTION_HEADINGS.find((entry) => entry.heading === trimmed);
    if (matchedHeading) {
      current = matchedHeading.key;
      lastDailyTarget = null;
      continue;
    }

    if (current === 'skipContinue') continue;

    if (current === null || current === 'diagnosisFallback') {
      const cleanTopLine = trimmed.startsWith('- ') ? trimmed.slice(2).trim() : trimmed;
      result.diagnosisFallback = result.diagnosisFallback
        ? `${result.diagnosisFallback} ${cleanTopLine}`.trim()
        : cleanTopLine;
      current = 'diagnosisFallback';
      continue;
    }

    if (current === 'diagnosis') {
      result.diagnosis = result.diagnosis ? `${result.diagnosis} ${trimmed}`.trim() : trimmed;
      continue;
    }

    const isBullet = trimmed.startsWith('- ');
    const cleanBullet = isBullet ? trimmed.slice(2).trim() : trimmed;

    if (current === 'dailyHabits') {
      if (isBullet || lastDailyTarget === null) {
        if (cleanBullet.startsWith('ఆహారం:')) {
          const dietText = cleanBullet.slice('ఆహారం:'.length).trim();
          result.diet.push(dietText);
          result.dailyHabits.push({ hasDietPrefix: true, text: dietText });
          lastDailyTarget = 'diet';
        } else {
          result.lifestyleAdvice.push(cleanBullet);
          result.dailyHabits.push({ hasDietPrefix: false, text: cleanBullet });
          lastDailyTarget = 'lifestyleAdvice';
        }
      } else if (result.dailyHabits.length > 0) {
        const lastHabit = result.dailyHabits[result.dailyHabits.length - 1];
        lastHabit.text = `${lastHabit.text} ${cleanBullet}`.trim();
        if (lastDailyTarget === 'diet' && result.diet.length > 0) {
          result.diet[result.diet.length - 1] = `${result.diet[result.diet.length - 1]} ${cleanBullet}`.trim();
        } else if (result.lifestyleAdvice.length > 0) {
          result.lifestyleAdvice[result.lifestyleAdvice.length - 1] =
            `${result.lifestyleAdvice[result.lifestyleAdvice.length - 1]} ${cleanBullet}`.trim();
        }
      }
      continue;
    }

    if (current === 'followUps') {
      if (cleanBullet.startsWith('తీసుకురావాల్సినవి:')) {
        const bringValue = cleanBullet.slice('తీసుకురావాల్సినవి:'.length).trim();
        if (followUpItems.length > 0 && bringValue) {
          result.followUpBrings[followUpItems.length - 1] = bringValue;
        }
        continue;
      }
      if (isBullet) {
        followUpItems.push(cleanBullet);
      } else if (followUpItems.length > 0) {
        followUpItems[followUpItems.length - 1] = `${followUpItems[followUpItems.length - 1]} ${cleanBullet}`.trim();
      } else {
        followUpItems.push(cleanBullet);
      }
      continue;
    }

    if (isBullet || result[current].length === 0) {
      result[current].push(cleanBullet);
    } else {
      result[current][result[current].length - 1] = `${result[current][result[current].length - 1]} ${cleanBullet}`.trim();
    }
  }

  result.followUps = followUpItems;
  return result;
}

export interface PresentedMedicationItem {
  key: string;
  name: string;
  translatedSummary: string | null;
  purpose: string | null;
  regimenSummary: string | null;
  explicitTimesText: string | null;
  confirmedTimesText: string | null;
  durationText: string | null;
  dateWindowText: string | null;
  foodGuidanceText: string | null;
}

export interface PresentedFollowUpItem {
  key: string;
  primaryText: string;
  bringText: string | null;
}

export interface PresentedTextItem {
  key: string;
  text: string;
}

export interface StructuredPlanPresentation {
  copy: PlanScreenCopy;
  diagnosisText: string;
  medications: PresentedMedicationItem[];
  allergies: PresentedTextItem[];
  restrictions: PresentedTextItem[];
  stopMedicines: PresentedTextItem[];
  continuePreviousMedications: boolean;
  warnings: PresentedTextItem[];
  followUps: PresentedFollowUpItem[];
  woundCare: PresentedTextItem[];
  diet: PresentedTextItem[];
  activityAndLifestyle: PresentedTextItem[];
  instructions: PresentedTextItem[];
  otherAdvice: PresentedTextItem[];
  conditionOnDischarge: PresentedTextItem[];
}

function normalizeComparisonText(value: string): string {
  return value
    .replace(/^\s*(?:[-*•]|\d+[.)])\s*/, '')
    .replace(/\s+/g, ' ')
    .trim()
    .toLowerCase();
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function matchesQuotedText(candidateText: string, item: QuotedText): boolean {
  const normalizedCandidate = normalizeComparisonText(candidateText);
  if (!normalizedCandidate) return false;
  if (normalizedCandidate === normalizeComparisonText(item.text)) {
    return true;
  }
  return Boolean(item.source_quote) && normalizedCandidate === normalizeComparisonText(item.source_quote);
}

function medicineNameInLine(medicineName: string, line: string): boolean {
  const normalizedName = medicineName.replace(/\s+/g, ' ').trim();
  const normalizedLine = line.replace(/\s+/g, ' ').trim();
  if (!normalizedName || !normalizedLine) return false;
  const pattern = new RegExp(`(^|[^A-Za-z0-9])${escapeRegExp(normalizedName)}($|[^A-Za-z0-9])`, 'i');
  return pattern.test(normalizedLine);
}

function summaryIncludesDuration(translatedSummary: string, medicine: Medication): boolean {
  const normalizedLine = normalizeComparisonText(translatedSummary);
  if (/(?:రోజు|వార|నెల)/.test(normalizedLine)) {
    return true;
  }
  if (medicine.duration_text) {
    const normalizedDuration = normalizeComparisonText(medicine.duration_text);
    if (normalizedDuration && normalizedLine.includes(normalizedDuration)) {
      return true;
    }
  }
  if (medicine.duration_days !== null) {
    const englishDays = new RegExp(`\\b${medicine.duration_days}\\s*days?\\b`, 'i');
    if (englishDays.test(normalizedLine)) {
      return true;
    }
  }
  return false;
}

function buildMedicationItem(
  medicine: Medication,
  index: number,
  language: PatientLanguage,
  copy: PlanScreenCopy,
  translatedLine: string | undefined,
): PresentedMedicationItem {
  const rawDurationText =
    language === 'te'
      ? medicine.duration_days !== null
        ? copy.durationDays(medicine.duration_days)
        : medicine.duration_text
      : medicine.duration_text ??
        (medicine.duration_days !== null ? copy.durationDays(medicine.duration_days) : null);
  const foodGuidanceText =
    medicine.with_food === true
      ? copy.withFood
      : medicine.with_food === false
        ? copy.withoutFood
        : null;
  const dateWindowText =
    medicine.start_date && medicine.end_date
      ? copy.dateRange(medicine.start_date, medicine.end_date)
      : medicine.start_date
        ? copy.fromDate(medicine.start_date)
        : null;
  const explicitTimesText = medicine.explicit_times?.length
    ? `${copy.explicitTimes}: ${medicine.explicit_times.join(', ')}`
    : null;
  const isAsNeeded =
    medicine.timing_source === 'as_needed' ||
    /\b(?:sos|p\.?\s*r\.?\s*n\.?|as\s+needed)\b/i.test(medicine.frequency ?? '');
  const confirmedTimesText =
    !isAsNeeded && medicine.confirmed_times?.length
      ? `${copy.confirmedTimes}: ${medicine.confirmed_times.join(', ')}`
      : null;
  const regimenParts = [medicine.dose, medicine.route, medicine.frequency].filter(
    (part): part is string => Boolean(part),
  );

  if (language === 'te' && translatedLine) {
    const durationText = summaryIncludesDuration(translatedLine, medicine) ? null : rawDurationText;
    return {
      key: `${index}-${medicine.name}-${medicine.source_quote}`,
      name: medicine.name,
      translatedSummary: translatedLine,
      purpose: null,
      regimenSummary: regimenParts.length ? regimenParts.join(' · ') : null,
      explicitTimesText,
      confirmedTimesText,
      durationText,
      dateWindowText,
      foodGuidanceText,
    };
  }

  return {
    key: `${index}-${medicine.name}-${medicine.source_quote}`,
    name: medicine.name,
    translatedSummary: null,
    purpose: medicine.plain_language_purpose ?? null,
    regimenSummary: regimenParts.length ? regimenParts.join(' · ') : null,
    explicitTimesText,
    confirmedTimesText,
    durationText: rawDurationText,
    dateWindowText,
    foodGuidanceText,
  };
}

function pairMedicationTranslations(
  medications: readonly Medication[],
  translatedMedications: readonly string[],
  language: PatientLanguage,
): (string | undefined)[] {
  if (language !== 'te' || translatedMedications.length !== medications.length) {
    return [];
  }
  return medications.map((med, index) => {
    const candidate = translatedMedications[index]?.trim();
    if (!candidate) return undefined;
    return medicineNameInLine(med.name, candidate) ? candidate : undefined;
  });
}

function partitionDailyHabits(
  dailyHabits: readonly DailyHabitLine[],
  dietItems: readonly QuotedText[],
  lifestyleItems: readonly QuotedText[],
): { dietLines: string[]; lifestyleLines: string[] } {
  const expectedDiet = dietItems.length;
  const expectedLifestyle = lifestyleItems.length;

  if (dailyHabits.length === expectedDiet + expectedLifestyle) {
    const tailHasDietPrefix = dailyHabits.slice(expectedDiet).some((entry) => entry.hasDietPrefix);
    const headMatchesLifestyle = dailyHabits.slice(0, expectedDiet).some(
      (entry, idx) =>
        !entry.hasDietPrefix &&
        !matchesQuotedText(entry.text, dietItems[idx]) &&
        lifestyleItems.some((advice) => matchesQuotedText(entry.text, advice)),
    );
    if (!tailHasDietPrefix && !headMatchesLifestyle) {
      return {
        dietLines: dailyHabits.slice(0, expectedDiet).map((entry) => entry.text),
        lifestyleLines: dailyHabits.slice(expectedDiet).map((entry) => entry.text),
      };
    }
  }

  const dietLines: string[] = [];
  const lifestyleLines: string[] = [];
  for (const entry of dailyHabits) {
    if (entry.hasDietPrefix || dietItems.some((diet) => matchesQuotedText(entry.text, diet))) {
      dietLines.push(entry.text);
    } else {
      lifestyleLines.push(entry.text);
    }
  }

  // Never let an unaccounted diet fallback line (missing `ఆహారం:` when source text differs) shift lifestyle advice.
  if (expectedDiet > 0 && dietLines.length !== expectedDiet) {
    return { dietLines, lifestyleLines: [] };
  }
  return { dietLines, lifestyleLines };
}

function pairQuotedItems(
  items: readonly QuotedText[],
  translatedList: readonly (string | undefined)[],
  language: PatientLanguage,
  keyPrefix: string,
): PresentedTextItem[] {
  const canUseTranslatedList =
    language === 'te' && translatedList.length === items.length;
  return items.map((item, index) => {
    const raw = item.text || item.source_quote;
    const translated = canUseTranslatedList ? translatedList[index]?.trim() : undefined;
    return {
      key: `${keyPrefix}-${index}-${item.source_quote || raw}`,
      text: translated || raw,
    };
  });
}

function pairFollowUps(
  followUps: readonly FollowUp[],
  translatedFollowUps: readonly string[],
  translatedBrings: readonly (string | undefined)[],
  language: PatientLanguage,
  copy: PlanScreenCopy,
): PresentedFollowUpItem[] {
  const canUseTranslatedList =
    language === 'te' && translatedFollowUps.length === followUps.length;
  return followUps.map((followUp, index) => {
    const englishLine = [followUp.when, followUp.instruction].filter(Boolean).join(' · ');
    const primaryText =
      canUseTranslatedList && translatedFollowUps[index]
        ? translatedFollowUps[index]
        : englishLine;
    const localizedBringValue =
      canUseTranslatedList && translatedBrings[index]
        ? translatedBrings[index]
        : followUp.bring && followUp.bring.length > 0
          ? followUp.bring.join(', ')
          : null;
    const bringText = localizedBringValue ? `${copy.bring}: ${localizedBringValue}` : null;
    return {
      key: `fu-${index}-${followUp.source_quote || englishLine}`,
      primaryText,
      bringText,
    };
  });
}

/**
 * Build structured presentation cards for English or Telugu when `hasStructuredCarePlan` is set.
 * Returns `null` for narrative-only bundled accounts to preserve backward compatibility.
 */
export function buildStructuredPlanPresentation(
  bundle: PatientBundle,
  language: PatientLanguage,
): StructuredPlanPresentation | null {
  if (!bundle.hasStructuredCarePlan) {
    return null;
  }

  const copy = PLAN_SCREEN_COPY[language];
  const teSections =
    language === 'te' ? extractTeluguRenderSections(bundle.patientTextTe) : null;

  const patientWarnings = bundle.warnings.filter((warning) => warning.diagnostic !== true);
  const activityItems = bundle.activity ?? [];
  const generalInstructionItems = bundle.instructions ?? [];
  const lifestyleItems = bundle.lifestyleAdvice ?? [];

  // Only pair rendered Telugu `సూచనలు` lines when no split happened between activity and instructions.
  const canPairActivityFromInstructions =
    Boolean(teSections) &&
    generalInstructionItems.length === 0 &&
    teSections!.instructions.length === activityItems.length;
  const canPairGeneralInstructions =
    Boolean(teSections) &&
    activityItems.length === 0 &&
    teSections!.instructions.length === generalInstructionItems.length;

  const pairedActivity = pairQuotedItems(
    activityItems,
    canPairActivityFromInstructions && teSections ? teSections.instructions : [],
    language,
    'activity',
  );
  const { dietLines, lifestyleLines } = teSections
    ? partitionDailyHabits(teSections.dailyHabits, bundle.diet, lifestyleItems)
    : { dietLines: [], lifestyleLines: [] };
  const pairedLifestyle = pairQuotedItems(
    lifestyleItems,
    lifestyleLines,
    language,
    'lifestyle',
  );
  const pairedMedTranslations = pairMedicationTranslations(
    bundle.medications,
    teSections ? teSections.medications : [],
    language,
  );
  const diagnosisText =
    language === 'te'
      ? teSections?.diagnosis || bundle.diagnosisSummary.text || teSections?.diagnosisFallback || ''
      : bundle.diagnosisSummary.text;

  return {
    copy,
    diagnosisText,
    medications: bundle.medications.map((med, index) =>
      buildMedicationItem(
        med,
        index,
        language,
        copy,
        pairedMedTranslations[index],
      ),
    ),
    allergies: pairQuotedItems(
      bundle.allergies ?? [],
      teSections ? teSections.allergies : [],
      language,
      'allergy',
    ),
    restrictions: pairQuotedItems(
      bundle.restrictions ?? [],
      teSections ? teSections.restrictions : [],
      language,
      'restriction',
    ),
    stopMedicines: pairQuotedItems(
      bundle.stopMedicines,
      teSections ? teSections.stopMedicines : [],
      language,
      'stop',
    ),
    continuePreviousMedications: bundle.continuePreviousMedications,
    warnings: pairQuotedItems(
      patientWarnings,
      teSections ? teSections.warnings : [],
      language,
      'warning',
    ),
    followUps: pairFollowUps(
      bundle.followUps,
      teSections ? teSections.followUps : [],
      teSections ? teSections.followUpBrings : [],
      language,
      copy,
    ),
    woundCare: pairQuotedItems(
      bundle.woundCare,
      teSections ? teSections.woundCare : [],
      language,
      'wound',
    ),
    diet: pairQuotedItems(
      bundle.diet,
      dietLines,
      language,
      'diet',
    ),
    activityAndLifestyle: [...pairedActivity, ...pairedLifestyle],
    instructions: pairQuotedItems(
      generalInstructionItems,
      canPairGeneralInstructions && teSections ? teSections.instructions : [],
      language,
      'inst',
    ),
    otherAdvice: pairQuotedItems(
      bundle.otherAdvice ?? [],
      teSections ? teSections.otherAdvice : [],
      language,
      'other',
    ),
    conditionOnDischarge: pairQuotedItems(
      bundle.conditionOnDischarge ?? [],
      teSections ? teSections.conditionOnDischarge : [],
      language,
      'cond',
    ),
  };
}
