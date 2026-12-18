import assert from 'node:assert/strict';
import test from 'node:test';

import {
  classifyTimetableEntry,
  partitionTimetable,
} from '../src/timetableClassification.ts';

test('OD, BD, and TDS without explicit time-of-day info do not expose inferred slots', () => {
  for (const [frequency, slots] of [
    ['OD', { morning: '5 mg', afternoon: '', night: '', asNeeded: '' }],
    ['once daily', { morning: '40 mg', afternoon: '', night: '', asNeeded: '' }],
    ['BD', { morning: '500 mg', afternoon: '', night: '500 mg', asNeeded: '' }],
    ['twice a day', { morning: '625 mg', afternoon: '', night: '625 mg', asNeeded: '' }],
    ['TDS', { morning: '100 mg', afternoon: '100 mg', night: '100 mg', asNeeded: '' }],
    ['three times daily', { morning: '100 mg', afternoon: '100 mg', night: '100 mg', asNeeded: '' }],
  ]) {
    const classified = classifyTimetableEntry(
      { medicine: 'SampleMed', dose: '100 mg', frequency, duration: '5 days', slots },
      0,
    );
    assert.equal(classified.category, 'inferred');
    assert.equal(classified.entry.frequency, frequency);
    assert.deepEqual(classified.fixedSlotKeys, []);
  }
});

test('explicit morning, afternoon, and night cues display supported time-of-day slots', () => {
  const night = classifyTimetableEntry(
    {
      medicine: 'Atorvastatin',
      dose: '20 mg',
      frequency: 'at night',
      duration: '30 days',
      slots: { morning: '', afternoon: '', night: '20 mg', asNeeded: '' },
    },
    0,
  );
  assert.equal(night.category, 'explicit');
  assert.deepEqual(night.fixedSlotKeys, ['night']);

  const hs = classifyTimetableEntry(
    {
      medicine: 'Zolpidem',
      dose: '5 mg',
      frequency: 'HS',
      duration: '3 days',
      slots: { morning: '', afternoon: '', night: '5 mg', asNeeded: '' },
    },
    1,
  );
  assert.equal(hs.category, 'explicit');
  assert.deepEqual(hs.fixedSlotKeys, ['night']);

  const morningAndNight = classifyTimetableEntry(
    {
      medicine: 'Metformin',
      dose: '500 mg',
      frequency: 'twice daily morning and night',
      duration: '',
      slots: { morning: '500 mg', afternoon: '', night: '500 mg', asNeeded: '' },
    },
    2,
  );
  assert.equal(morningAndNight.category, 'explicit');
  assert.deepEqual(morningAndNight.fixedSlotKeys, ['morning', 'night']);

  const numericSchedule = classifyTimetableEntry(
    {
      medicine: 'Insulin',
      dose: '10-0-10 units',
      frequency: '10-0-10',
      duration: '',
      slots: { morning: '10 units', afternoon: '', night: '10 units', asNeeded: '' },
    },
    3,
  );
  assert.equal(numericSchedule.category, 'explicit');
  assert.deepEqual(numericSchedule.fixedSlotKeys, ['morning', 'night']);
});

test('SOS and PRN entries classify as as_needed and preserve asNeeded dose', () => {
  const sos = classifyTimetableEntry(
    {
      medicine: 'RescueMed',
      dose: '100 mg',
      frequency: 'SOS',
      duration: '',
      slots: { morning: '', afternoon: '', night: '', asNeeded: '100 mg' },
    },
    0,
  );
  assert.equal(sos.category, 'as_needed');
  assert.equal(sos.slots.asNeeded, '100 mg');
  assert.deepEqual(sos.fixedSlotKeys, []);

  const prnNoSlots = classifyTimetableEntry(
    {
      medicine: 'Ondansetron',
      dose: '4 mg',
      frequency: 'PRN',
      duration: '3 days',
      slots: null,
    },
    1,
  );
  assert.equal(prnNoSlots.category, 'as_needed');
  assert.equal(prnNoSlots.slots.asNeeded, '');
  assert.deepEqual(prnNoSlots.fixedSlotKeys, []);
});

test('every 8 hours as needed is classified as as_needed regardless of slots', () => {
  const withAsNeededSlot = classifyTimetableEntry(
    {
      medicine: 'Paracetamol',
      dose: '500 mg',
      frequency: 'every 8 hours as needed',
      duration: '3 days',
      slots: { morning: '', afternoon: '', night: '', asNeeded: '500 mg' },
    },
    0,
  );
  assert.equal(withAsNeededSlot.category, 'as_needed');
  assert.equal(withAsNeededSlot.slots.asNeeded, '500 mg');
  assert.deepEqual(withAsNeededSlot.fixedSlotKeys, []);

  const withNullSlots = classifyTimetableEntry(
    {
      medicine: 'Paracetamol',
      dose: '500 mg',
      frequency: 'every 8 hours as needed',
      duration: '3 days',
      slots: null,
    },
    1,
  );
  assert.equal(withNullSlots.category, 'as_needed');
  assert.deepEqual(withNullSlots.fixedSlotKeys, []);
});

test('null or empty slots without SOS/PRN classify as unmapped and preserve original frequency', () => {
  const nullSlots = classifyTimetableEntry(
    {
      medicine: 'Cefuroxime',
      dose: '500 mg',
      frequency: 'every 12 hours',
      duration: '5 days',
      slots: null,
    },
    0,
  );
  assert.equal(nullSlots.category, 'unmapped');
  assert.equal(nullSlots.entry.frequency, 'every 12 hours');
  assert.deepEqual(nullSlots.fixedSlotKeys, []);

  const emptySlots = classifyTimetableEntry(
    {
      medicine: 'Amoxicillin',
      dose: '500 mg',
      frequency: 'every 8 hours',
      duration: '5 days',
      slots: { morning: '   ', afternoon: '', night: '', asNeeded: '' },
    },
    1,
  );
  assert.equal(emptySlots.category, 'unmapped');
  assert.equal(emptySlots.entry.frequency, 'every 8 hours');
  assert.deepEqual(emptySlots.fixedSlotKeys, []);

  const explicitCueWithNullSlots = classifyTimetableEntry(
    {
      medicine: 'NightMed',
      dose: '10 mg',
      frequency: 'at night',
      duration: '5 days',
      slots: null,
    },
    2,
  );
  assert.equal(explicitCueWithNullSlots.category, 'unmapped');
  assert.deepEqual(explicitCueWithNullSlots.fixedSlotKeys, []);
});

test('SOS/PRN takes precedence over populated fixed slots and malformed slot data is handled safely', () => {
  const sosWithFixedSlots = classifyTimetableEntry(
    {
      medicine: 'Paracetamol',
      dose: '500 mg',
      frequency: 'SOS',
      duration: '',
      slots: { morning: '500 mg', afternoon: '', night: '500 mg', asNeeded: '500 mg' },
    },
    0,
  );
  assert.equal(sosWithFixedSlots.category, 'as_needed');
  assert.deepEqual(sosWithFixedSlots.fixedSlotKeys, []);
  assert.equal(sosWithFixedSlots.slots.asNeeded, '500 mg');

  const onceDailyAsNeededWithFixedSlot = classifyTimetableEntry(
    {
      medicine: 'RescueSpray',
      dose: '2 puffs',
      frequency: 'once daily as needed',
      duration: '',
      slots: { morning: '2 puffs', afternoon: '', night: '', asNeeded: '' },
    },
    1,
  );
  assert.equal(onceDailyAsNeededWithFixedSlot.category, 'as_needed');
  assert.deepEqual(onceDailyAsNeededWithFixedSlot.fixedSlotKeys, []);

  const intervalWithStrayFixedSlot = classifyTimetableEntry(
    {
      medicine: 'Ibuprofen',
      dose: '400 mg',
      frequency: 'every 8 hours',
      duration: '3 days',
      slots: { morning: '400 mg', afternoon: '', night: '', asNeeded: '' },
    },
    2,
  );
  assert.equal(intervalWithStrayFixedSlot.category, 'unmapped');
  assert.deepEqual(intervalWithStrayFixedSlot.fixedSlotKeys, []);

  const malformedSlots = classifyTimetableEntry(
    {
      medicine: 'MalformedMed',
      dose: '10 mg',
      frequency: 'OD',
      duration: '',
      slots: { morning: null, afternoon: 123, night: undefined, asNeeded: false },
    },
    3,
  );
  assert.equal(malformedSlots.category, 'unmapped');
  assert.deepEqual(malformedSlots.fixedSlotKeys, []);
});

test('duplicate medicine names produce distinct keys and preserve partition membership', () => {
  const partitioned = partitionTimetable([
    {
      medicine: 'Metformin',
      dose: '500 mg',
      frequency: 'twice a day',
      duration: '14 days',
      slots: { morning: '500 mg', afternoon: '', night: '500 mg', asNeeded: '' },
    },
    {
      medicine: 'Metformin',
      dose: '250 mg',
      frequency: 'twice a day',
      duration: '14 days',
      slots: { morning: '250 mg', afternoon: '', night: '250 mg', asNeeded: '' },
    },
  ]);

  assert.equal(partitioned.inferred.length, 2);
  assert.equal(partitioned.explicit.length, 0);
  assert.deepEqual(partitioned.inferred[0].fixedSlotKeys, []);
  assert.deepEqual(partitioned.inferred[1].fixedSlotKeys, []);
  assert.notEqual(partitioned.inferred[0].key, partitioned.inferred[1].key);
  assert.equal(partitioned.inferred[0].index, 0);
  assert.equal(partitioned.inferred[1].index, 1);
});

test('backend timingSource provenance separates explicit_clock from inferred and as_needed', () => {
  const clockEntry = classifyTimetableEntry(
    {
      medicine: 'Insulin',
      dose: '10 units',
      frequency: 'at 8:00 AM and 8:00 PM',
      duration: '14 days',
      slots: null,
      explicitTimes: ['08:00', '20:00'],
      timingSource: 'explicit_clock',
      startDate: '2026-12-18',
      endDate: '2026-12-31',
    },
    0,
  );
  assert.equal(clockEntry.category, 'explicit');
  assert.deepEqual(clockEntry.explicitTimes, ['08:00', '20:00']);

  const inferredBackend = classifyTimetableEntry(
    {
      medicine: 'Metformin',
      dose: '500 mg',
      frequency: 'twice a day',
      duration: '14 days',
      slots: { morning: '500 mg', afternoon: '', night: '500 mg', asNeeded: '' },
      explicitTimes: [],
      timingSource: 'inferred',
    },
    1,
  );
  assert.equal(inferredBackend.category, 'inferred');
  assert.deepEqual(inferredBackend.fixedSlotKeys, []);
  assert.deepEqual(inferredBackend.explicitTimes, []);
});

test('clinician-confirmed times promote non-PRN regimens into explicit reminders without inventing times or overriding SOS', () => {
  const confirmedOd = classifyTimetableEntry(
    {
      medicine: 'Amlodipine',
      dose: '5 mg',
      frequency: 'OD',
      duration: '5 days',
      slots: { morning: '5 mg', afternoon: '', night: '', asNeeded: '' },
      explicitTimes: [],
      confirmedTimes: ['08:00'],
      confirmedTimesBy: 'clinic',
      timingSource: 'clinician_confirmed',
    },
    0,
  );
  assert.equal(confirmedOd.category, 'explicit');
  assert.equal(confirmedOd.timingSource, 'clinician_confirmed');
  assert.deepEqual(confirmedOd.confirmedTimes, ['08:00']);
  assert.deepEqual(confirmedOd.explicitTimes, []);

  const confirmedInterval = classifyTimetableEntry(
    {
      medicine: 'Amoxicillin',
      dose: '500 mg',
      frequency: 'every 8 hours',
      duration: '5 days',
      slots: null,
      explicitTimes: [],
      confirmedTimes: ['06:00', '14:00', '22:00'],
      timingSource: 'clinician_confirmed',
    },
    1,
  );
  assert.equal(confirmedInterval.category, 'explicit');
  assert.deepEqual(confirmedInterval.confirmedTimes, ['06:00', '14:00', '22:00']);

  const sosEvenWithConfirmed = classifyTimetableEntry(
    {
      medicine: 'Paracetamol',
      dose: '500 mg',
      frequency: 'SOS',
      duration: '3 days',
      slots: null,
      confirmedTimes: ['08:00'],
      timingSource: 'clinician_confirmed',
    },
    2,
  );
  assert.equal(sosEvenWithConfirmed.category, 'as_needed');
  assert.equal(sosEvenWithConfirmed.timingSource, 'as_needed');
  assert.deepEqual(sosEvenWithConfirmed.confirmedTimes, []);
});
