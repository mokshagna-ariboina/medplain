import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';

import {
  refreshAccountsState,
  resolvePatientBundleForAccount,
} from '../src/carePlanBundle.ts';
import {
  fetchPatientAccounts,
  mergePatientAccounts,
} from '../src/demoAccounts.ts';
import { planTextInLanguage } from '../src/hooks/planLanguage.ts';
import { patientFlagText } from '../src/patientCopy.ts';
import { buildStructuredPlanPresentation } from '../src/planSections.ts';

const baseReadyGeneration = {
  status: 'ready',
  english: 'English care plan summary.',
  telugu: 'తెలుగు సంరక్షణ ప్రణాళిక.',
  timetable: [
    {
      medicine: 'Metformin',
      dose: '500 mg',
      frequency: 'twice daily',
      duration: '14 days',
      slots: { morning: '500 mg', afternoon: '', night: '500 mg', asNeeded: '' },
    },
  ],
  pdf: 'data:application/pdf;base64,JVBERi0xLjQK',
};

test('structured carePlan fields are preserved when returned on a ready server account', () => {
  const account = {
    id: 'patient-created-1',
    name: 'Maya Rao',
    role: 'patient',
    dataId: 'patient-created-1',
    language: 'en',
    diagnosis: 'Post-op recovery',
    generation: {
      ...baseReadyGeneration,
      carePlan: {
        diagnosis_summary: {
          text: 'Recovering after surgery.',
          source_quote: 'Recovering after surgery.',
        },
        medications: [
          {
            name: 'Metformin',
            dose: '500 mg',
            frequency: 'twice daily',
            duration_days: 14,
            duration_text: '14 days',
            route: 'by mouth',
            with_food: true,
            plain_language_purpose: 'keeps blood sugar steady',
            source_quote: 'Metformin 500 mg by mouth twice daily with food for 14 days.',
          },
          {
            name: 'Levothyroxine',
            dose: '50 mcg',
            frequency: 'once daily',
            duration_days: null,
            duration_text: null,
            route: null,
            with_food: false,
            plain_language_purpose: null,
            source_quote: 'Levothyroxine 50 mcg once daily on an empty stomach.',
          },
          {
            name: 'Paracetamol',
            dose: '500 mg',
            frequency: 'as needed',
            duration_days: 3,
            duration_text: null,
            route: 'oral',
            with_food: null,
            source_quote: 'Paracetamol 500 mg oral as needed for 3 days.',
          },
        ],
        stop_medicines: [{ text: 'Aspirin 81 mg', source_quote: 'Stop Aspirin 81 mg.' }],
        continue_previous_medications: true,
        warnings: [
          { text: 'Call for fever above 38 C.', source_quote: 'Call for fever above 38 C.' },
          { text: 'Diagnostic note', source_quote: 'Diagnostic note', diagnostic: true },
        ],
        diet: [{ text: 'Low-salt balanced meals.', source_quote: 'Low-salt balanced meals.' }],
        activity: [{ text: 'Walk 15 minutes daily.', source_quote: 'Walk 15 minutes daily.' }],
        lifestyle_advice: [{ text: 'Avoid smoking.', source_quote: 'Avoid smoking.' }],
        instructions: [{ text: 'Avoid lifting over 5 kg.', source_quote: 'Avoid lifting over 5 kg.' }],
        wound_care: [{ text: 'Keep dressing dry.', source_quote: 'Keep dressing dry.' }],
        follow_ups: [
          {
            instruction: 'Surgical OPD review',
            when: 'in 1 week',
            bring: ['blood sugar log', 'medication list'],
            source_quote: 'Surgical OPD review in 1 week.',
          },
        ],
        other_advice: [{ text: 'Store medicines away from heat.', source_quote: 'Store medicines away from heat.' }],
        allergies: [{ text: 'Penicillin rash.' }],
        restrictions: [{ text: 'No driving for 1 week.' }],
        condition_on_discharge: [{ text: 'Stable and walking.', source_quote: 'Stable and walking.' }],
      },
    },
  };

  const bundle = resolvePatientBundleForAccount('patient-created-1', [account], undefined);
  assert.ok(bundle);
  assert.equal(bundle.hasStructuredCarePlan, true);
  assert.equal(bundle.diagnosisSummary.text, 'Recovering after surgery.');
  assert.equal(bundle.medications.length, 3);
  assert.equal(bundle.medications[0].with_food, true);
  assert.equal(bundle.medications[0].plain_language_purpose, 'keeps blood sugar steady');
  assert.equal(bundle.medications[1].with_food, false);
  assert.equal(bundle.medications[2].with_food, null);
  assert.equal(bundle.stopMedicines[0].text, 'Aspirin 81 mg');
  assert.equal(bundle.continuePreviousMedications, true);
  assert.deepEqual(bundle.warnings.map((w) => w.text), ['Call for fever above 38 C.']);
  assert.deepEqual(bundle.diet.map((d) => d.text), ['Low-salt balanced meals.']);
  assert.deepEqual(bundle.activity?.map((a) => a.text), ['Walk 15 minutes daily.']);
  assert.deepEqual(bundle.lifestyleAdvice.map((l) => l.text), ['Avoid smoking.']);
  assert.deepEqual(bundle.instructions.map((i) => i.text), ['Avoid lifting over 5 kg.']);
  assert.deepEqual(bundle.woundCare.map((w) => w.text), ['Keep dressing dry.']);
  assert.deepEqual(bundle.followUps[0].bring, ['blood sugar log', 'medication list']);
  assert.deepEqual(bundle.otherAdvice?.map((o) => o.text), ['Store medicines away from heat.']);
  assert.deepEqual(bundle.allergies?.map((a) => a.text), ['Penicillin rash.']);
  assert.deepEqual(bundle.restrictions?.map((r) => r.text), ['No driving for 1 week.']);
  assert.deepEqual(bundle.conditionOnDischarge?.map((c) => c.text), ['Stable and walking.']);
});

test('missing optional fields and with_food true/false/null format cleanly without inventing negatives', () => {
  const bundle = resolvePatientBundleForAccount(
    'patient-created-2',
    [
      {
        id: 'patient-created-2',
        name: 'A. Patient',
        role: 'patient',
        dataId: 'patient-created-2',
        language: 'en',
        generation: {
          ...baseReadyGeneration,
          carePlan: {
            medications: [
              {
                name: 'DrugWithFood',
                dose: '10 mg',
                frequency: 'once daily',
                duration_days: null,
                duration_text: null,
                route: null,
                with_food: true,
                source_quote: 'DrugWithFood 10 mg once daily with food.',
              },
              {
                name: 'DrugWithoutFood',
                dose: '20 mg',
                frequency: 'once daily',
                duration_days: null,
                duration_text: null,
                route: null,
                with_food: false,
                source_quote: 'DrugWithoutFood 20 mg once daily without food.',
              },
              {
                name: 'DrugUnknownFood',
                dose: '30 mg',
                frequency: 'once daily',
                duration_days: null,
                duration_text: null,
                route: null,
                with_food: null,
                source_quote: 'DrugUnknownFood 30 mg once daily.',
              },
            ],
            diet: [{ text: 'Eat soft foods.', source_quote: 'Eat soft foods.' }],
            activity: [{ text: 'Short walks daily.', source_quote: 'Short walks daily.' }],
            follow_ups: [
              {
                instruction: 'Clinic check',
                when: null,
                bring: ['discharge papers'],
                source_quote: 'Clinic check; bring discharge papers.',
              },
            ],
          },
        },
      },
    ],
    undefined,
  );

  assert.ok(bundle);
  const rendered = planTextInLanguage({ ...bundle, patientTextEn: undefined, patientText: '' }, 'en');
  assert.ok(rendered);
  assert.match(rendered, /DrugWithFood: Take 10 mg once daily with food\./);
  assert.match(rendered, /DrugWithoutFood: Take 20 mg once daily without food\./);
  assert.match(rendered, /DrugUnknownFood: Take 30 mg once daily\./);
  assert.ok(!rendered.includes('DrugUnknownFood: Take 30 mg once daily without food'));
  assert.match(rendered, /\nDiet\n- Eat soft foods\./);
  assert.match(rendered, /\nActivity & lifestyle\n- Short walks daily\./);
  assert.match(rendered, /- Clinic check Bring: discharge papers\./);
});

test('current API response without carePlan remains supported and keeps hasStructuredCarePlan false', async (t) => {
  process.env.EXPO_PUBLIC_MEDPLAIN_API_URL = 'http://127.0.0.1:8000';
  t.mock.method(globalThis, 'fetch', async () =>
    Response.json({
      patients: [
        {
          id: 'patient-created-legacy',
          dataId: 'patient-created-legacy',
          name: 'Legacy Patient',
          role: 'patient',
          language: 'en',
          diagnosis: 'Type 2 diabetes',
          generation: baseReadyGeneration,
        },
      ],
    }),
  );

  const accounts = await fetchPatientAccounts();
  const bundle = resolvePatientBundleForAccount('patient-created-legacy', accounts, undefined);
  assert.ok(bundle);
  assert.equal(bundle.review.verified, true);
  assert.equal(bundle.hasStructuredCarePlan, false);
  assert.equal(bundle.patientTextEn, baseReadyGeneration.english);
  assert.equal(bundle.patientTextTe, baseReadyGeneration.telugu);
});

test('held server-created accounts withhold clinical content and translate flags safely', () => {
  const rawFlag = 'Checker could not trace "750 mg" to the discharge summary.';
  const heldAccount = {
    id: 'patient-created-held',
    name: 'Held Patient',
    role: 'patient',
    dataId: 'patient-created-held',
    language: 'en',
    generation: {
      status: 'failed',
      message: 'The server flagged this plan and withheld its artifacts.',
      flags: [rawFlag],
    },
  };

  const bundle = resolvePatientBundleForAccount('patient-created-held', [heldAccount], undefined);
  assert.ok(bundle);
  assert.equal(bundle.review.verified, false);
  assert.deepEqual(bundle.medications, []);
  assert.equal(bundle.patientText, '');
  assert.equal(bundle.fridgePdf, null);
  assert.equal(bundle.review.flags[0], rawFlag);

  const patientText = patientFlagText(bundle.review.flags[0]);
  assert.ok(!patientText.includes('Checker'));
  assert.match(patientText, /"750 mg"/);
});

test('refreshing a released plan into a held plan immediately withholds stale verified content', async () => {
  const releasedAccount = {
    id: 'patient-created-1',
    name: 'Maya Rao',
    role: 'patient',
    dataId: 'patient-created-1',
    language: 'en',
    diagnosis: 'Type 2 diabetes',
    generation: baseReadyGeneration,
  };
  const initialBundle = resolvePatientBundleForAccount(
    'patient-created-1',
    [releasedAccount],
    undefined,
  );
  assert.equal(initialBundle?.review.verified, true);
  assert.equal(initialBundle?.patientTextEn, baseReadyGeneration.english);

  const heldServerAccount = {
    id: 'patient-created-1',
    name: 'Maya Rao',
    role: 'patient',
    dataId: 'patient-created-1',
    language: 'en',
    generation: {
      status: 'failed',
      message: 'The server flagged this plan and withheld its artifacts.',
      flags: ['Unused safety instruction: Seek urgent care for chest pain.'],
    },
  };

  const outcome = await refreshAccountsState(
    [releasedAccount],
    'patient-created-1',
    async () => [heldServerAccount],
    mergePatientAccounts,
  );

  assert.equal(outcome.error, null);
  assert.equal(outcome.refreshedCurrentUser?.generation?.status, 'failed');

  const refreshedBundle = resolvePatientBundleForAccount(
    'patient-created-1',
    outcome.accounts,
    undefined,
  );
  assert.ok(refreshedBundle);
  assert.equal(refreshedBundle.review.verified, false);
  assert.equal(refreshedBundle.patientText, '');
  assert.equal(refreshedBundle.patientTextEn, undefined);
  assert.equal(refreshedBundle.patientTextTe, undefined);
  assert.deepEqual(refreshedBundle.timetable, []);
  assert.equal(refreshedBundle.fridgePdf, null);
});

test('refresh network failure handles errors gracefully without crashing', async () => {
  const existingAccount = {
    id: 'patient-created-1',
    name: 'Maya Rao',
    role: 'patient',
    dataId: 'patient-created-1',
    language: 'en',
    generation: baseReadyGeneration,
  };

  const outcome = await refreshAccountsState(
    [existingAccount],
    'patient-created-1',
    async () => {
      throw new Error('The patient account request timed out. Check the demo server and retry.');
    },
    mergePatientAccounts,
  );

  assert.match(outcome.error ?? '', /timed out/i);
  assert.deepEqual(outcome.accounts, [existingAccount]);
  assert.equal(outcome.refreshedCurrentUser, undefined);
});

test('language selection switches between English and Telugu plan text cleanly', () => {
  const bilingualBundle = {
    id: 'patient-bilingual',
    name: 'Ravi Kumar',
    language: 'en',
    diagnosis: 'Hypertension',
    patientText: 'Fallback narrative',
    patientTextEn: 'English care plan text.',
    patientTextTe: 'తెలుగు సంరక్షణ ప్రణాళిక పాఠ్యం.',
    medications: [],
    timetable: [],
    fridgePdf: null,
    review: { verified: true, flags: [], needsReview: false },
  };

  assert.equal(planTextInLanguage(bilingualBundle, 'en'), 'English care plan text.');
  assert.equal(
    planTextInLanguage(bilingualBundle, 'te'),
    'తెలుగు సంరక్షణ ప్రణాళిక పాఠ్యం.',
  );
});

test('structured care plan builds localized English and Telugu cards while preserving narrative compatibility', () => {
  const narrativeBundled = resolvePatientBundleForAccount(
    'patient-b',
    [{ id: 'patient-b', name: 'Patient B', role: 'patient', dataId: 'patient-b', language: 'en' }],
    {
      id: 'patient-b',
      language: 'en',
      review: { verified: true, flags: [], reviewer: null, timestamp: null },
      diagnosisSummary: { text: 'Diabetes', source_quote: '' },
      medications: [],
      warnings: [],
      followUps: [],
      lifestyleAdvice: [],
      instructions: [],
      diet: [],
      stopMedicines: [],
      woundCare: [],
      continuePreviousMedications: false,
      patientText: 'Narrative EN',
      patientTextEn: 'Narrative EN',
      patientTextTe: 'తెలుగు కథనం.',
      timetable: [],
      fridgeSheet: {
        title: 'Medicine schedule',
        diagnosis: 'Diabetes',
        medicines: [],
        warnings: [],
        stopMedicines: [],
        followUps: [],
        continuePreviousMedications: false,
      },
      sourceText: '',
      fridgePdf: null,
    },
  );
  assert.ok(narrativeBundled);
  assert.equal(buildStructuredPlanPresentation(narrativeBundled, 'te'), null);
  assert.equal(buildStructuredPlanPresentation(narrativeBundled, 'en'), null);

  const serverAccount = {
    id: 'patient-created-te',
    name: 'Lakshmi Devi',
    role: 'patient',
    dataId: 'patient-created-te',
    language: 'te',
    diagnosis: 'Type 2 diabetes.',
    generation: {
      status: 'ready',
      english: 'English care plan summary.',
      telugu: [
        'మీ ఆరోగ్యం: టైప్ 2 డయాబెటిస్.',
        'మీ మందులు',
        '- Metformin 500 mg (రక్తంలో చక్కెర నియంత్రణ): రోజుకు రెండు సార్లు, భోజనంతో, 14 రోజులు తీసుకోండి.',
        '',
        'ఆపాల్సిన మందులు',
        '- Aspirin 81 mg ఆపండి.',
        '',
        'అలెర్జీలు',
        '- పెన్సిలిన్ దద్దుర్లు కలిగిస్తుంది.',
        '',
        'నియంత్రణలు',
        '- 1 వారం డ్రైవింగ్ చేయవద్దు.',
        '',
        'జాగ్రత్తగా ఉండండి',
        '- ఛాతీ నొప్పి వస్తే వెంటనే ఆసుపత్రికి వెళ్ళండి.',
        '',
        'తదుపరి సందర్శన',
        '- 1 వారంలో క్లినిక్ సందర్శించండి.',
        '- తీసుకురావాల్సినవి: బ్లడ్ షుగర్ లాగ్',
        '',
        'రోజువారీ అలవాట్లు',
        '- ఆహారం: తక్కువ ఉప్పు ఆహారం తీసుకోండి.',
        '- రోజూ 15 నిమిషాలు నడవండి.',
      ].join('\n'),
      timetable: [
        {
          medicine: 'Metformin',
          dose: '500 mg',
          frequency: 'at 8:00 AM and 8:00 PM',
          duration: '14 days',
          slots: { morning: '500 mg', afternoon: '', night: '500 mg', asNeeded: '' },
          explicitTimes: ['08:00', '20:00'],
          timingSource: 'explicit_clock',
          startDate: '2026-12-15',
          endDate: '2026-12-28',
        },
      ],
      pdf: 'data:application/pdf;base64,JVBERi0xLjQK',
      carePlan: {
        diagnosis_summary: { text: 'Type 2 diabetes.' },
        medications: [
          {
            name: 'Metformin',
            dose: '500 mg',
            route: 'by mouth',
            frequency: 'at 8:00 AM and 8:00 PM',
            duration_days: 14,
            duration_text: '14 days',
            with_food: true,
            explicit_times: ['08:00', '20:00'],
            timing_source: 'explicit_clock',
            start_date: '2026-12-15',
            end_date: '2026-12-28',
            plain_language_purpose: 'keeps blood sugar steady',
          },
        ],
        stop_medicines: [{ text: 'Aspirin 81 mg' }],
        allergies: [{ text: 'Penicillin causes rash.' }],
        restrictions: [{ text: 'Do not drive for 1 week.' }],
        continue_previous_medications: true,
        warnings: [
          { text: 'Seek urgent care for chest pain.' },
          { text: 'Internal diagnostic only', diagnostic: true },
        ],
        diet: [{ text: 'Low-salt meals.' }],
        activity: [{ text: 'Walk gently around the home.' }],
        lifestyle_advice: [{ text: 'Walk 15 minutes daily.' }],
        follow_ups: [
          {
            instruction: 'Surgical OPD review',
            when: 'in 1 week',
            bring: ['blood sugar log'],
          },
        ],
      },
    },
  };
  const structuredBundle = resolvePatientBundleForAccount('patient-created-te', [serverAccount], undefined);
  assert.ok(structuredBundle);

  const enPresentation = buildStructuredPlanPresentation(structuredBundle, 'en');
  assert.ok(enPresentation);
  assert.equal(enPresentation.copy.medicines, 'Your medicines');
  assert.equal(enPresentation.medications[0].name, 'Metformin');
  assert.equal(enPresentation.medications[0].explicitTimesText, 'Explicit times: 08:00, 20:00');
  assert.equal(enPresentation.warnings.length, 1);

  const tePresentation = buildStructuredPlanPresentation(structuredBundle, 'te');
  assert.ok(tePresentation);
  assert.equal(tePresentation.copy.medicines, 'మీ మందులు');
  assert.equal(tePresentation.copy.diet, 'ఆహారం');
  assert.equal(tePresentation.copy.activityLifestyle, 'కార్యకలాపాలు & జీవనశైలి');
  assert.equal(tePresentation.diagnosisText, 'టైప్ 2 డయాబెటిస్.');
  assert.equal(tePresentation.medications[0].name, 'Metformin');
  assert.match(tePresentation.medications[0].translatedSummary ?? '', /500 mg/);
  assert.equal(tePresentation.medications[0].explicitTimesText, 'నిర్దిష్ట సమయాలు: 08:00, 20:00');
  assert.equal(tePresentation.medications[0].durationText, null);
  assert.equal(tePresentation.medications[0].dateWindowText, '2026-12-15 నుండి 2026-12-28');
  assert.equal(tePresentation.medications[0].foodGuidanceText, 'భోజనంతో తీసుకోండి');
  assert.equal(tePresentation.allergies[0].text, 'పెన్సిలిన్ దద్దుర్లు కలిగిస్తుంది.');
  assert.equal(tePresentation.restrictions[0].text, '1 వారం డ్రైవింగ్ చేయవద్దు.');
  assert.equal(tePresentation.warnings.length, 1);
  assert.equal(tePresentation.warnings[0].text, 'ఛాతీ నొప్పి వస్తే వెంటనే ఆసుపత్రికి వెళ్ళండి.');
  assert.equal(tePresentation.diet[0].text, 'తక్కువ ఉప్పు ఆహారం తీసుకోండి.');
  assert.deepEqual(
    tePresentation.activityAndLifestyle.map((item) => item.text),
    ['Walk gently around the home.', 'రోజూ 15 నిమిషాలు నడవండి.'],
  );
  assert.equal(tePresentation.followUps[0].primaryText, '1 వారంలో క్లినిక్ సందర్శించండి.');
  assert.equal(tePresentation.followUps[0].bringText, 'తీసుకురావాల్సినవి: బ్లడ్ షుగర్ లాగ్');
});

test('bundled patient-b.json renders English and Telugu structured sections cleanly', () => {
  const patientB = JSON.parse(
    fs.readFileSync(path.resolve('src/data/patient-b.json'), 'utf-8'),
  );
  const enBundle = resolvePatientBundleForAccount(
    'patient-b',
    [{ id: 'patient-b', name: 'Patient B · English', role: 'patient', dataId: 'patient-b', language: 'en' }],
    patientB,
  );
  assert.ok(enBundle);
  const enPresentation = buildStructuredPlanPresentation(enBundle, 'en');
  assert.ok(enPresentation);
  assert.equal(enPresentation.medications.length, 2);
  assert.equal(enPresentation.medications[0].name, 'Metformin');
  assert.equal(enPresentation.medications[1].name, 'Amlodipine');
  assert.equal(enPresentation.warnings.length, 2);
  assert.equal(enPresentation.followUps.length, 1);
  assert.equal(enPresentation.activityAndLifestyle.length, 2);

  const tePresentation = buildStructuredPlanPresentation(enBundle, 'te');
  assert.ok(tePresentation);
  assert.match(tePresentation.diagnosisText, /టైప్\s*2 డయాబెటిస్ మెల్లిటస్/);
  assert.match(tePresentation.diagnosisText, /స్థిరంగా ఉన్నారు/);
  assert.equal(tePresentation.medications.length, 2);
  assert.match(tePresentation.medications[0].translatedSummary ?? '', /Metformin 500 mg/);
  assert.match(tePresentation.medications[1].translatedSummary ?? '', /Amlodipine 5 mg/);
  assert.equal(tePresentation.warnings.length, 2);
  assert.match(tePresentation.warnings[0].text, /క్లినిషియన్‌కు కాల్ చేయండి/);
  assert.match(tePresentation.warnings[1].text, /ఛాతి నొప్పి/);
  assert.equal(tePresentation.followUps.length, 1);
  assert.match(tePresentation.followUps[0].primaryText, /2 వారాల్లో/);
  assert.match(tePresentation.followUps[0].primaryText, /మందులను చూపించండి/);
  assert.equal(tePresentation.activityAndLifestyle.length, 2);
  assert.match(tePresentation.activityAndLifestyle[0].text, /సమతుల్య భోజనాలు/);
  assert.match(tePresentation.activityAndLifestyle[1].text, /నీరు తాగండి/);

  // Real patient-b.json with missing Telugu text preserves English structured fields cleanly.
  const withoutTe = buildStructuredPlanPresentation({ ...enBundle, patientTextTe: undefined }, 'te');
  assert.ok(withoutTe);
  assert.equal(withoutTe.diagnosisText, enBundle.diagnosisSummary.text);
  assert.equal(withoutTe.medications[0].translatedSummary, null);
  assert.equal(withoutTe.medications[0].purpose, 'keeps your blood sugar under control');

  // Real patient-b.json with an extra warning bullet refuses index-shifting and preserves English warnings.
  const extraWarningTe = enBundle.patientTextTe.replace(
    'జాగ్రత్తగా ఉండండి\n',
    'జాగ్రత్తగా ఉండండి\n- అదనపు హెచ్చరిక\n',
  );
  const withExtraWarning = buildStructuredPlanPresentation(
    { ...enBundle, patientTextTe: extraWarningTe },
    'te',
  );
  assert.ok(withExtraWarning);
  assert.deepEqual(
    withExtraWarning.warnings.map((item) => item.text),
    [
      'Call your clinician for persistent vomiting or unusually high home blood sugar.',
      'Seek urgent care for chest pain or difficulty breathing.',
    ],
  );
});

test('Telugu alignment protects against missing, extra, swapped, and fallback items', () => {
  const account = {
    id: 'patient-align-1',
    name: 'Test Patient',
    role: 'patient',
    dataId: 'patient-align-1',
    language: 'te',
    diagnosis: 'Post-op care',
    generation: {
      ...baseReadyGeneration,
      telugu: [
        '- Post-op recovery after surgery.',
        'మీ మందులు',
        '- Amlodipine 5 mg (రక్తపోటు): రోజుకు ఒకసారి తీసుకోండి.',
        '- Aspirin 75 mg (రక్తం గడ్డకట్టకుండా): రోజుకు ఒకసారి తీసుకోండి.',
        '',
        'జాగ్రత్తగా ఉండండి',
        '- ఛాతీ నొప్పి వస్తే వెంటనే రావాలి.',
        '',
        'రోజువారీ అలవాట్లు',
        '- Eat soft bland meals.',
        '- రోజూ 10 నిమిషాలు నడవండి.',
      ].join('\n'),
      carePlan: {
        diagnosis_summary: { text: 'Recovering cleanly after surgery.' },
        medications: [
          {
            name: 'Metformin',
            dose: '500 mg',
            frequency: 'twice daily',
            duration_days: 7,
            duration_text: '7 days',
            plain_language_purpose: 'controls blood sugar',
          },
          {
            name: 'Amlodipine',
            dose: '5 mg',
            frequency: 'once daily',
            duration_days: 5,
            duration_text: '5 days',
            plain_language_purpose: 'lowers blood pressure',
          },
        ],
        warnings: [
          { text: 'Call for fever.' },
          { text: 'Seek urgent care for chest pain.' },
        ],
        diet: [{ text: 'Eat soft bland meals.' }],
        lifestyle_advice: [{ text: 'Walk 10 minutes daily.' }],
        follow_ups: [],
      },
    },
  };

  const bundle = resolvePatientBundleForAccount('patient-align-1', [account], undefined);
  assert.ok(bundle);
  const aligned = buildStructuredPlanPresentation(bundle, 'te');
  assert.ok(aligned);

  // Diagnosis fell back without `మీ ఆరోగ్యం:` -> preserves structured English meaning explicitly.
  assert.equal(aligned.diagnosisText, 'Recovering cleanly after surgery.');

  // Drug 0 expected Metformin but line 0 held Amlodipine; Drug 1 expected Amlodipine but held Aspirin -> neither misassigns!
  assert.equal(aligned.medications[0].translatedSummary, null);
  assert.equal(aligned.medications[0].purpose, 'controls blood sugar');
  assert.equal(aligned.medications[0].durationText, '7 రోజులు');
  assert.equal(aligned.medications[1].translatedSummary, null);
  assert.equal(aligned.medications[1].purpose, 'lowers blood pressure');
  assert.equal(aligned.medications[1].durationText, '5 రోజులు');

  // Missing translation (1 Telugu warning for 2 English warnings) -> neither item shifts!
  assert.deepEqual(
    aligned.warnings.map((item) => item.text),
    ['Call for fever.', 'Seek urgent care for chest pain.'],
  );

  // Unprefixed diet fallback stays in Diet and keeps lifestyleAdvice paired cleanly.
  assert.deepEqual(
    aligned.diet.map((item) => item.text),
    ['Eat soft bland meals.'],
  );
  assert.deepEqual(
    aligned.activityAndLifestyle.map((item) => item.text),
    ['రోజూ 10 నిమిషాలు నడవండి.'],
  );

  // Extra translation bullet or mismatched medication count refuses positional shift.
  const mismatchedExtra = {
    ...bundle,
    patientTextTe: [
      'మీ ఆరోగ్యం: స్థిరంగా ఉంది.',
      'మీ మందులు',
      '- Metformin 500 mg (చక్కెర): రోజుకు రెండు సార్లు తీసుకోండి.',
      '- Amlodipine 5 mg (రక్తపోటు): రోజుకు ఒకసారి తీసుకోండి.',
      '- Extra Med 10 mg: రాత్రి వేసుకోండి.',
      '',
      'జాగ్రత్తగా ఉండండి',
      '- హెచ్చరిక 1.',
      '- హెచ్చరిక 2.',
      '- అదనపు హెచ్చరిక 3.',
      '',
      'రోజువారీ అలవాట్లు',
      '- రోజూ 10 నిమిషాలు నడవండి.',
    ].join('\n'),
  };
  const extraCheck = buildStructuredPlanPresentation(mismatchedExtra, 'te');
  assert.ok(extraCheck);
  assert.equal(extraCheck.medications[0].translatedSummary, null);
  assert.equal(extraCheck.medications[1].translatedSummary, null);
  assert.deepEqual(
    extraCheck.warnings.map((item) => item.text),
    ['Call for fever.', 'Seek urgent care for chest pain.'],
  );
  assert.deepEqual(
    extraCheck.diet.map((item) => item.text),
    ['Eat soft bland meals.'],
  );
  assert.deepEqual(
    extraCheck.activityAndLifestyle.map((item) => item.text),
    ['Walk 10 minutes daily.'],
  );
});

test('refreshAccountsState handles offline unconfigured mode, error preservation, and deleted server accounts', async () => {
  const createdAccount = {
    id: 'patient-created-del',
    name: 'Deleted Patient',
    role: 'patient',
    dataId: 'patient-created-del',
    language: 'en',
    diagnosis: 'Type 2 diabetes',
    isCreated: true,
    generation: baseReadyGeneration,
  };

  // Bundled-only unconfigured mode keeps Patient A and B without reporting an error.
  const offlineOutcome = await refreshAccountsState(
    [],
    'patient-a',
    async () => ({
      status: 'not_configured',
      accounts: mergePatientAccounts([]),
      serverCreatedCount: 0,
    }),
    mergePatientAccounts,
  );
  assert.equal(offlineOutcome.syncStatus, 'not_configured');
  assert.equal(offlineOutcome.error, null);
  assert.equal(offlineOutcome.refreshedCurrentUser?.id, 'patient-a');

  // Failed server request reports error and does not pretend server is empty.
  const errorOutcome = await refreshAccountsState(
    [createdAccount],
    'patient-created-del',
    async () => {
      throw new Error('The patient server returned HTTP 503.');
    },
    mergePatientAccounts,
  );
  assert.equal(errorOutcome.syncStatus, 'error');
  assert.match(errorOutcome.error ?? '', /503/);
  assert.equal(errorOutcome.refreshedCurrentUser, undefined);
  assert.equal(errorOutcome.accounts.length, 1);

  // When a previously signed-in server account is deleted on the server, refresh reports null and drops its bundle.
  const removedOutcome = await refreshAccountsState(
    [createdAccount],
    'patient-created-del',
    async () => ({
      status: 'empty',
      accounts: mergePatientAccounts([]),
      serverCreatedCount: 0,
    }),
    mergePatientAccounts,
  );
  assert.equal(removedOutcome.syncStatus, 'empty');
  assert.equal(removedOutcome.error, null);
  assert.equal(removedOutcome.refreshedCurrentUser, null);
  assert.equal(
    resolvePatientBundleForAccount('patient-created-del', removedOutcome.accounts, undefined),
    undefined,
  );
});

test('clinician-confirmed medication times serialize in both English and Telugu while SOS excludes confirmed times', () => {
  const bundle = resolvePatientBundleForAccount(
    'patient-created-confirmed',
    [
      {
        id: 'patient-created-confirmed',
        name: 'Confirmed Patient',
        role: 'patient',
        dataId: 'patient-created-confirmed',
        language: 'te',
        diagnosis: 'Hypertension',
        generation: {
          status: 'ready',
          english: 'Summary text',
          telugu: 'మీ ఆరోగ్యం: రక్తపోటు.\n\nమీ మందులు\n- Amlodipine 5 mg: రోజుకు ఒకసారి.',
          timetable: [],
          pdf: 'data:application/pdf;base64,JVBERi0xLjQK',
          carePlan: {
            diagnosis_summary: { text: 'Hypertension' },
            medications: [
              {
                name: 'Amlodipine',
                dose: '5 mg',
                frequency: 'OD',
                duration_days: 5,
                duration_text: '5 days',
                route: 'oral',
                with_food: null,
                explicit_times: [],
                confirmed_times: ['08:00'],
                confirmed_times_by: 'clinic',
                confirmed_times_at: '2026-12-18T10:00:00Z',
                timing_source: 'clinician_confirmed',
              },
              {
                name: 'Paracetamol',
                dose: '500 mg',
                frequency: 'SOS',
                duration_days: null,
                duration_text: null,
                route: null,
                with_food: null,
                explicit_times: [],
                confirmed_times: ['09:00'],
                timing_source: 'as_needed',
              },
            ],
          },
        },
      },
    ],
    undefined,
  );

  assert.ok(bundle);
  assert.deepEqual(bundle.medications[0].confirmed_times, ['08:00']);
  assert.equal(bundle.medications[0].confirmed_times_by, 'clinic');
  assert.equal(bundle.medications[0].timing_source, 'clinician_confirmed');

  const enPresentation = buildStructuredPlanPresentation(bundle, 'en');
  assert.ok(enPresentation);
  assert.equal(enPresentation.medications[0].confirmedTimesText, 'Clinician-confirmed times: 08:00');
  assert.equal(enPresentation.medications[0].explicitTimesText, null);
  assert.equal(enPresentation.medications[1].confirmedTimesText, null);

  const tePresentation = buildStructuredPlanPresentation(bundle, 'te');
  assert.ok(tePresentation);
  assert.equal(tePresentation.medications[0].confirmedTimesText, 'వైద్యులు నిర్ధారించిన సమయాలు: 08:00');
  assert.equal(tePresentation.medications[1].confirmedTimesText, null);
});
