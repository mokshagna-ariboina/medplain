import { Platform, StyleSheet, Switch, Text, View } from 'react-native';

import { Card, PatientScreen, PlanHeld, colors, textStyles } from '@/components/PatientScreen';
import {
  useCurrentPatientBundle,
  useCurrentPatientLanguage,
} from '@/hooks/useCurrentPatientBundle';
import type { PatientLanguage } from '@/demoAccounts';
import { buildNotificationPlan } from '@/notificationPlanner';
import { useSession } from '@/state/SessionContext';
import {
  partitionTimetable,
  type ClassifiedTimetableEntry,
} from '@/timetableClassification';
import type { TimetableEntry } from '@/types/carePlan';
import { fonts, label, sizes, space } from '@/theme';

const COPY: Record<
  PatientLanguage,
  {
    noPlanTitle: string;
    noPlanBody: string;
    title: string;
    subtitle: string;
    emptySchedule: string;
    explicitHeading: string;
    clockTimesLabel: string;
    confirmedTimesLabel: string;
    dateWindowLabel: string;
    inferredHeading: string;
    asNeededHeading: string;
    unmappedHeading: string;
    slots: {
      morning: string;
      afternoon: string;
      night: string;
      asNeeded: string;
    };
    inferredHint: string;
    asNeededHint: string;
    unmappedHint: string;
    footnote: string;
    reminderHeading: string;
    reminderToggleLabel: string;
    reminderPrivacyNote: string;
    reminderOffStatus: string;
    reminderScheduledStatus: (count: number) => string;
    reminderNoExactTimesStatus: string;
    reminderPermissionDeniedStatus: string;
    reminderWebUnsupportedStatus: string;
    reminderExclusions: (asNeededCount: number, missingTimeCount: number, expiredCount: number) => string;
  }
> = {
  en: {
    noPlanTitle: 'Timetable',
    noPlanBody: 'No plan to display.',
    title: 'Medicine timetable',
    subtitle: 'Schedule overview from your care plan',
    emptySchedule: 'No medicine schedule is included in this plan.',
    explicitHeading: 'Confirmed schedule times',
    clockTimesLabel: 'Exact clock times',
    confirmedTimesLabel: 'Clinician-confirmed reminder times',
    dateWindowLabel: 'Schedule dates',
    inferredHeading: 'Daily frequency (time of day not specified)',
    asNeededHeading: 'As-needed medicines',
    unmappedHeading: 'Check prescription timing',
    slots: {
      morning: 'Morning',
      afternoon: 'Afternoon',
      night: 'Night',
      asNeeded: 'As needed',
    },
    inferredHint:
      'Time of day was not specified in your prescription. Follow your prescription wording or ask your doctor when to take each dose.',
    asNeededHint:
      'Take only when needed, not on a fixed daily schedule. Follow the wording in your plan.',
    unmappedHint:
      'Follow the prescription wording in your plan or ask your doctor when to take this medicine.',
    footnote: "Times are a display aid; the prescription's own wording is authoritative.",
    reminderHeading: 'Medication reminders (opt-in)',
    reminderToggleLabel: 'Notify me on this phone at exact prescribed times',
    reminderPrivacyNote:
      'Lock-screen notifications stay generic and hide medicine names and diagnoses.',
    reminderOffStatus: 'Reminders are turned off.',
    reminderScheduledStatus: (count) =>
      `${count} local reminder ${count === 1 ? 'trigger' : 'triggers'} scheduled on this device.`,
    reminderNoExactTimesStatus:
      'No reminders scheduled — this plan has no exact clock times (we never guess clock times from once/twice/three-times daily).',
    reminderPermissionDeniedStatus:
      'Notification permission was denied on this device. You can still view your full schedule here.',
    reminderWebUnsupportedStatus:
      'Local device notifications are available in the mobile app (not web browsers).',
    reminderExclusions: (asNeededCount, missingTimeCount, expiredCount) =>
      `Excluded from reminders — As-needed (SOS/PRN): ${asNeededCount} · Without exact clock time: ${missingTimeCount} · Completed/expired: ${expiredCount}`,
  },
  te: {
    noPlanTitle: 'మందుల సమయాలు',
    noPlanBody: 'చూపించడానికి ప్రణాళిక లేదు.',
    title: 'మందుల సమయాలు',
    subtitle: 'మీ ప్రణాళికలోని మందుల వివరాలు',
    emptySchedule: 'ఈ ప్రణాళికలో మందుల సమయాల పట్టిక లేదు.',
    explicitHeading: 'నిర్ధారించిన సమయాలు',
    clockTimesLabel: 'నిర్దిష్ట సమయాలు',
    confirmedTimesLabel: 'వైద్యులు నిర్ధారించిన రిమైండర్ సమయాలు',
    dateWindowLabel: 'మందు తేదీలు',
    inferredHeading: 'రోజువారీ మోతాదు (సమయం నిర్దిష్టంగా ఇవ్వలేదు)',
    asNeededHeading: 'అవసరమైనప్పుడు తీసుకునే మందులు',
    unmappedHeading: 'ప్రిస్క్రిప్షన్ సమయాన్ని చూడండి',
    slots: {
      morning: 'ఉదయం',
      afternoon: 'మధ్యాహ్నం',
      night: 'రాత్రి',
      asNeeded: 'అవసరమైనప్పుడు',
    },
    inferredHint:
      'మీ ప్రిస్క్రిప్షన్‌లో రోజులో ఏ సమయంలో వేసుకోవాలో నిర్దిష్టంగా ఇవ్వలేదు. ప్రిస్క్రిప్షన్‌లోని సూచనలను పాటించండి లేదా వైద్యుడిని అడగండి.',
    asNeededHint:
      'అవసరమైనప్పుడు మాత్రమే తీసుకోండి; రోజూ నిర్దిష్ట సమయాల్లో కాదు. మీ ప్రణాళికలోని సూచనలను పాటించండి.',
    unmappedHint:
      'మీ ప్రణాళికలోని ప్రిస్క్రిప్షన్ సూచనలను పాటించండి లేదా ఈ మందు ఎప్పుడు వేసుకోవాలో వైద్యుడిని అడగండి.',
    footnote: 'ఈ సమయాలు కేవలం సహాయం కోసం మాత్రమే; ప్రిస్క్రిప్షన్‌లోని సూచనలే ప్రామాణికం.',
    reminderHeading: 'మందుల రిమైండర్లు (మీ ఎంపికపై మాత్రమే)',
    reminderToggleLabel: 'నిర్దిష్ట సమయం ఉన్న మందులకు ఈ ఫోన్‌లో రిమైండర్ పంపండి',
    reminderPrivacyNote:
      'లాక్ స్క్రీన్ గోప్యత కోసం నోటిఫికేషన్‌లలో మందు పేర్లు మరియు వ్యాధి వివరాలు కనిపించవు.',
    reminderOffStatus: 'రిమైండర్లు ఆఫ్ చేయబడ్డాయి.',
    reminderScheduledStatus: (count) =>
      `ఈ ఫోన్‌లో ${count} లోకల్ రిమైండర్ ${count === 1 ? 'సమయం' : 'సమయాలు'} సెట్ చేయబడ్డాయి.`,
    reminderNoExactTimesStatus:
      'రిమైండర్లు సెట్ చేయబడలేదు — ఈ ప్రణాళికలో నిర్దిష్ట గడియార సమయాలు లేవు (రోజుకు ఒకటి/రెండు సార్లు నుండి సమయం ఊహించము).',
    reminderPermissionDeniedStatus:
      'ఈ ఫోన్‌లో నోటిఫికేషన్ అనుమతి నిరాకరించబడింది. మిగతా యాప్ యథావిధిగా పనిచేస్తుంది.',
    reminderWebUnsupportedStatus:
      'లోకల్ రిమైండర్లు మొబైల్ యాప్‌లో మాత్రమే పనిచేస్తాయి.',
    reminderExclusions: (asNeededCount, missingTimeCount, expiredCount) =>
      `రిమైండర్ల నుండి మినహాయింపులు — అవసరమైనప్పుడు (SOS/PRN): ${asNeededCount} · నిర్దిష్ట సమయం లేనివి: ${missingTimeCount} · పూర్తయినవి: ${expiredCount}`,
  },
};

export default function TimetableScreen() {
  const bundle = useCurrentPatientBundle();
  const language = useCurrentPatientLanguage();
  const {
    notificationOptIns,
    notificationOutcome,
    notificationBusy,
    notificationError,
    setPatientNotificationsEnabled,
  } = useSession();
  const copy = COPY[language];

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

  const { explicit, inferred, asNeeded, unmapped } = partitionTimetable(bundle.timetable);
  const optedIn = Boolean(notificationOptIns[bundle.id]);
  const reminderPlan = buildNotificationPlan(bundle, language, new Date(), optedIn);

  let reminderStatusText = copy.reminderOffStatus;
  if (notificationOutcome?.status === 'unsupported') {
    reminderStatusText = copy.reminderWebUnsupportedStatus;
  } else if (notificationOutcome?.status === 'permission_denied') {
    reminderStatusText = copy.reminderPermissionDeniedStatus;
  } else if (optedIn && notificationOutcome?.status === 'scheduled') {
    reminderStatusText = copy.reminderScheduledStatus(notificationOutcome.scheduledCount);
  } else if (optedIn && reminderPlan.status === 'no_eligible_times') {
    reminderStatusText = copy.reminderNoExactTimesStatus;
  }

  const renderHeader = (entry: TimetableEntry, index: number) => (
    <>
      <View style={styles.entryHead}>
        <Text style={styles.number}>{String(index + 1).padStart(2, '0')}</Text>
        <Text style={styles.medicine}>{entry.medicine}</Text>
      </View>
      <Text style={styles.dose}>
        {[entry.dose, entry.frequency, entry.duration].filter(Boolean).join(' · ')}
      </Text>
    </>
  );

  const renderSlotRows = (item: ClassifiedTimetableEntry) => {
    const startDate = item.entry.startDate;
    const endDate = item.entry.endDate;
    const dateRange =
      startDate && endDate
        ? `${startDate} – ${endDate}`
        : startDate
          ? `${startDate}+`
          : '';
    return (
      <View style={styles.slots}>
        {item.explicitTimes.length > 0 ? (
          <View style={styles.slotRow}>
            <Text style={styles.slotLabel}>{copy.clockTimesLabel}</Text>
            <Text style={styles.slotDose}>{item.explicitTimes.join(', ')}</Text>
          </View>
        ) : null}
        {item.confirmedTimes.length > 0 ? (
          <View style={styles.slotRow}>
            <Text style={styles.slotLabel}>{copy.confirmedTimesLabel}</Text>
            <Text style={styles.slotDose}>{item.confirmedTimes.join(', ')}</Text>
          </View>
        ) : null}
        {item.fixedSlotKeys.map((slotKey) => (
          <View key={slotKey} style={styles.slotRow}>
            <Text style={styles.slotLabel}>{copy.slots[slotKey]}</Text>
            <Text style={styles.slotDose}>{item.slots[slotKey]}</Text>
          </View>
        ))}
        {dateRange ? (
          <View style={styles.slotRow}>
            <Text style={styles.slotLabel}>{copy.dateWindowLabel}</Text>
            <Text style={styles.dose}>{dateRange}</Text>
          </View>
        ) : null}
      </View>
    );
  };

  return (
    <PatientScreen title={copy.title} subtitle={copy.subtitle}>
      {bundle.timetable.length === 0 ? (
        <Card>
          <Text style={textStyles.body}>{copy.emptySchedule}</Text>
        </Card>
      ) : (
        <>
          {explicit.length > 0 ? (
            <View style={styles.group}>
              <Text style={styles.groupHeading}>{copy.explicitHeading}</Text>
              {explicit.map((item) => (
                <View key={item.key} style={styles.entry}>
                  {renderHeader(item.entry, item.index)}
                  {renderSlotRows(item)}
                </View>
              ))}
            </View>
          ) : null}

          {inferred.length > 0 ? (
            <View style={styles.group}>
              <Text style={styles.groupHeading}>{copy.inferredHeading}</Text>
              {inferred.map((item) => (
                <View key={item.key} style={[styles.entry, styles.inferredEntry]}>
                  {renderHeader(item.entry, item.index)}
                  <Text style={textStyles.muted}>{copy.inferredHint}</Text>
                </View>
              ))}
            </View>
          ) : null}

          {asNeeded.length > 0 ? (
            <View style={styles.group}>
              <Text style={styles.asNeededHeading}>{copy.asNeededHeading}</Text>
              {asNeeded.map((item) => (
                <View key={item.key} style={[styles.entry, styles.asNeededEntry]}>
                  {renderHeader(item.entry, item.index)}
                  {item.slots.asNeeded ? (
                    <View style={styles.slots}>
                      <View style={styles.slotRow}>
                        <Text style={styles.asNeededLabel}>{copy.slots.asNeeded}</Text>
                        <Text style={styles.slotDose}>{item.slots.asNeeded}</Text>
                      </View>
                    </View>
                  ) : null}
                  <Text style={textStyles.muted}>{copy.asNeededHint}</Text>
                </View>
              ))}
            </View>
          ) : null}

          {unmapped.length > 0 ? (
            <View style={styles.group}>
              <Text style={styles.groupHeading}>{copy.unmappedHeading}</Text>
              {unmapped.map((item) => (
                <View key={item.key} style={[styles.entry, styles.unmappedEntry]}>
                  {renderHeader(item.entry, item.index)}
                  <Text style={textStyles.muted}>{copy.unmappedHint}</Text>
                </View>
              ))}
            </View>
          ) : null}
        </>
      )}
      <Card>
        <Text style={styles.groupHeading}>{copy.reminderHeading}</Text>
        <View style={styles.reminderToggleRow}>
          <Text style={[textStyles.body, { flex: 1, fontSize: sizes.body }]}>
            {copy.reminderToggleLabel}
          </Text>
          <Switch
            accessibilityLabel={copy.reminderToggleLabel}
            disabled={notificationBusy}
            value={optedIn}
            onValueChange={(nextValue) => {
              void setPatientNotificationsEnabled(bundle.id, nextValue);
            }}
            trackColor={{ false: colors.ruleStrong, true: colors.accent }}
          />
        </View>
        <Text style={textStyles.muted}>{reminderStatusText}</Text>
        <Text style={textStyles.muted}>
          {copy.reminderExclusions(
            reminderPlan.excludedAsNeededCount,
            reminderPlan.missingExplicitTimeCount,
            reminderPlan.expiredCount,
          )}
        </Text>
        <Text style={textStyles.muted}>{copy.reminderPrivacyNote}</Text>
        {notificationError ? (
          <Text style={styles.reminderError}>{notificationError}</Text>
        ) : null}
      </Card>
      <Text style={styles.footnote}>{copy.footnote}</Text>
    </PatientScreen>
  );
}

const styles = StyleSheet.create({
  group: {
    gap: space.x3,
  },
  groupHeading: {
    ...label,
    color: colors.inkSoft,
  },
  asNeededHeading: {
    ...label,
    color: colors.pending,
  },
  entry: {
    gap: space.x2,
    padding: space.x4,
    borderWidth: 1,
    borderColor: colors.rule,
    borderRadius: 6,
    backgroundColor: colors.surface,
  },
  inferredEntry: {
    borderLeftWidth: 4,
    borderLeftColor: colors.ruleStrong,
  },
  asNeededEntry: {
    borderColor: colors.pendingLine,
    borderLeftWidth: 4,
    borderLeftColor: colors.pending,
    backgroundColor: colors.pendingSoft,
  },
  unmappedEntry: {
    borderLeftWidth: 4,
    borderLeftColor: colors.muted,
  },
  entryHead: {
    flexDirection: 'row',
    alignItems: 'baseline',
    gap: space.x2,
  },
  number: {
    color: colors.muted,
    fontFamily: fonts.mono,
    fontSize: sizes.micro,
  },
  medicine: {
    color: colors.ink,
    fontFamily: fonts.serif,
    fontSize: 20,
    lineHeight: 25,
    fontWeight: Platform.OS === 'android' ? '700' : '600',
    flexShrink: 1,
  },
  dose: {
    color: colors.muted,
    fontFamily: fonts.sans,
    fontSize: sizes.small,
    lineHeight: 20,
    paddingBottom: space.x1,
  },
  slots: {
    borderTopWidth: 1,
    borderTopColor: colors.rule,
  },
  slotRow: {
    flexDirection: 'row',
    alignItems: 'baseline',
    justifyContent: 'space-between',
    paddingVertical: space.x2,
    borderBottomWidth: 1,
    borderBottomColor: colors.rule,
  },
  slotLabel: {
    ...label,
    color: colors.inkSoft,
  },
  asNeededLabel: {
    ...label,
    color: colors.pending,
  },
  slotDose: {
    color: colors.ink,
    fontFamily: fonts.serif,
    fontSize: sizes.reading + 1,
    fontWeight: Platform.OS === 'android' ? '700' : '600',
    fontVariant: ['tabular-nums'],
  },
  footnote: {
    color: colors.muted,
    fontFamily: fonts.sans,
    fontSize: 12,
    lineHeight: 18,
  },
  reminderToggleRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: space.x3,
  },
  reminderError: {
    color: colors.hold,
    fontFamily: fonts.sans,
    fontSize: sizes.small,
    lineHeight: 19,
  },
});
