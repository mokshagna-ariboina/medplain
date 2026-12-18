import assert from 'node:assert/strict';
import test from 'node:test';

import {
  MEDPLAN_NOTIFICATION_ID_PREFIX,
  buildNotificationPlan,
  cancelAllMedplanNotifications,
  reconcilePatientNotifications,
} from '../src/notificationPlanner.ts';

function makeBundle(overrides = {}) {
  return {
    id: 'patient-created-notif',
    language: 'en',
    review: { verified: true, flags: [], reviewer: null, timestamp: null },
    diagnosisSummary: { text: 'Type 2 diabetes', source_quote: '' },
    medications: [],
    warnings: [],
    followUps: [],
    lifestyleAdvice: [],
    instructions: [],
    diet: [],
    stopMedicines: [],
    woundCare: [],
    continuePreviousMedications: false,
    patientText: 'Plan text',
    timetable: [],
    fridgeSheet: {
      title: 'Medicine schedule',
      diagnosis: 'Type 2 diabetes',
      medicines: [],
      warnings: [],
      stopMedicines: [],
      followUps: [],
      continuePreviousMedications: false,
    },
    sourceText: '',
    fridgePdf: null,
    ...overrides,
  };
}

function makeMockEnvironment(initialPermission = 'granted') {
  let permission = initialPermission;
  let supported = true;
  let activeRecord = null;
  const scheduled = new Map();
  const scheduleCalls = [];
  const cancelCalls = [];

  const scheduler = {
    isSupported: () => supported,
    getPermissionStatus: async () => permission,
    requestPermission: async () => (permission === 'granted' ? 'granted' : 'denied'),
    ensureAndroidChannel: async () => {},
    schedule: async (trigger) => {
      scheduleCalls.push(trigger);
      scheduled.set(trigger.identifier, trigger);
      return trigger.identifier;
    },
    cancelMany: async (identifiers) => {
      cancelCalls.push([...identifiers]);
      for (const id of identifiers) {
        scheduled.delete(id);
      }
    },
    getScheduledMedplanIds: async () => [...scheduled.keys()],
  };

  const storage = {
    getActiveRecord: async () => activeRecord,
    setActiveRecord: async (record) => {
      activeRecord = record;
    },
  };

  return {
    scheduler,
    storage,
    scheduled,
    scheduleCalls,
    cancelCalls,
    setPermission: (next) => {
      permission = next;
    },
    setSupported: (next) => {
      supported = next;
    },
    getActiveRecord: () => activeRecord,
  };
}

test('explicit clock times schedule privacy-conscious reminders while OD/BD/TDS and SOS do not', () => {
  const bundle = makeBundle({
    medications: [
      {
        name: 'Metformin',
        dose: '500 mg',
        frequency: 'at 8:00 AM and 8:00 PM',
        duration_days: 3,
        duration_text: '3 days',
        route: 'by mouth',
        with_food: true,
        source_quote: '',
        explicit_times: ['08:00', '20:00'],
        timing_source: 'explicit_clock',
        start_date: '2026-12-18',
        end_date: '2026-12-20',
      },
      {
        name: 'Amlodipine',
        dose: '5 mg',
        frequency: 'OD',
        duration_days: null,
        duration_text: null,
        route: null,
        with_food: null,
        source_quote: '',
        explicit_times: [],
        timing_source: 'inferred',
      },
      {
        name: 'Paracetamol',
        dose: '500 mg',
        frequency: 'SOS at 8:00 AM',
        duration_days: 3,
        duration_text: '3 days',
        route: null,
        with_food: null,
        source_quote: '',
        explicit_times: ['08:00'],
        timing_source: 'as_needed',
        start_date: '2026-12-18',
        end_date: '2026-12-20',
      },
    ],
  });

  const now = new Date(2026, 11, 18, 9, 0, 0, 0); // Dec 18 09:00 local time (after 08:00 today)
  const plan = buildNotificationPlan(bundle, 'en', now, true);

  assert.equal(plan.status, 'ready');
  assert.equal(plan.eligibleMedicinesCount, 1);
  assert.equal(plan.missingExplicitTimeCount, 1);
  assert.equal(plan.excludedAsNeededCount, 1);
  // Dec 18 20:00 + Dec 19 (08:00, 20:00) + Dec 20 (08:00, 20:00) = 5 triggers
  assert.equal(plan.triggers.length, 5);
  assert.deepEqual(
    plan.triggers.map((t) => `${t.dateKey} ${t.timeText}`),
    [
      '2026-12-18 20:00',
      '2026-12-19 08:00',
      '2026-12-19 20:00',
      '2026-12-20 08:00',
      '2026-12-20 20:00',
    ],
  );

  for (const trigger of plan.triggers) {
    assert.ok(!trigger.title.includes('Metformin'));
    assert.ok(!trigger.body.includes('Metformin'));
    assert.ok(!trigger.body.includes('diabetes'));
    assert.equal(trigger.data.url, '/(tabs)/timetable');
  }
});

test('future start date and expired end date respect local calendar boundaries', () => {
  const futureBundle = makeBundle({
    medications: [
      {
        name: 'FutureDrug',
        dose: '10 mg',
        frequency: 'at 8:00 AM',
        duration_days: 2,
        duration_text: '2 days',
        route: null,
        with_food: null,
        source_quote: '',
        explicit_times: ['08:00'],
        timing_source: 'explicit_clock',
        start_date: '2026-12-20',
        end_date: '2026-12-21',
      },
      {
        name: 'ExpiredDrug',
        dose: '20 mg',
        frequency: 'at 8:00 AM',
        duration_days: 2,
        duration_text: '2 days',
        route: null,
        with_food: null,
        source_quote: '',
        explicit_times: ['08:00'],
        timing_source: 'explicit_clock',
        start_date: '2026-12-10',
        end_date: '2026-12-11',
      },
    ],
  });

  const now = new Date(2026, 11, 18, 9, 0, 0, 0);
  const plan = buildNotificationPlan(futureBundle, 'te', now, true);
  assert.equal(plan.eligibleMedicinesCount, 1);
  assert.equal(plan.expiredCount, 1);
  assert.deepEqual(
    plan.triggers.map((t) => `${t.dateKey} ${t.timeText}`),
    ['2026-12-20 08:00', '2026-12-21 08:00'],
  );
  assert.match(plan.triggers[0].title, /MedPlan/);
  assert.match(plan.triggers[0].body, /యాప్‌లో చూడండి/);
});

test('reconcile is idempotent, handles denial gracefully, and cancels on revocation/switch/sign-out', async () => {
  const env = makeMockEnvironment('denied');
  const now = new Date(2026, 11, 18, 7, 0, 0, 0);
  const activeBundle = makeBundle({
    medications: [
      {
        name: 'Insulin',
        dose: '10 units',
        frequency: 'at 8:00 AM daily',
        duration_days: null,
        duration_text: 'lifelong',
        route: null,
        with_food: null,
        source_quote: '',
        explicit_times: ['08:00'],
        timing_source: 'explicit_clock',
        start_date: '2026-12-18',
        end_date: null,
      },
    ],
  });

  // Permission denied: returns gracefully with 0 scheduled triggers.
  const deniedOutcome = await reconcilePatientNotifications(env.scheduler, env.storage, {
    bundle: activeBundle,
    language: 'en',
    optedIn: true,
    now,
    requestPermissionIfNeeded: true,
  });
  assert.equal(deniedOutcome.status, 'permission_denied');
  assert.equal(env.scheduled.size, 0);

  // Grant permission and opt in: schedules cleanly.
  env.setPermission('granted');
  const firstOutcome = await reconcilePatientNotifications(env.scheduler, env.storage, {
    bundle: activeBundle,
    language: 'en',
    optedIn: true,
    now,
    requestPermissionIfNeeded: true,
  });
  assert.equal(firstOutcome.status, 'scheduled');
  assert.equal(firstOutcome.reusedExisting, false);
  assert.equal(env.scheduled.size, 1);

  // Refresh with identical plan: idempotent reuse, zero extra schedules!
  const callsBeforeRefresh = env.scheduleCalls.length;
  const secondOutcome = await reconcilePatientNotifications(env.scheduler, env.storage, {
    bundle: activeBundle,
    language: 'en',
    optedIn: true,
    now,
  });
  assert.equal(secondOutcome.status, 'scheduled');
  assert.equal(secondOutcome.reusedExisting, true);
  assert.equal(env.scheduleCalls.length, callsBeforeRefresh);

  // Plan update (new time 21:00): cancels old and schedules new cleanly.
  const updatedBundle = makeBundle({
    medications: [
      {
        ...activeBundle.medications[0],
        frequency: 'at 8:00 AM and 9:00 PM',
        explicit_times: ['08:00', '21:00'],
      },
    ],
  });
  const updateOutcome = await reconcilePatientNotifications(env.scheduler, env.storage, {
    bundle: updatedBundle,
    language: 'en',
    optedIn: true,
    now,
  });
  assert.equal(updateOutcome.status, 'scheduled');
  assert.equal(updateOutcome.reusedExisting, false);
  assert.equal(env.scheduled.size, 2);

  // Plan held / revoked: cancels all scheduled notifications immediately.
  const heldBundle = makeBundle({
    review: { verified: false, flags: ['Held by clinician.'], reviewer: null, timestamp: null },
  });
  const heldOutcome = await reconcilePatientNotifications(env.scheduler, env.storage, {
    bundle: heldBundle,
    language: 'en',
    optedIn: true,
    now,
  });
  assert.equal(heldOutcome.status, 'disabled_held');
  assert.equal(env.scheduled.size, 0);
  assert.equal(env.getActiveRecord(), null);

  // Schedule for account 1 then sign out / switch account: clears reminders.
  await reconcilePatientNotifications(env.scheduler, env.storage, {
    bundle: activeBundle,
    language: 'en',
    optedIn: true,
    now,
  });
  assert.equal(env.scheduled.size, 1);
  assert.ok([...env.scheduled.keys()][0].startsWith(MEDPLAN_NOTIFICATION_ID_PREFIX));

  await cancelAllMedplanNotifications(env.scheduler, env.storage);
  assert.equal(env.scheduled.size, 0);
  assert.equal(env.getActiveRecord(), null);
});

test('clinician-confirmed times schedule reminders when unconfirmed OD/BD/TDS stay skipped, and timezone change forces clean reschedule', async () => {
  const confirmedBundle = makeBundle({
    id: 'patient-created-confirmed-notif',
    medications: [
      {
        name: 'Amlodipine',
        dose: '5 mg',
        frequency: 'OD',
        duration_days: 3,
        duration_text: '3 days',
        route: null,
        with_food: null,
        source_quote: '',
        explicit_times: [],
        confirmed_times: ['08:00'],
        confirmed_times_by: 'clinic',
        confirmed_times_at: '2026-12-18T06:00:00Z',
        timing_source: 'clinician_confirmed',
        start_date: '2026-12-18',
        end_date: '2026-12-20',
      },
      {
        name: 'Atorvastatin',
        dose: '20 mg',
        frequency: 'OD',
        duration_days: 3,
        duration_text: '3 days',
        route: null,
        with_food: null,
        source_quote: '',
        explicit_times: [],
        confirmed_times: [],
        timing_source: 'inferred',
        start_date: '2026-12-18',
        end_date: '2026-12-20',
      },
      {
        name: 'Paracetamol',
        dose: '500 mg',
        frequency: 'SOS',
        duration_days: 3,
        duration_text: '3 days',
        route: null,
        with_food: null,
        source_quote: '',
        explicit_times: [],
        confirmed_times: ['08:00'],
        timing_source: 'clinician_confirmed',
        start_date: '2026-12-18',
        end_date: '2026-12-20',
      },
    ],
  });

  const morningLocal = new Date(2026, 11, 18, 7, 0, 0, 0);
  const plan = buildNotificationPlan(confirmedBundle, 'en', morningLocal, true);
  assert.equal(plan.status, 'ready');
  assert.equal(plan.eligibleMedicinesCount, 1);
  assert.equal(plan.missingExplicitTimeCount, 1);
  assert.equal(plan.excludedAsNeededCount, 1);
  assert.deepEqual(
    plan.triggers.map((t) => `${t.dateKey} ${t.timeText}`),
    ['2026-12-18 08:00', '2026-12-19 08:00', '2026-12-20 08:00'],
  );

  // Verify triggers operate in local device wall-clock calendar time rather than hardcoded IST/UTC.
  const firstTrigger = plan.triggers[0];
  assert.equal(firstTrigger.hour, 8);
  assert.equal(firstTrigger.minute, 0);

  const env = makeMockEnvironment('granted');
  await reconcilePatientNotifications(env.scheduler, env.storage, {
    bundle: confirmedBundle,
    language: 'en',
    optedIn: true,
    now: morningLocal,
    requestPermissionIfNeeded: true,
  });
  assert.equal(env.scheduled.size, 3);

  // Simulate device timezone offset shift (e.g., travelling across timezones on the same local morning).
  const shiftedOffsetNow = new Date(morningLocal.getTime());
  Object.defineProperty(shiftedOffsetNow, 'getTimezoneOffset', {
    value: () => morningLocal.getTimezoneOffset() + 180,
  });
  const shiftedOutcome = await reconcilePatientNotifications(env.scheduler, env.storage, {
    bundle: confirmedBundle,
    language: 'en',
    optedIn: true,
    now: shiftedOffsetNow,
  });
  assert.equal(shiftedOutcome.status, 'scheduled');
  assert.equal(shiftedOutcome.reusedExisting, false);
  assert.ok(env.cancelCalls.length >= 1);
});
