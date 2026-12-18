import { useState, type PropsWithChildren } from 'react';
import {
  ActivityIndicator,
  Platform,
  Pressable,
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { resolvePatientBundle } from '@/data/plans';
import { useSession } from '@/state/SessionContext';
import { patientFlagText } from '@/patientCopy';
import { colors, fonts, label, sizes, space } from '@/theme';
import type { PatientBundle } from '@/types/carePlan';

export { colors };

interface PatientScreenProps extends PropsWithChildren {
  title: string;
  subtitle?: string;
  eyebrow?: string;
}

export function PatientScreen({ title, subtitle, eyebrow, children }: PatientScreenProps) {
  const {
    currentUser,
    currentPatientId,
    accounts,
    accountsLoading,
    accountsSyncStatus,
    patientLanguages,
    setPatientLanguage,
    accountsError,
    refreshAccounts,
    storageError,
  } = useSession();
  const [refreshing, setRefreshing] = useState(false);
  const account = accounts.find((patient) => patient.dataId === currentPatientId);
  const staticBundle = currentPatientId ? resolvePatientBundle(currentPatientId) : undefined;
  const selectedLanguage = currentPatientId
    ? patientLanguages[currentPatientId] ??
      account?.language ??
      staticBundle?.language ??
      'en'
    : 'en';
  const isRefreshing = refreshing || accountsLoading;

  const refreshPlan = async () => {
    if (isRefreshing) return;
    setRefreshing(true);
    try {
      await refreshAccounts();
    } finally {
      setRefreshing(false);
    }
  };

  return (
    <SafeAreaView style={styles.safeArea} edges={['top']}>
      <ScrollView
        contentContainerStyle={styles.content}
        refreshControl={
          <RefreshControl refreshing={isRefreshing} onRefresh={() => void refreshPlan()} />
        }
      >
        <View style={styles.inner}>
          <View style={styles.heading}>
          <Text style={styles.eyebrow}>
            {eyebrow ?? account?.name ?? currentUser?.name ?? 'Patient demo'}
          </Text>
          <Text style={styles.title}>{title}</Text>
          {subtitle ? <Text style={styles.subtitle}>{subtitle}</Text> : null}
          {currentPatientId ? (
            <View style={styles.controlsRow}>
              <View style={styles.languageToggle}>
                {(['te', 'en'] as const).map((language) => (
                  <Pressable
                    key={language}
                    accessibilityRole="button"
                    accessibilityState={{ selected: selectedLanguage === language }}
                    onPress={() => setPatientLanguage(currentPatientId, language)}
                    style={[
                      styles.languageOption,
                      selectedLanguage === language && styles.languageSelected,
                    ]}
                  >
                    <Text
                      style={[
                        styles.languageText,
                        selectedLanguage === language && styles.languageTextSelected,
                      ]}
                    >
                      {language === 'te' ? 'తెలుగు' : 'English'}
                    </Text>
                  </Pressable>
                ))}
              </View>
              <Pressable
                accessibilityRole="button"
                accessibilityState={{ busy: isRefreshing, disabled: isRefreshing }}
                disabled={isRefreshing}
                onPress={() => void refreshPlan()}
                style={({ pressed }) => [
                  styles.refreshButton,
                  isRefreshing && styles.refreshButtonBusy,
                  pressed && !isRefreshing && styles.refreshButtonPressed,
                ]}
              >
                {isRefreshing ? (
                  <ActivityIndicator size="small" color={colors.accent} />
                ) : null}
                <Text style={styles.refreshText}>
                  {selectedLanguage === 'te'
                    ? isRefreshing ? 'తనిఖీ చేస్తోంది…' : 'తాజాకరించు'
                    : isRefreshing ? 'Refreshing…' : 'Refresh'}
                </Text>
              </Pressable>
            </View>
          ) : null}
        </View>
        {storageError ? <Text style={styles.storageError}>{storageError}</Text> : null}
        {accountsError ? <Text style={styles.storageError}>{accountsError}</Text> : null}
        {!accountsError && accountsSyncStatus === 'not_configured' ? (
          <Text style={textStyles.muted}>
            {selectedLanguage === 'te'
              ? 'ఆఫ్‌లైన్ డెమో మోడ్: సర్వర్ URL సెట్ చేయలేదు (బండిల్ చేసిన ప్రణాళిక చూపిస్తోంది).'
              : 'Offline bundled demo mode — EXPO_PUBLIC_MEDPLAIN_API_URL is not configured.'}
          </Text>
        ) : null}
        {children}
        </View>
      </ScrollView>
    </SafeAreaView>
  );
}

export function Card({ children }: PropsWithChildren) {
  return <View style={styles.card}>{children}</View>;
}

export function SectionTitle({ children }: PropsWithChildren) {
  return <Text style={styles.sectionTitle}>{children}</Text>;
}

/** The hold mark: a square with a bar, the same glyph the web page uses. */
export function HoldMark({ color = colors.hold }: { color?: string }) {
  return (
    <View style={[styles.mark, { borderColor: color }]}>
      <View style={[styles.markBar, { backgroundColor: color }]} />
    </View>
  );
}

/**
 * The server has not returned a verified plan, so no care artifacts are shown.
 */
export function PlanHeld({
  bundle,
  children,
}: PropsWithChildren<{ bundle: PatientBundle }>) {
  const { currentPatientId, accounts, patientLanguages } = useSession();
  if (bundle.review.verified) return null;
  const flags = bundle.review.flags;
  const account = accounts.find((patient) => patient.dataId === currentPatientId);
  const selectedLanguage = currentPatientId
    ? patientLanguages[currentPatientId] ?? account?.language ?? bundle.language
    : bundle.language;
  const isTe = selectedLanguage === 'te';

  return (
    <PatientScreen
      title={isTe ? 'ప్రణాళిక నిలిపివేయబడింది' : 'Plan held'}
      subtitle={
        isTe
          ? 'సర్వర్ నిర్ధారించిన ప్రణాళికను పంపే వరకు ఇది చూపించబడదు'
          : 'Not shown until the server returns a verified plan'
      }
    >
      <View style={styles.holdBand}>
        <View style={styles.holdHead}>
          <HoldMark />
          <Text style={styles.holdLabel}>
            {isTe ? 'సర్వర్ వద్ద నిలిపివేయబడింది' : 'Held by the server'}
          </Text>
        </View>
        <Text style={styles.holdHeadline}>
          {isTe ? 'ఈ ప్రణాళిక ఇంకా అందుబాటులో లేదు.' : 'This plan is not available yet.'}
        </Text>
        <Text style={textStyles.body}>
          {isTe
            ? 'సర్వర్ నిర్ధారించిన ప్రణాళికను పంపే వరకు సంరక్షణ ప్రణాళిక, మందుల సమయాలు, ఫ్రిజ్ షీట్ మరియు వాయిస్ నిలిపివేయబడతాయి. మళ్లీ తనిఖీ చేయడానికి రిఫ్రెష్ చేయండి.'
            : 'The plan, timetable, fridge sheet, and read-aloud stay hidden until the server returns a verified plan. Pull down or tap Refresh to check the plan status again.'}
        </Text>
      </View>
      {flags.length ? (
        <Card>
          <SectionTitle>
            {isTe ? 'ఎందుకు నిలిపివేయబడింది' : 'Why it is held'}
          </SectionTitle>
          {flags.map((flag, index) => (
            <View key={`${index}-${flag}`} style={styles.flagRow}>
              <Text style={styles.flagNumber}>{String(index + 1).padStart(2, '0')}</Text>
              <Text style={textStyles.body}>{patientFlagText(flag)}</Text>
            </View>
          ))}
        </Card>
      ) : null}
      {children}
    </PatientScreen>
  );
}

export const textStyles = StyleSheet.create({
  body: {
    color: colors.ink,
    fontFamily: fonts.serif,
    fontSize: sizes.reading,
    lineHeight: 26,
  },
  muted: {
    color: colors.muted,
    fontFamily: fonts.sans,
    fontSize: sizes.small,
    lineHeight: 21,
  },
  medicineName: {
    color: colors.ink,
    fontFamily: fonts.serif,
    fontSize: 19,
    lineHeight: 24,
    fontWeight: Platform.OS === 'android' ? '700' : '600',
  },
  action: {
    color: colors.accent,
    fontFamily: fonts.sans,
    fontSize: sizes.body,
    fontWeight: '600',
    paddingVertical: space.x1,
  },
});

const styles = StyleSheet.create({
  safeArea: {
    flex: 1,
    backgroundColor: colors.paper,
  },
  content: {
    paddingHorizontal: space.x5,
    paddingTop: space.x4,
    paddingBottom: space.x7,
  },
  inner: {
    width: '100%',
    maxWidth: 720,
    alignSelf: 'center',
    gap: space.x4,
  },
  heading: {
    gap: space.x1,
    paddingBottom: space.x3,
    borderBottomWidth: 1,
    borderBottomColor: colors.rule,
  },
  eyebrow: {
    ...label,
    color: colors.accent,
    marginBottom: space.x1,
  },
  title: {
    color: colors.ink,
    fontFamily: fonts.serif,
    fontSize: sizes.headline,
    lineHeight: 32,
    fontWeight: Platform.OS === 'android' ? '700' : '600',
    letterSpacing: -0.3,
  },
  subtitle: {
    color: colors.muted,
    fontFamily: fonts.sans,
    fontSize: sizes.small,
    lineHeight: 20,
  },
  card: {
    padding: space.x4,
    gap: space.x3,
    borderWidth: 1,
    borderColor: colors.rule,
    borderRadius: 6,
    backgroundColor: colors.surface,
  },
  sectionTitle: {
    color: colors.ink,
    fontFamily: fonts.serif,
    fontSize: 18,
    lineHeight: 23,
    fontWeight: Platform.OS === 'android' ? '700' : '600',
  },
  storageError: {
    color: colors.hold,
    fontFamily: fonts.sans,
    fontSize: sizes.small,
    lineHeight: 19,
  },
  controlsRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: space.x3,
    marginTop: space.x3,
    flexWrap: 'wrap',
  },
  languageToggle: {
    flexDirection: 'row',
    alignSelf: 'flex-start',
    borderWidth: 1,
    borderColor: colors.ruleStrong,
    borderRadius: 6,
    overflow: 'hidden',
  },
  refreshButton: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    minHeight: 44,
    gap: space.x2,
    paddingHorizontal: space.x3,
    paddingVertical: space.x2,
    borderWidth: 1,
    borderColor: colors.ruleStrong,
    borderRadius: 6,
    backgroundColor: colors.surface,
  },
  refreshButtonPressed: {
    backgroundColor: colors.accentSoft,
  },
  refreshButtonBusy: {
    opacity: 0.7,
  },
  refreshText: {
    color: colors.accent,
    fontFamily: fonts.sans,
    fontSize: sizes.small,
    fontWeight: '600',
  },
  languageOption: {
    minWidth: 84,
    minHeight: 44,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: space.x3,
    paddingVertical: space.x2,
    backgroundColor: colors.paper,
  },
  languageSelected: {
    backgroundColor: colors.accent,
  },
  languageText: {
    color: colors.muted,
    fontFamily: fonts.sans,
    fontSize: sizes.small,
    fontWeight: '600',
  },
  languageTextSelected: {
    color: colors.onAccent,
  },
  mark: {
    width: 22,
    height: 22,
    borderWidth: 1.5,
    alignItems: 'center',
    justifyContent: 'center',
  },
  markBar: {
    width: 10,
    height: 2.4,
  },
  holdBand: {
    gap: space.x3,
    padding: space.x4,
    borderWidth: 1,
    borderColor: colors.holdLine,
    borderLeftWidth: 4,
    borderLeftColor: colors.hold,
    borderRadius: 6,
    backgroundColor: colors.holdSoft,
  },
  holdHead: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.x2,
  },
  holdLabel: {
    ...label,
    color: colors.hold,
  },
  holdHeadline: {
    color: colors.ink,
    fontFamily: fonts.serif,
    fontSize: 19,
    lineHeight: 25,
    fontWeight: Platform.OS === 'android' ? '700' : '600',
  },
  flagRow: {
    flexDirection: 'row',
    gap: space.x3,
    paddingTop: space.x2,
    borderTopWidth: 1,
    borderTopColor: colors.rule,
  },
  flagNumber: {
    color: colors.hold,
    fontFamily: fonts.mono,
    fontSize: sizes.micro,
    lineHeight: 24,
  },
});
