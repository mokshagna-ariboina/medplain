import type { PatientDataId, PatientLanguage } from './demoAccounts';
import type { PatientBundle, TimingSource } from './types/carePlan';

export const MEDPLAN_NOTIFICATION_CHANNEL_ID = 'medplan-reminders';
export const MEDPLAN_NOTIFICATION_ID_PREFIX = 'medplan-reminder:';
export const MAX_FINITE_SCHEDULE_DAYS = 14;
export const MAX_SCHEDULED_TRIGGERS = 48;

export type NotificationPlanStatus =
  | 'no_plan'
  | 'held'
  | 'opt_out'
  | 'no_eligible_times'
  | 'ready';

export interface PlannedNotificationTrigger {
  identifier: string;
  kind: 'daily' | 'date';
  hour: number;
  minute: number;
  /** Local ISO date YYYY-MM-DD when kind === 'date', else null for recurring daily. */
  dateKey: string | null;
  timeText: string;
  title: string;
  body: string;
  data: {
    url: '/(tabs)/timetable';
    patientId: PatientDataId;
    signatureKey: string;
  };
}

export interface NotificationPlanSummary {
  status: NotificationPlanStatus;
  triggers: PlannedNotificationTrigger[];
  eligibleMedicinesCount: number;
  excludedAsNeededCount: number;
  missingExplicitTimeCount: number;
  expiredCount: number;
  signature: string;
}

const AS_NEEDED_RE = /\b(?:sos|p\.?\s*r\.?\s*n\.?|as\s+needed)\b/i;
const HH_MM_RE = /^([01]\d|2[0-3]):([0-5]\d)$/;

export function formatLocalDateKey(date: Date): string {
  const year = String(date.getFullYear()).padStart(4, '0');
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
}

export function getLocalTimezoneKey(now: Date = new Date()): string {
  let zone = '';
  try {
    zone = Intl.DateTimeFormat().resolvedOptions().timeZone || '';
  } catch {
    zone = '';
  }
  return `${zone}@offset=${now.getTimezoneOffset()}`;
}

export function parseLocalDateKey(dateKey: string): { year: number; month: number; day: number } | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(dateKey);
  if (!match) return null;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const probe = new Date(year, month - 1, day);
  if (
    probe.getFullYear() !== year ||
    probe.getMonth() !== month - 1 ||
    probe.getDate() !== day
  ) {
    return null;
  }
  return { year, month, day };
}

export function addDaysToLocalDateKey(dateKey: string, days: number): string | null {
  const parts = parseLocalDateKey(dateKey);
  if (!parts) return null;
  const d = new Date(parts.year, parts.month - 1, parts.day + days);
  return formatLocalDateKey(d);
}

export function buildLocalTriggerDate(dateKey: string, hour: number, minute: number): Date {
  const parts = parseLocalDateKey(dateKey);
  if (!parts) {
    throw new Error(`Invalid local date key: ${dateKey}`);
  }
  return new Date(parts.year, parts.month - 1, parts.day, hour, minute, 0, 0);
}

function localizedGenericCopy(language: PatientLanguage): { title: string; body: string } {
  // Never place medication names, doses, or diagnoses on lock-screen notifications.
  if (language === 'te') {
    return {
      title: 'MedPlan మందుల రిమైండర్',
      body: 'మీ విడుదల చేసిన మందుల సమయాలను MedPlan యాప్‌లో చూడండి.',
    };
  }
  return {
    title: 'MedPlan medication reminder',
    body: 'Time to check your released medicine timetable in MedPlan.',
  };
}

interface CandidateMedicine {
  frequency: string;
  explicitTimes: string[];
  confirmedTimes: string[];
  timingSource?: TimingSource;
  startDate: string | null;
  endDate: string | null;
  durationDays: number | null;
}

function extractCandidates(bundle: PatientBundle): CandidateMedicine[] {
  if (bundle.medications.length > 0) {
    return bundle.medications.map((med, index) => {
      const timetableItem = bundle.timetable[index];
      const frequency = (med.frequency ?? timetableItem?.frequency ?? '').trim();
      const explicitTimes =
        med.explicit_times ?? timetableItem?.explicitTimes ?? [];
      const confirmedTimes =
        med.confirmed_times ?? timetableItem?.confirmedTimes ?? [];
      return {
        frequency,
        explicitTimes,
        confirmedTimes,
        timingSource: med.timing_source ?? timetableItem?.timingSource,
        startDate: med.start_date ?? timetableItem?.startDate ?? bundle.planIssuedDate ?? null,
        endDate: med.end_date ?? timetableItem?.endDate ?? null,
        durationDays: med.duration_days,
      };
    });
  }

  return bundle.timetable.map((entry) => ({
    frequency: entry.frequency.trim(),
    explicitTimes: Array.isArray(entry.explicitTimes) ? entry.explicitTimes : [],
    confirmedTimes: Array.isArray(entry.confirmedTimes) ? entry.confirmedTimes : [],
    timingSource: entry.timingSource,
    startDate: entry.startDate ?? bundle.planIssuedDate ?? null,
    endDate: entry.endDate ?? null,
    durationDays: null,
  }));
}

interface ScheduledSlotSpec {
  kind: 'daily' | 'date';
  dateKey: string | null;
  hour: number;
  minute: number;
  timeText: string;
}

function addSlotIfAbsent(
  uniqueSlotMap: Map<string, ScheduledSlotSpec>,
  slotKey: string,
  slot: ScheduledSlotSpec,
): void {
  if (!uniqueSlotMap.has(slotKey)) {
    uniqueSlotMap.set(slotKey, slot);
  }
}

function collectCandidateNotificationSlots(
  med: CandidateMedicine,
  now: Date,
  todayKey: string,
  uniqueSlotMap: Map<string, ScheduledSlotSpec>,
): 'added' | 'as_needed' | 'missing_timing' | 'expired' {
  if (med.timingSource === 'as_needed' || AS_NEEDED_RE.test(med.frequency)) {
    return 'as_needed';
  }

  const validExplicitTimes = med.explicitTimes
    .map((t) => t.trim())
    .filter((t) => HH_MM_RE.test(t));
  const validConfirmedTimes = med.confirmedTimes
    .map((t) => t.trim())
    .filter((t) => HH_MM_RE.test(t));

  // Only explicit_clock or clinician_confirmed entries may produce scheduled reminders.
  // Never infer clock times from OD, BD, TDS, meal periods, or unmapped schedules.
  let validTimes: string[] = [];
  if (med.timingSource === 'clinician_confirmed') {
    validTimes = validConfirmedTimes;
  } else if (med.timingSource === 'explicit_clock') {
    validTimes = validExplicitTimes;
  } else if (med.timingSource === undefined) {
    validTimes = validConfirmedTimes.length > 0 ? validConfirmedTimes : validExplicitTimes;
  }
  if (validTimes.length === 0) {
    return 'missing_timing';
  }

  const effectiveStart =
    med.startDate && parseLocalDateKey(med.startDate) ? med.startDate : null;
  let effectiveEnd = med.endDate && parseLocalDateKey(med.endDate) ? med.endDate : null;
  if (effectiveEnd === null && effectiveStart !== null && med.durationDays && med.durationDays > 0) {
    effectiveEnd = addDaysToLocalDateKey(effectiveStart, med.durationDays - 1);
  }

  if (effectiveEnd !== null && effectiveEnd < todayKey) {
    return 'expired';
  }

  // A course with durationDays needs a reliable start date; never invent one.
  if (effectiveStart === null && med.durationDays && med.durationDays > 0) {
    return 'missing_timing';
  }

  let addedAnyTrigger = false;
  const hasBoundedWindow =
    effectiveEnd !== null || (effectiveStart !== null && effectiveStart > todayKey);

  for (const timeText of validTimes) {
    const match = HH_MM_RE.exec(timeText);
    if (!match) continue;
    const hour = Number(match[1]);
    const minute = Number(match[2]);

    if (!hasBoundedWindow) {
      addSlotIfAbsent(uniqueSlotMap, `daily:${timeText}`, {
        kind: 'daily',
        dateKey: null,
        hour,
        minute,
        timeText,
      });
      addedAnyTrigger = true;
      continue;
    }

    const windowStart =
      effectiveStart !== null && effectiveStart > todayKey ? effectiveStart : todayKey;
    const horizonCap = addDaysToLocalDateKey(todayKey, MAX_FINITE_SCHEDULE_DAYS - 1) ?? windowStart;
    const windowEnd =
      effectiveEnd !== null && effectiveEnd < horizonCap ? effectiveEnd : horizonCap;

    if (windowStart > windowEnd) {
      continue;
    }
    let cursor: string | null = windowStart;
    while (cursor !== null && cursor <= windowEnd) {
      const triggerAt = buildLocalTriggerDate(cursor, hour, minute);
      if (triggerAt.getTime() > now.getTime()) {
        addSlotIfAbsent(uniqueSlotMap, `date:${cursor}:${timeText}`, {
          kind: 'date',
          dateKey: cursor,
          hour,
          minute,
          timeText,
        });
        addedAnyTrigger = true;
      }
      cursor = addDaysToLocalDateKey(cursor, 1);
    }
  }

  if (addedAnyTrigger) return 'added';
  return effectiveEnd === todayKey ? 'expired' : 'missing_timing';
}

/**
 * Derive conservative local medication reminders from a care-plan bundle.
 *
 * Safety invariants:
 * - Held / unverified plans produce 0 triggers.
 * - SOS / PRN / as-needed entries never produce fixed reminders.
 * - OD / BD / TDS / frequency labels without exact HH:MM clock times never infer times.
 * - Start dates, end dates, and durations are respected in the device's local timezone.
 * - Lock-screen notification content omits sensitive medicine and clinical details.
 */
export function buildNotificationPlan(
  bundle: PatientBundle | undefined,
  language: PatientLanguage,
  now: Date,
  optedIn: boolean,
): NotificationPlanSummary {
  if (!bundle) {
    return {
      status: 'no_plan',
      triggers: [],
      eligibleMedicinesCount: 0,
      excludedAsNeededCount: 0,
      missingExplicitTimeCount: 0,
      expiredCount: 0,
      signature: 'no_plan',
    };
  }

  if (!bundle.review.verified) {
    return {
      status: 'held',
      triggers: [],
      eligibleMedicinesCount: 0,
      excludedAsNeededCount: 0,
      missingExplicitTimeCount: 0,
      expiredCount: 0,
      signature: `held:${bundle.id}`,
    };
  }

  const todayKey = formatLocalDateKey(now);
  const copy = localizedGenericCopy(language);
  const candidates = extractCandidates(bundle);

  let eligibleMedicinesCount = 0;
  let excludedAsNeededCount = 0;
  let missingExplicitTimeCount = 0;
  let expiredCount = 0;
  const uniqueSlotMap = new Map<string, ScheduledSlotSpec>();

  for (const med of candidates) {
    const outcome = collectCandidateNotificationSlots(med, now, todayKey, uniqueSlotMap);
    if (outcome === 'added') eligibleMedicinesCount += 1;
    else if (outcome === 'as_needed') excludedAsNeededCount += 1;
    else if (outcome === 'expired') expiredCount += 1;
    else missingExplicitTimeCount += 1;
  }

  if (eligibleMedicinesCount === 0) {
    return {
      status: optedIn ? 'no_eligible_times' : 'opt_out',
      triggers: [],
      eligibleMedicinesCount: 0,
      excludedAsNeededCount,
      missingExplicitTimeCount,
      expiredCount,
      signature: `empty:${bundle.id}:${language}`,
    };
  }

  if (!optedIn) {
    return {
      status: 'opt_out',
      triggers: [],
      eligibleMedicinesCount,
      excludedAsNeededCount,
      missingExplicitTimeCount,
      expiredCount,
      signature: `opt_out:${bundle.id}`,
    };
  }

  const orderedSlots = [...uniqueSlotMap.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .slice(0, MAX_SCHEDULED_TRIGGERS);

  const timezoneKey = getLocalTimezoneKey(now);
  const signatureCore = orderedSlots.map(([key]) => key).join('|');
  const signature = `ready:${bundle.id}:${language}:${timezoneKey}:${signatureCore}`;

  const triggers: PlannedNotificationTrigger[] = orderedSlots.map(([slotKey, slot]) => ({
    identifier: `${MEDPLAN_NOTIFICATION_ID_PREFIX}${bundle.id}:${slotKey}`,
    kind: slot.kind,
    hour: slot.hour,
    minute: slot.minute,
    dateKey: slot.dateKey,
    timeText: slot.timeText,
    title: copy.title,
    body: copy.body,
    data: {
      url: '/(tabs)/timetable',
      patientId: bundle.id,
      signatureKey: slotKey,
    },
  }));

  return {
    status: 'ready',
    triggers,
    eligibleMedicinesCount,
    excludedAsNeededCount,
    missingExplicitTimeCount,
    expiredCount,
    signature,
  };
}

export type PermissionState = 'granted' | 'denied' | 'undetermined';

export interface NotificationScheduler {
  isSupported: () => boolean;
  getPermissionStatus: () => Promise<PermissionState>;
  requestPermission: () => Promise<'granted' | 'denied'>;
  ensureAndroidChannel: () => Promise<void>;
  schedule: (trigger: PlannedNotificationTrigger) => Promise<string>;
  cancelMany: (identifiers: readonly string[]) => Promise<void>;
  getScheduledMedplanIds: () => Promise<string[]>;
}

export interface NotificationStateStorage {
  getActiveRecord: () => Promise<ActiveScheduleRecord | null>;
  setActiveRecord: (record: ActiveScheduleRecord | null) => Promise<void>;
}

export interface ActiveScheduleRecord {
  patientId: PatientDataId;
  signature: string;
  scheduledIds: string[];
}

export type ReconcileResultStatus =
  | 'unsupported'
  | 'idle'
  | 'disabled_held'
  | 'disabled_opt_out'
  | 'permission_denied'
  | 'no_eligible_times'
  | 'scheduled';

export interface ReconcileOutcome {
  status: ReconcileResultStatus;
  reusedExisting: boolean;
  scheduledCount: number;
  plan: NotificationPlanSummary;
}

async function cancelTrackedAndExisting(
  scheduler: NotificationScheduler,
  storage: NotificationStateStorage,
): Promise<void> {
  const existingRecord = await storage.getActiveRecord();
  const osIds = await scheduler.getScheduledMedplanIds();
  const allToCancel = Array.from(
    new Set([
      ...(existingRecord?.scheduledIds ?? []),
      ...osIds.filter((id) => id.startsWith(MEDPLAN_NOTIFICATION_ID_PREFIX)),
    ]),
  );
  if (allToCancel.length > 0) {
    await scheduler.cancelMany(allToCancel);
  }
  if (existingRecord !== null) {
    await storage.setActiveRecord(null);
  }
}

export async function cancelAllMedplanNotifications(
  scheduler: NotificationScheduler,
  storage: NotificationStateStorage,
): Promise<void> {
  if (!scheduler.isSupported()) {
    await storage.setActiveRecord(null);
    return;
  }
  await cancelTrackedAndExisting(scheduler, storage);
}

/**
 * Idempotently synchronize local reminders with the current patient's active plan.
 * Cancels immediately on account change, sign-out, opt-out, plan hold/revocation, or denial.
 */
export async function reconcilePatientNotifications(
  scheduler: NotificationScheduler,
  storage: NotificationStateStorage,
  params: {
    bundle: PatientBundle | undefined;
    language: PatientLanguage;
    optedIn: boolean;
    now: Date;
    requestPermissionIfNeeded?: boolean;
  },
): Promise<ReconcileOutcome> {
  const plan = buildNotificationPlan(
    params.bundle,
    params.language,
    params.now,
    params.optedIn,
  );

  if (!scheduler.isSupported()) {
    await storage.setActiveRecord(null);
    return { status: 'unsupported', reusedExisting: false, scheduledCount: 0, plan };
  }

  if (plan.status === 'no_plan') {
    await cancelTrackedAndExisting(scheduler, storage);
    return { status: 'idle', reusedExisting: false, scheduledCount: 0, plan };
  }

  if (plan.status === 'held') {
    await cancelTrackedAndExisting(scheduler, storage);
    return { status: 'disabled_held', reusedExisting: false, scheduledCount: 0, plan };
  }

  if (!params.optedIn || plan.status === 'opt_out') {
    await cancelTrackedAndExisting(scheduler, storage);
    return { status: 'disabled_opt_out', reusedExisting: false, scheduledCount: 0, plan };
  }

  if (plan.status === 'no_eligible_times' || plan.triggers.length === 0) {
    await cancelTrackedAndExisting(scheduler, storage);
    return { status: 'no_eligible_times', reusedExisting: false, scheduledCount: 0, plan };
  }

  let permission = await scheduler.getPermissionStatus();
  if (permission !== 'granted' && params.requestPermissionIfNeeded) {
    permission = await scheduler.requestPermission();
  }
  if (permission !== 'granted') {
    await cancelTrackedAndExisting(scheduler, storage);
    return { status: 'permission_denied', reusedExisting: false, scheduledCount: 0, plan };
  }

  const active = await storage.getActiveRecord();
  const osIds = new Set(await scheduler.getScheduledMedplanIds());
  if (
    active &&
    active.patientId === params.bundle!.id &&
    active.signature === plan.signature &&
    active.scheduledIds.length === plan.triggers.length &&
    active.scheduledIds.every((id) => osIds.has(id))
  ) {
    return {
      status: 'scheduled',
      reusedExisting: true,
      scheduledCount: active.scheduledIds.length,
      plan,
    };
  }

  await cancelTrackedAndExisting(scheduler, storage);
  await scheduler.ensureAndroidChannel();

  const scheduledIds: string[] = [];
  for (const trigger of plan.triggers) {
    const id = await scheduler.schedule(trigger);
    scheduledIds.push(id);
  }

  await storage.setActiveRecord({
    patientId: params.bundle!.id,
    signature: plan.signature,
    scheduledIds,
  });

  return {
    status: 'scheduled',
    reusedExisting: false,
    scheduledCount: scheduledIds.length,
    plan,
  };
}
