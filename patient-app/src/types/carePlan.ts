import type { PatientDataId, PatientLanguage } from '../demoAccounts';

export interface QuotedText {
  text: string;
  source_quote: string;
}

export interface WarningItem extends QuotedText {
  diagnostic?: boolean;
}

export type TimingSource =
  | 'explicit_clock'
  | 'clinician_confirmed'
  | 'explicit_period'
  | 'inferred'
  | 'as_needed'
  | 'unmapped';

export interface Medication {
  name: string;
  dose: string | null;
  frequency: string | null;
  duration_days: number | null;
  duration_text: string | null;
  route: string | null;
  with_food: boolean | null;
  source_quote: string;
  plain_language_purpose?: string | null;
  explicit_times?: string[];
  confirmed_times?: string[];
  confirmed_times_by?: string | null;
  confirmed_times_at?: string | null;
  timing_source?: TimingSource;
  start_date?: string | null;
  end_date?: string | null;
}

export interface FollowUp {
  instruction: string;
  when: string | null;
  bring?: string[];
  source_quote: string;
}

export interface TimetableEntry {
  medicine: string;
  dose: string;
  frequency: string;
  duration: string;
  slots: {
    morning: string;
    afternoon: string;
    night: string;
    asNeeded: string;
  } | null;
  explicitTimes?: string[];
  confirmedTimes?: string[];
  confirmedTimesBy?: string | null;
  confirmedTimesAt?: string | null;
  timingSource?: TimingSource;
  startDate?: string | null;
  endDate?: string | null;
}

export interface FridgeSheetData {
  title: string;
  diagnosis: string;
  medicines: TimetableEntry[];
  warnings: string[];
  stopMedicines: QuotedText[];
  followUps: FollowUp[];
  continuePreviousMedications: boolean;
}

/**
 * Optional structured care-plan payload expected when the backend extends
 * GET /api/patients to include structured CarePlan fields alongside prose.
 */
export interface BackendCarePlan {
  diagnosis_summary?: QuotedText;
  diagnosisSummary?: QuotedText;
  medications?: Medication[];
  warnings?: WarningItem[];
  follow_ups?: FollowUp[];
  followUps?: FollowUp[];
  lifestyle_advice?: QuotedText[];
  lifestyleAdvice?: QuotedText[];
  activity?: (QuotedText | string)[];
  instructions?: QuotedText[];
  condition_on_discharge?: QuotedText[];
  conditionOnDischarge?: QuotedText[];
  diet?: (QuotedText | string)[];
  stop_medicines?: QuotedText[];
  stopMedicines?: QuotedText[];
  wound_care?: (QuotedText | string)[];
  woundCare?: (QuotedText | string)[];
  other_advice?: (QuotedText | string)[];
  otherAdvice?: (QuotedText | string)[];
  allergies?: (QuotedText | string)[];
  restrictions?: (QuotedText | string)[];
  continue_previous_medications?: boolean;
  continuePreviousMedications?: boolean;
  plan_issued_date?: string | null;
  planIssuedDate?: string | null;
}

export interface PatientBundle {
  id: PatientDataId;
  language: PatientLanguage;
  review: {
    verified: boolean;
    flags: string[];
    reviewer: string | null;
    timestamp: string | null;
  };
  diagnosisSummary: QuotedText;
  medications: Medication[];
  warnings: WarningItem[];
  followUps: FollowUp[];
  lifestyleAdvice: QuotedText[];
  activity?: QuotedText[];
  instructions: QuotedText[];
  diet: QuotedText[];
  stopMedicines: QuotedText[];
  woundCare: QuotedText[];
  otherAdvice?: QuotedText[];
  allergies?: QuotedText[];
  restrictions?: QuotedText[];
  conditionOnDischarge?: QuotedText[];
  continuePreviousMedications: boolean;
  hasStructuredCarePlan?: boolean;
  planIssuedDate?: string | null;
  patientText: string;
  patientTextEn?: string;
  patientTextTe?: string;
  timetable: TimetableEntry[];
  fridgeSheet: FridgeSheetData;
  sourceText: string;
  fridgePdf: string | null;
}
