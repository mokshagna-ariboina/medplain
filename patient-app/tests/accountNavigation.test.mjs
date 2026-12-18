import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';

import {
  DEMO_SELECTOR_COPY,
  TAB_HEADER_COPY,
  performPatientLogout,
} from '../src/accountNavigation.ts';
import { resolvePatientBundleForAccount } from '../src/carePlanBundle.ts';

const EMOJI_PATTERN = /[\p{Extended_Pictographic}]/u;

test('demo selector and signed-in header expose explicit demo banner, Log out, and no Switch account control', () => {
  assert.equal(DEMO_SELECTOR_COPY.banner, 'Demo Mode — Select a Synthetic Patient');
  assert.equal(TAB_HEADER_COPY.en.logoutLabel, 'Log out');
  assert.equal(TAB_HEADER_COPY.te.logoutLabel, 'లాగ్ అవుట్');

  const uiFiles = [
    'src/accountNavigation.ts',
    'src/app/login.tsx',
    'src/app/(tabs)/_layout.tsx',
    'src/app/(tabs)/plan.tsx',
    'src/app/(tabs)/timetable.tsx',
    'src/app/(tabs)/fridge-sheet.tsx',
    'src/app/(tabs)/voice.tsx',
    'src/components/PatientScreen.tsx',
  ];

  for (const relativeFile of uiFiles) {
    const content = fs.readFileSync(path.join(process.cwd(), relativeFile), 'utf8');
    assert.ok(
      !content.includes('Switch account'),
      `${relativeFile} must not expose a Switch account control while signed in`,
    );
    assert.ok(
      !EMOJI_PATTERN.test(content),
      `${relativeFile} must not include decorative emojis in UI strings`,
    );
  }

  const rootHtml = fs.readFileSync(path.join(process.cwd(), 'src/app/+html.tsx'), 'utf8');
  assert.match(rootHtml, /useServerDocumentContext/);
  assert.match(rootHtml, /\{headNodes\}/);
  assert.match(rootHtml, /\{bodyNodes\}/);
});

test('performPatientLogout cancels notifications, signs out, and routes back to /login even on driver error', async () => {
  const events = [];
  await performPatientLogout(
    () => events.push('signOut'),
    (href) => events.push(`replace:${href}`),
    async () => {
      events.push('cancelNotifications');
      throw new Error('notification driver unavailable');
    },
  );
  assert.deepEqual(events, ['cancelNotifications', 'signOut', 'replace:/login']);
});

test('selected patient bundle isolates clinical data to the chosen account only', () => {
  const accountA = {
    id: 'patient-created-1',
    dataId: 'patient-created-1',
    name: 'Patient One',
    role: 'patient',
    language: 'en',
    diagnosis: 'Diagnosis One',
    generation: {
      status: 'ready',
      english: 'Plan One English',
      telugu: 'ప్రణాళిక ఒకటి',
      timetable: [],
      pdf: 'data:application/pdf;base64,JVBERi0xLjQK',
      carePlan: {
        diagnosis_summary: { text: 'Diagnosis One' },
        medications: [],
      },
    },
  };
  const accountB = {
    id: 'patient-created-2',
    dataId: 'patient-created-2',
    name: 'Patient Two',
    role: 'patient',
    language: 'te',
    diagnosis: 'Diagnosis Two',
    generation: {
      status: 'failed',
      message: 'Held for review.',
      flags: ['Clinician review required.'],
    },
  };

  const bundleA = resolvePatientBundleForAccount('patient-created-1', [accountA, accountB], undefined);
  assert.ok(bundleA);
  assert.equal(bundleA.diagnosisSummary.text, 'Diagnosis One');
  assert.equal(bundleA.review.verified, true);

  const bundleB = resolvePatientBundleForAccount('patient-created-2', [accountA, accountB], undefined);
  assert.ok(bundleB);
  assert.equal(bundleB.review.verified, false);
  assert.equal(bundleB.diagnosisSummary.text, '');
  assert.equal(bundleB.patientText, '');
  assert.equal(bundleB.medications.length, 0);

  const deleted = resolvePatientBundleForAccount('patient-created-deleted', [accountA, accountB], undefined);
  assert.equal(deleted, undefined);
});
