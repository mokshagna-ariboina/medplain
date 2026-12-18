import type { TimingSource, TimetableEntry } from './types/carePlan';

export type FixedSlotKey = 'morning' | 'afternoon' | 'night';
export type TimetableCategory = 'explicit' | 'inferred' | 'as_needed' | 'unmapped';

export interface NormalizedSlots {
  morning: string;
  afternoon: string;
  night: string;
  asNeeded: string;
}

export interface ClassifiedTimetableEntry {
  index: number;
  key: string;
  entry: TimetableEntry;
  category: TimetableCategory;
  slots: NormalizedSlots;
  fixedSlotKeys: FixedSlotKey[];
  explicitTimes: string[];
  confirmedTimes: string[];
  timingSource?: TimingSource;
}

export interface PartitionedTimetable {
  explicit: ClassifiedTimetableEntry[];
  inferred: ClassifiedTimetableEntry[];
  asNeeded: ClassifiedTimetableEntry[];
  unmapped: ClassifiedTimetableEntry[];
}

export const FIXED_COLUMNS: readonly FixedSlotKey[] = ['morning', 'afternoon', 'night'];

const AS_NEEDED_PATTERN = /\b(?:sos|p\.?\s*r\.?\s*n\.?|as\s+needed)\b/i;
const EXPLICIT_TIME_CUE_PATTERN =
  /\b(?:hs|at\s+night|every\s+night|morning|afternoon|evening|night|bedtime|breakfast|lunch|dinner|supper|before\s+sleep)\b|(?<!\d)(?:\d+-){2,3}\d+(?!\d)/i;
const INFERRED_FREQUENCY_PATTERN =
  /\b(?:od|once\s+daily|once\s+a\s+day|bd|bid|twice\s+daily|twice\s+a\s+day|tds|tid|three\s+times\s+daily|three\s+times\s+a\s+day)\b|^\s*daily\s*$/i;
const UNMAPPABLE_INTERVAL_PATTERN =
  /\b(?:q\d+h|qid|four\s+times(?:\s+daily|\s+a\s+day)?|every\s+\d+(?:\s*(?:-|to)\s*\d+)?\s+hours?|every\s+(?:four|six|eight|twelve)(?:\s+to\s+(?:six|eight|twelve))?\s+hours?|one\s+to\s+two)\b/i;

function cleanText(value: unknown): string {
  return typeof value === 'string' ? value.trim() : '';
}

function hasMalformedSlotValues(slots: unknown): boolean {
  if (slots === null || slots === undefined) {
    return false;
  }
  if (typeof slots !== 'object' || Array.isArray(slots)) {
    return true;
  }
  const record = slots as Record<string, unknown>;
  return (['morning', 'afternoon', 'night', 'asNeeded'] as const).some(
    (field) => record[field] !== undefined && typeof record[field] !== 'string',
  );
}

export function normalizeSlots(slots: unknown): NormalizedSlots {
  if (typeof slots !== 'object' || slots === null || Array.isArray(slots)) {
    return { morning: '', afternoon: '', night: '', asNeeded: '' };
  }
  const record = slots as Record<string, unknown>;
  return {
    morning: cleanText(record.morning),
    afternoon: cleanText(record.afternoon),
    night: cleanText(record.night),
    asNeeded: cleanText(record.asNeeded),
  };
}

export function timetableEntryKey(entry: TimetableEntry, index: number): string {
  return `${index}-${entry.medicine}-${entry.frequency}`;
}

export function classifyTimetableEntry(
  entry: TimetableEntry,
  index: number,
): ClassifiedTimetableEntry {
  const slots = normalizeSlots(entry.slots);
  const frequency = cleanText(entry.frequency);
  const key = timetableEntryKey(entry, index);
  const explicitTimes = Array.isArray(entry.explicitTimes)
    ? entry.explicitTimes.filter((time): time is string => /^(?:[01]\d|2[0-3]):[0-5]\d$/.test(time))
    : [];
  const confirmedTimes = Array.isArray(entry.confirmedTimes)
    ? entry.confirmedTimes.filter((time): time is string => /^(?:[01]\d|2[0-3]):[0-5]\d$/.test(time))
    : [];
  const timingSource = entry.timingSource;

  // SOS/PRN always takes precedence so an as-needed medicine is never shown as fixed scheduled.
  if (timingSource === 'as_needed' || AS_NEEDED_PATTERN.test(frequency) || Boolean(slots.asNeeded)) {
    return {
      index,
      key,
      entry,
      category: 'as_needed',
      slots,
      fixedSlotKeys: [],
      explicitTimes: [],
      confirmedTimes: [],
      timingSource: 'as_needed',
    };
  }

  if (hasMalformedSlotValues(entry.slots) || !frequency) {
    return {
      index,
      key,
      entry,
      category: 'unmapped',
      slots,
      fixedSlotKeys: [],
      explicitTimes: [],
      confirmedTimes: [],
      timingSource: 'unmapped',
    };
  }

  const fixedSlotKeys = FIXED_COLUMNS.filter((slotKey) => Boolean(slots[slotKey]));

  if (
    confirmedTimes.length > 0 &&
    (timingSource === undefined || timingSource === 'clinician_confirmed')
  ) {
    return {
      index,
      key,
      entry,
      category: 'explicit',
      slots,
      fixedSlotKeys,
      explicitTimes,
      confirmedTimes,
      timingSource: 'clinician_confirmed',
    };
  }

  if (UNMAPPABLE_INTERVAL_PATTERN.test(frequency)) {
    return {
      index,
      key,
      entry,
      category: 'unmapped',
      slots,
      fixedSlotKeys: [],
      explicitTimes: [],
      confirmedTimes: [],
      timingSource: 'unmapped',
    };
  }

  if (timingSource === 'explicit_clock' || explicitTimes.length > 0) {
    return {
      index,
      key,
      entry,
      category: 'explicit',
      slots,
      fixedSlotKeys,
      explicitTimes,
      confirmedTimes: [],
      timingSource: 'explicit_clock',
    };
  }

  if (timingSource === 'explicit_period' || EXPLICIT_TIME_CUE_PATTERN.test(frequency)) {
    if (fixedSlotKeys.length === 0) {
      return {
        index,
        key,
        entry,
        category: 'unmapped',
        slots,
        fixedSlotKeys: [],
        explicitTimes: [],
        confirmedTimes: [],
        timingSource: 'unmapped',
      };
    }
    return {
      index,
      key,
      entry,
      category: 'explicit',
      slots,
      fixedSlotKeys,
      explicitTimes: [],
      confirmedTimes: [],
      timingSource: 'explicit_period',
    };
  }

  if (timingSource === 'inferred' || INFERRED_FREQUENCY_PATTERN.test(frequency)) {
    // Do not expose backend-inferred Morning/Afternoon/Night slots for OD/BD/TDS.
    return {
      index,
      key,
      entry,
      category: 'inferred',
      slots,
      fixedSlotKeys: [],
      explicitTimes: [],
      confirmedTimes: [],
      timingSource: 'inferred',
    };
  }

  return {
    index,
    key,
    entry,
    category: 'unmapped',
    slots,
    fixedSlotKeys: [],
    explicitTimes: [],
    confirmedTimes: [],
    timingSource: 'unmapped',
  };
}

export function partitionTimetable(
  entries: readonly TimetableEntry[],
): PartitionedTimetable {
  const result: PartitionedTimetable = {
    explicit: [],
    inferred: [],
    asNeeded: [],
    unmapped: [],
  };

  entries.forEach((entry, index) => {
    const classified = classifyTimetableEntry(entry, index);
    switch (classified.category) {
      case 'explicit':
        result.explicit.push(classified);
        break;
      case 'inferred':
        result.inferred.push(classified);
        break;
      case 'as_needed':
        result.asNeeded.push(classified);
        break;
      case 'unmapped':
        result.unmapped.push(classified);
        break;
    }
  });

  return result;
}
