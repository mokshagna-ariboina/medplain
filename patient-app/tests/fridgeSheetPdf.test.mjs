import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';

import {
  FRIDGE_SHEET_COPY,
  fridgeMedicineKey,
  resolveFridgePdfSource,
} from '../src/fridgeSheetPdf.ts';

test('resolves server-generated base64 PDF and bundled Patient B PDF asset', () => {
  const serverResolved = resolveFridgePdfSource(
    'data:application/pdf;base64,JVBERi0xLjQK',
    () => null,
  );
  assert.deepEqual(serverResolved, { kind: 'base64', base64: 'JVBERi0xLjQK' });

  const patientB = JSON.parse(
    fs.readFileSync(path.resolve('src/data/patient-b.json'), 'utf-8'),
  );
  assert.equal(patientB.fridgePdf, 'assets/fridge-sheets/patient-b.pdf');
  assert.equal(fs.existsSync(path.resolve(patientB.fridgePdf)), true);

  const bundledResolved = resolveFridgePdfSource(patientB.fridgePdf, (assetPath) =>
    assetPath === 'assets/fridge-sheets/patient-b.pdf'
      ? 'http://localhost:8081/assets/fridge-sheets/patient-b.pdf'
      : null,
  );
  assert.deepEqual(bundledResolved, {
    kind: 'uri',
    uri: 'http://localhost:8081/assets/fridge-sheets/patient-b.pdf',
    assetPath: 'assets/fridge-sheets/patient-b.pdf',
  });

  assert.deepEqual(resolveFridgePdfSource(patientB.fridgePdf, () => null), { kind: 'none' });
  assert.deepEqual(resolveFridgePdfSource('data:application/pdf;base64,', () => null), {
    kind: 'none',
  });
});

test('localizes fridge-sheet copy cleanly and produces unique indexed keys for duplicate entries', () => {
  assert.equal(FRIDGE_SHEET_COPY.en.title, 'Fridge sheet');
  assert.equal(FRIDGE_SHEET_COPY.te.title, 'ఫ్రిజ్ షీట్');
  assert.equal(FRIDGE_SHEET_COPY.te.openPdfButton, 'ఫ్రిజ్ షీట్ PDF తెరవండి');
  assert.equal(FRIDGE_SHEET_COPY.te.scheduleHeading, 'మందుల పట్టిక');

  const key0 = fridgeMedicineKey(
    { medicine: 'Paracetamol', dose: '500 mg', frequency: 'once daily', duration: '3 days', slots: null },
    0,
  );
  const key1 = fridgeMedicineKey(
    { medicine: 'Paracetamol', dose: '500 mg', frequency: 'once daily', duration: '5 days', slots: null },
    1,
  );
  assert.notEqual(key0, key1);
});
