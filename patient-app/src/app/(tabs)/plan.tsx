import { StyleSheet, Text, View } from 'react-native';

import {
  Card,
  colors,
  PatientScreen,
  PlanHeld,
  SectionTitle,
  textStyles,
} from '@/components/PatientScreen';
import {
  useCurrentPatientBundle,
  useCurrentPatientLanguage,
} from '@/hooks/useCurrentPatientBundle';
import { planTextInLanguage } from '@/hooks/planLanguage';
import { buildStructuredPlanPresentation, PLAN_SCREEN_COPY } from '@/planSections';
import { label, sizes, space } from '@/theme';

export default function PlanScreen() {
  const bundle = useCurrentPatientBundle();
  const selectedLanguage = useCurrentPatientLanguage();
  const copy = PLAN_SCREEN_COPY[selectedLanguage];

  if (!bundle) {
    return (
      <PatientScreen title={copy.noPlanTitle}>
        <Card>
          <Text style={textStyles.body}>{copy.noPlanBody}</Text>
        </Card>
      </PatientScreen>
    );
  }
  if (!bundle.review.verified) {
    return <PlanHeld bundle={bundle} />;
  }

  const localizedPlan = planTextInLanguage(bundle, selectedLanguage);
  const structured = buildStructuredPlanPresentation(bundle, selectedLanguage);
  const bodyStyle = selectedLanguage === 'te' ? styles.planTe : textStyles.body;

  return (
    <PatientScreen title={copy.heading} subtitle={copy.subheading}>
      {!structured ? (
        <Card>
          {localizedPlan ? (
            <Text style={bodyStyle}>{localizedPlan}</Text>
          ) : (
            <Text style={textStyles.body}>{copy.missingTeBody}</Text>
          )}
        </Card>
      ) : (
        <>
          {structured.diagnosisText ? (
            <Card>
              <Text style={styles.sourceLabel}>{structured.copy.diagnosis}</Text>
              <Text style={bodyStyle}>{structured.diagnosisText}</Text>
            </Card>
          ) : null}

          {structured.medications.length > 0 ? (
            <Card>
              <SectionTitle>{structured.copy.medicines}</SectionTitle>
              {structured.medications.map((medicine, index) => (
                <View
                  key={medicine.key}
                  style={[styles.item, index > 0 && styles.itemDivided]}
                >
                  <Text style={textStyles.medicineName}>{medicine.name}</Text>
                  {medicine.translatedSummary ? (
                    <Text style={bodyStyle}>{medicine.translatedSummary}</Text>
                  ) : null}
                  {medicine.purpose ? (
                    <Text style={textStyles.muted}>{medicine.purpose}</Text>
                  ) : null}
                  {medicine.regimenSummary && !medicine.translatedSummary ? (
                    <Text style={textStyles.body}>{medicine.regimenSummary}</Text>
                  ) : null}
                  {medicine.explicitTimesText ? (
                    <Text style={textStyles.muted}>{medicine.explicitTimesText}</Text>
                  ) : null}
                  {medicine.confirmedTimesText ? (
                    <Text style={textStyles.muted}>{medicine.confirmedTimesText}</Text>
                  ) : null}
                  {medicine.durationText ? (
                    <Text style={textStyles.muted}>{medicine.durationText}</Text>
                  ) : null}
                  {medicine.dateWindowText ? (
                    <Text style={textStyles.muted}>{medicine.dateWindowText}</Text>
                  ) : null}
                  {medicine.foodGuidanceText ? (
                    <Text style={textStyles.muted}>{medicine.foodGuidanceText}</Text>
                  ) : null}
                </View>
              ))}
            </Card>
          ) : null}

          {structured.allergies.length > 0 ? (
            <Card>
              <SectionTitle>{structured.copy.allergies}</SectionTitle>
              {structured.allergies.map((item) => (
                <Text key={item.key} style={bodyStyle}>{item.text}</Text>
              ))}
            </Card>
          ) : null}

          {structured.restrictions.length > 0 ? (
            <Card>
              <SectionTitle>{structured.copy.restrictions}</SectionTitle>
              {structured.restrictions.map((item) => (
                <Text key={item.key} style={bodyStyle}>{item.text}</Text>
              ))}
            </Card>
          ) : null}

          {structured.stopMedicines.length > 0 ? (
            <Card>
              <SectionTitle>{structured.copy.stopMedicines}</SectionTitle>
              {structured.stopMedicines.map((item) => (
                <Text key={item.key} style={bodyStyle}>{item.text}</Text>
              ))}
            </Card>
          ) : null}

          {structured.continuePreviousMedications ? (
            <Card>
              <SectionTitle>{structured.copy.previousMedicines}</SectionTitle>
              <Text style={bodyStyle}>{structured.copy.previousMedicinesBody}</Text>
            </Card>
          ) : null}

          {structured.warnings.length > 0 ? (
            <View style={styles.warningCard}>
              <Text style={styles.warningLabel}>{structured.copy.warnings}</Text>
              {structured.warnings.map((warning) => (
                <Text key={warning.key} style={bodyStyle}>{warning.text}</Text>
              ))}
            </View>
          ) : null}

          {structured.followUps.length > 0 ? (
            <Card>
              <SectionTitle>{structured.copy.followUp}</SectionTitle>
              {structured.followUps.map((followUp, index) => (
                <View
                  key={followUp.key}
                  style={[styles.followUpItem, index > 0 && styles.itemDivided]}
                >
                  <Text style={bodyStyle}>{followUp.primaryText}</Text>
                  {followUp.bringText ? (
                    <Text style={textStyles.muted}>{followUp.bringText}</Text>
                  ) : null}
                </View>
              ))}
            </Card>
          ) : null}

          {structured.woundCare.length > 0 ? (
            <Card>
              <SectionTitle>{structured.copy.woundCare}</SectionTitle>
              {structured.woundCare.map((item) => (
                <Text key={item.key} style={bodyStyle}>{item.text}</Text>
              ))}
            </Card>
          ) : null}

          {structured.diet.length > 0 ? (
            <Card>
              <SectionTitle>{structured.copy.diet}</SectionTitle>
              {structured.diet.map((item) => (
                <Text key={item.key} style={bodyStyle}>{item.text}</Text>
              ))}
            </Card>
          ) : null}

          {structured.activityAndLifestyle.length > 0 ? (
            <Card>
              <SectionTitle>{structured.copy.activityLifestyle}</SectionTitle>
              {structured.activityAndLifestyle.map((item) => (
                <Text key={item.key} style={bodyStyle}>{item.text}</Text>
              ))}
            </Card>
          ) : null}

          {structured.instructions.length > 0 ? (
            <Card>
              <SectionTitle>{structured.copy.instructions}</SectionTitle>
              {structured.instructions.map((item) => (
                <Text key={item.key} style={bodyStyle}>{item.text}</Text>
              ))}
            </Card>
          ) : null}

          {structured.otherAdvice.length > 0 ? (
            <Card>
              <SectionTitle>{structured.copy.otherAdvice}</SectionTitle>
              {structured.otherAdvice.map((item) => (
                <Text key={item.key} style={bodyStyle}>{item.text}</Text>
              ))}
            </Card>
          ) : null}

          {structured.conditionOnDischarge.length > 0 ? (
            <Card>
              <SectionTitle>{structured.copy.conditionOnDischarge}</SectionTitle>
              {structured.conditionOnDischarge.map((item) => (
                <Text key={item.key} style={bodyStyle}>{item.text}</Text>
              ))}
            </Card>
          ) : null}
        </>
      )}
    </PatientScreen>
  );
}

const styles = StyleSheet.create({
  item: {
    gap: 6,
    paddingTop: space.x3,
  },
  followUpItem: {
    gap: 6,
    paddingTop: space.x3,
  },
  itemDivided: {
    borderTopWidth: 1,
    borderTopColor: colors.rule,
  },
  sourceLabel: {
    ...label,
  },
  planTe: {
    color: colors.ink,
    fontSize: sizes.reading,
    lineHeight: 30,
  },
  warningCard: {
    gap: space.x2,
    padding: space.x4,
    borderWidth: 1,
    borderColor: colors.holdLine,
    borderLeftWidth: 4,
    borderLeftColor: colors.hold,
    borderRadius: 6,
    backgroundColor: colors.surface,
  },
  warningLabel: {
    ...label,
    color: colors.hold,
  },
});
