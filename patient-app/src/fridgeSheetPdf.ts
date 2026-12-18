import type { PatientLanguage } from './demoAccounts';
import type { TimetableEntry } from './types/carePlan';

export interface FridgeSheetCopy {
  title: string;
  noPlanBody: string;
  openPdfButton: string;
  openBundledHint: string;
  openError: string;
  scheduleHeading: string;
  stopMedicinesHeading: string;
  previousMedicinesHeading: string;
  previousMedicinesBody: string;
  warningsHeading: string;
  followUpHeading: string;
}

export const FRIDGE_SHEET_COPY: Record<PatientLanguage, FridgeSheetCopy> = {
  en: {
    title: 'Fridge sheet',
    noPlanBody: 'No plan to display.',
    openPdfButton: 'Open fridge sheet PDF',
    openBundledHint: 'Opens the printable one-page PDF included with this demo plan.',
    openError: 'Could not open the PDF on this device.',
    scheduleHeading: 'Medicine schedule',
    stopMedicinesHeading: 'Medicines to stop',
    previousMedicinesHeading: 'Continue previous medicines',
    previousMedicinesBody: 'Continue the medicines you were already taking as before.',
    warningsHeading: 'When to get help',
    followUpHeading: 'Next visit',
  },
  te: {
    title: 'ఫ్రిజ్ షీట్',
    noPlanBody: 'చూపించడానికి ప్రణాళిక లేదు.',
    openPdfButton: 'ఫ్రిజ్ షీట్ PDF తెరవండి',
    openBundledHint: 'ఈ ప్రణాళికతో ఉన్న ప్రింట్-సిద్ధమైన ఒక పేజీ PDFను తెరుస్తుంది.',
    openError: 'ఈ పరికరంలో PDFను తెరవడం సాధ్యం కాలేదు.',
    scheduleHeading: 'మందుల పట్టిక',
    stopMedicinesHeading: 'ఆపాల్సిన మందులు',
    previousMedicinesHeading: 'మునుపటి మందులు',
    previousMedicinesBody: 'ఇప్పటికే వాడుతున్న మందులను మునుపటిలాగే కొనసాగించండి.',
    warningsHeading: 'జాగ్రత్తగా ఉండండి',
    followUpHeading: 'తదుపరి సందర్శన',
  },
};

export type ResolvedFridgePdf =
  | { kind: 'base64'; base64: string }
  | { kind: 'uri'; uri: string; assetPath: string }
  | { kind: 'none' };

export function resolveFridgePdfSource(
  fridgePdf: string | null | undefined,
  resolveBundledUri: (assetPath: string) => string | null,
): ResolvedFridgePdf {
  if (!fridgePdf) {
    return { kind: 'none' };
  }
  const trimmed = fridgePdf.trim();
  const base64Prefix = 'data:application/pdf;base64,';
  if (trimmed.startsWith(base64Prefix)) {
    const base64 = trimmed.slice(base64Prefix.length).trim();
    return base64 ? { kind: 'base64', base64 } : { kind: 'none' };
  }

  const assetUri = resolveBundledUri(trimmed);
  if (assetUri && assetUri.trim()) {
    return { kind: 'uri', uri: assetUri.trim(), assetPath: trimmed };
  }
  return { kind: 'none' };
}

export function fridgeMedicineKey(medicine: TimetableEntry, index: number): string {
  return `${index}-${medicine.medicine}-${medicine.frequency}`;
}
