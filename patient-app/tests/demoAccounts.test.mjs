import assert from 'node:assert/strict';
import test from 'node:test';

import {
  BUNDLED_PATIENT_ACCOUNTS,
  fetchPatientAccounts,
  mergePatientAccounts,
  readApiConfig,
  syncPatientAccounts,
} from '../src/demoAccounts.ts';

const host = 'http://127.0.0.1:8000';
const verifiedGeneration = {
  status: 'ready',
  english: 'English plan.',
  telugu: 'తెలుగు ప్రణాళిక.',
  timetable: [{ medicine: 'Metformin', dose: '500 mg', frequency: 'twice daily', duration: '', slots: null }],
  pdf: 'data:application/pdf;base64,JVBERi0xLjQK',
};

function mockServer(t, implementation) {
  process.env.EXPO_PUBLIC_MEDPLAIN_API_URL = host;
  t.mock.method(globalThis, 'fetch', implementation);
}

test('login accounts are loaded from the patient list endpoint', async (t) => {
  mockServer(t, async (url, init) => {
    assert.equal(url, `${host}/api/patients`);
    assert.equal(init.method, undefined);
    return Response.json({
      patients: [
        {
          id: 'patient-a',
          dataId: 'patient-a',
          name: 'Patient A',
          role: 'patient',
          language: 'te',
        },
        {
          id: 'patient-created-demo',
          dataId: 'patient-created-demo',
          name: 'A. Patient',
          role: 'patient',
          language: 'en',
          diagnosis: 'Type 2 diabetes',
          generation: verifiedGeneration,
        },
      ],
    });
  });

  const accounts = await fetchPatientAccounts();
  assert.equal(accounts.length, 2);
  assert.equal(accounts[0].dataId, 'patient-a');
  assert.equal(accounts[1].name, 'A. Patient');
  assert.equal(accounts[1].isCreated, true);
  assert.deepEqual(accounts[1].generation, verifiedGeneration);
});

test('flagged account entries do not need or accept plan artifacts', async (t) => {
  mockServer(t, async () => Response.json({
    patients: [{
      id: 'patient-created-held',
      dataId: 'patient-created-held',
      name: 'Held Patient',
      role: 'patient',
      language: 'en',
      generation: {
        status: 'failed',
        message: 'The server flagged this plan.',
        flags: ['Missing stop-medicine instruction.'],
      },
    }],
  }));

  const [account] = await fetchPatientAccounts();
  assert.deepEqual(account.generation, {
    status: 'failed',
    message: 'The server flagged this plan.',
    flags: ['Missing stop-medicine instruction.'],
  });
  assert.ok(!('english' in account.generation));
});

test('malformed account lists are rejected', async (t) => {
  mockServer(t, async () => Response.json({ patients: [{ id: 'not-an-account' }] }));
  await assert.rejects(fetchPatientAccounts(), /invalid account/i);
});

test('login accounts always include bundled patients and prefer server ID collisions', () => {
  const serverPatientA = {
    ...BUNDLED_PATIENT_ACCOUNTS[0],
    name: 'Server Patient A',
    generation: {
      status: 'failed',
      message: 'Plan held for review.',
      flags: ['Review required.'],
    },
  };
  const serverPatient = {
    id: 'patient-created-demo',
    dataId: 'patient-created-demo',
    name: 'Assigned Patient',
    role: 'patient',
    language: 'en',
    isCreated: true,
  };

  const accounts = mergePatientAccounts([serverPatientA, serverPatient]);

  assert.deepEqual(accounts.map(({ id }) => id), [
    'patient-a',
    'patient-b',
    'patient-created-demo',
  ]);
  assert.equal(accounts[0].name, 'Server Patient A');
  assert.deepEqual(accounts[0].generation, serverPatientA.generation);
  assert.equal(accounts[1].name, 'Patient B');
  assert.equal(accounts[1].language, 'en');
  assert.equal(accounts[2].name, 'Assigned Patient');
});

test('syncPatientAccounts distinguishes not_configured, empty, synced, and invalid URL states', async (t) => {
  const prevUrl = process.env.EXPO_PUBLIC_MEDPLAIN_API_URL;
  t.after(() => {
    if (prevUrl === undefined) {
      delete process.env.EXPO_PUBLIC_MEDPLAIN_API_URL;
    } else {
      process.env.EXPO_PUBLIC_MEDPLAIN_API_URL = prevUrl;
    }
  });

  // Unset or commented-out .env enters bundled-only offline mode without error.
  delete process.env.EXPO_PUBLIC_MEDPLAIN_API_URL;
  assert.deepEqual(readApiConfig(), { status: 'not_configured' });
  const offline = await syncPatientAccounts();
  assert.equal(offline.status, 'not_configured');
  assert.equal(offline.serverCreatedCount, 0);
  assert.deepEqual(
    offline.accounts.map((a) => a.id),
    ['patient-a', 'patient-b'],
  );

  // Malformed URL rejects instead of silently reporting empty.
  process.env.EXPO_PUBLIC_MEDPLAIN_API_URL = '"http://127.0.0.1:8000"';
  assert.equal(readApiConfig().status, 'invalid');
  await assert.rejects(syncPatientAccounts(), /http:\/\/ or https:\/\//i);

  // Reachable server with zero created accounts reports empty alongside bundled demos.
  process.env.EXPO_PUBLIC_MEDPLAIN_API_URL = host;
  t.mock.method(globalThis, 'fetch', async () =>
    Response.json({ patients: BUNDLED_PATIENT_ACCOUNTS }),
  );
  const emptyResult = await syncPatientAccounts();
  assert.equal(emptyResult.status, 'empty');
  assert.equal(emptyResult.serverCreatedCount, 0);
  assert.deepEqual(
    emptyResult.accounts.map((a) => a.id),
    ['patient-a', 'patient-b'],
  );

  // Reachable server with created + held accounts reports synced with exact created count.
  t.mock.method(globalThis, 'fetch', async () =>
    Response.json({
      patients: [
        ...BUNDLED_PATIENT_ACCOUNTS,
        {
          id: 'patient-created-ready-1',
          dataId: 'patient-created-ready-1',
          name: 'Ready Server Patient',
          role: 'patient',
          language: 'en',
          diagnosis: 'Type 2 diabetes',
          generation: verifiedGeneration,
        },
        {
          id: 'patient-created-held-2',
          dataId: 'patient-created-held-2',
          name: 'Held Server Patient',
          role: 'patient',
          language: 'en',
          generation: {
            status: 'failed',
            message: 'Held for clinician review.',
            flags: ['Pending clinician verification.'],
          },
        },
      ],
    }),
  );
  const syncedResult = await syncPatientAccounts();
  assert.equal(syncedResult.status, 'synced');
  assert.equal(syncedResult.serverCreatedCount, 2);
  assert.deepEqual(
    syncedResult.accounts.map((a) => a.id),
    ['patient-a', 'patient-b', 'patient-created-ready-1', 'patient-created-held-2'],
  );
});
