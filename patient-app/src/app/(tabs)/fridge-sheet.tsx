import { File, Paths } from 'expo-file-system';
import { useState } from 'react';
import { Image, Platform, Pressable, StyleSheet, Text, View } from 'react-native';

import { Card, colors, PatientScreen, PlanHeld, SectionTitle, textStyles } from '@/components/PatientScreen';
import { fonts, sizes, space } from '@/theme';
import {
  FRIDGE_SHEET_COPY,
  fridgeMedicineKey,
  resolveFridgePdfSource,
} from '@/fridgeSheetPdf';
import {
  useCurrentPatientBundle,
  useCurrentPatientLanguage,
} from '@/hooks/useCurrentPatientBundle';

const BUNDLED_PDF_ASSETS: Record<string, number | { uri?: string } | string> = {
  'assets/fridge-sheets/patient-b.pdf': require('../../../assets/fridge-sheets/patient-b.pdf'),
};

function resolveBundledAssetUri(assetPath: string): string | null {
  const assetModule = BUNDLED_PDF_ASSETS[assetPath];
  if (!assetModule) return null;
  if (typeof assetModule === 'string') return assetModule;
  if (typeof assetModule === 'object' && typeof assetModule.uri === 'string') {
    return assetModule.uri;
  }
  const resolved = Image.resolveAssetSource(assetModule);
  return resolved?.uri ?? null;
}

export default function FridgeSheetScreen() {
  const bundle = useCurrentPatientBundle();
  const language = useCurrentPatientLanguage();
  const copy = FRIDGE_SHEET_COPY[language];
  const [pdfError, setPdfError] = useState('');

  if (!bundle) {
    return (
      <PatientScreen title={copy.title}>
        <Card>
          <Text style={textStyles.body}>{copy.noPlanBody}</Text>
        </Card>
      </PatientScreen>
    );
  }
  if (!bundle.review.verified) {
    return <PlanHeld bundle={bundle} />;
  }

  const bodyStyle = language === 'te' ? [textStyles.body, styles.bodyTe] : textStyles.body;
  const resolvedPdf = resolveFridgePdfSource(bundle.fridgePdf, resolveBundledAssetUri);
  if (resolvedPdf.kind !== 'none') {
    return (
      <PatientScreen title={copy.title}>
        <Card>
          <Pressable
            accessibilityRole="button"
            style={({ pressed }) => [styles.primaryButton, pressed && styles.primaryButtonPressed]}
            onPress={() => {
              setPdfError('');
              const openAction =
                resolvedPdf.kind === 'base64'
                  ? openGeneratedBase64Pdf(bundle.id, resolvedPdf.base64)
                  : openAssetUriPdf(bundle.id, resolvedPdf.uri);
              void openAction.catch(() => {
                setPdfError(copy.openError);
              });
            }}
          >
            <Text style={styles.primaryButtonText}>{copy.openPdfButton}</Text>
          </Pressable>
          {resolvedPdf.kind === 'uri' ? (
            <Text style={textStyles.muted}>{copy.openBundledHint}</Text>
          ) : null}
          {pdfError ? (
            <Text accessibilityLiveRegion="polite" style={styles.errorText}>
              {pdfError}
            </Text>
          ) : null}
        </Card>
      </PatientScreen>
    );
  }

  const fridge = bundle.fridgeSheet;

  return (
    <PatientScreen title={copy.title} subtitle={fridge.diagnosis}>
      <Card>
        <SectionTitle>{copy.scheduleHeading}</SectionTitle>
        {fridge.medicines.map((medicine, index) => (
          <View
            key={fridgeMedicineKey(medicine, index)}
            style={[styles.item, index > 0 && styles.itemDivided]}
          >
            <Text style={textStyles.medicineName}>{medicine.medicine}</Text>
            <Text style={bodyStyle}>
              {[medicine.dose, medicine.frequency, medicine.duration].filter(Boolean).join(' · ')}
            </Text>
          </View>
        ))}
      </Card>

      {fridge.stopMedicines.length ? (
        <Card>
          <SectionTitle>{copy.stopMedicinesHeading}</SectionTitle>
          {fridge.stopMedicines.map((item, index) => (
            <Text key={`stop-${index}-${item.source_quote}`} style={bodyStyle}>
              {item.text || item.source_quote}
            </Text>
          ))}
        </Card>
      ) : null}

      {fridge.continuePreviousMedications ? (
        <Card>
          <SectionTitle>{copy.previousMedicinesHeading}</SectionTitle>
          <Text style={bodyStyle}>{copy.previousMedicinesBody}</Text>
        </Card>
      ) : null}

      {fridge.warnings.length ? (
        <Card>
          <SectionTitle>{copy.warningsHeading}</SectionTitle>
          {fridge.warnings.map((warning, index) => (
            <Text key={`warn-${index}-${warning}`} style={bodyStyle}>
              {warning}
            </Text>
          ))}
        </Card>
      ) : null}

      {fridge.followUps.length ? (
        <Card>
          <SectionTitle>{copy.followUpHeading}</SectionTitle>
          {fridge.followUps.map((followUp, index) => (
            <Text key={`fu-${index}-${followUp.source_quote}`} style={bodyStyle}>
              {[followUp.when, followUp.instruction].filter(Boolean).join(' · ')}
            </Text>
          ))}
        </Card>
      ) : null}
    </PatientScreen>
  );
}

const styles = StyleSheet.create({
  primaryButton: {
    minHeight: 48,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: space.x4,
    paddingVertical: 14,
    borderRadius: 6,
    backgroundColor: colors.accent,
  },
  primaryButtonPressed: {
    opacity: 0.85,
  },
  primaryButtonText: {
    color: colors.onAccent,
    fontFamily: fonts.sans,
    fontSize: 16,
    fontWeight: '600',
  },
  errorText: {
    color: colors.hold,
    fontFamily: fonts.sans,
    fontSize: sizes.small,
    lineHeight: 20,
  },
  item: {
    gap: space.x1,
    paddingTop: space.x2,
  },
  itemDivided: {
    borderTopWidth: 1,
    borderTopColor: colors.rule,
    paddingTop: space.x3,
  },
  bodyTe: {
    lineHeight: 28,
  },
});

async function openGeneratedBase64Pdf(id: string, base64: string): Promise<void> {
  if (Platform.OS === 'web') {
    const bytes = Uint8Array.from(atob(base64), (char) => char.charCodeAt(0));
    const url = URL.createObjectURL(new Blob([bytes], { type: 'application/pdf' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = `${id}-fridge-sheet.pdf`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 30_000);
    return;
  }
  const pdf = new File(Paths.cache, `${id}-fridge-sheet.pdf`);
  await pdf.write(base64, { encoding: 'base64' });
  await pdf.preview({ mimeType: 'application/pdf' });
}

async function openAssetUriPdf(id: string, uri: string): Promise<void> {
  if (Platform.OS === 'web') {
    const link = document.createElement('a');
    link.href = uri;
    link.download = `${id}-fridge-sheet.pdf`;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    link.click();
    return;
  }
  const cacheFile = new File(Paths.cache, `${id}-fridge-sheet.pdf`);
  if (/^https?:\/\//i.test(uri)) {
    const downloaded = await File.downloadFileAsync(uri, cacheFile, { idempotent: true });
    await downloaded.preview({ mimeType: 'application/pdf' });
    return;
  }
  if (/^(?:file|content):\/\//i.test(uri)) {
    await new File(uri).preview({ mimeType: 'application/pdf' });
    return;
  }
  throw new Error(`Unsupported bundled PDF URI: ${uri}`);
}
