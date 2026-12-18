import { Redirect, router } from 'expo-router';
import { useEffect } from 'react';
import {
  Platform,
  Pressable,
  RefreshControl,
  SafeAreaView,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';

import { DEMO_SELECTOR_COPY } from '@/accountNavigation';
import { colors } from '@/components/PatientScreen';
import { fonts, label, sizes, space } from '@/theme';
import { useSession } from '@/state/SessionContext';

export default function LoginScreen() {
  const {
    currentUser,
    accounts,
    accountsLoading,
    accountsLoaded,
    accountsSyncStatus,
    serverCreatedCount,
    accountsError,
    refreshAccounts,
    signIn,
    patientLanguages,
    localDataLoaded,
    storageError,
  } = useSession();
  useEffect(() => {
    void refreshAccounts();
  }, [refreshAccounts]);
  if (currentUser) {
    return <Redirect href="/(tabs)/plan" />;
  }

  return (
    <SafeAreaView style={styles.safeArea}>
      <ScrollView
        contentContainerStyle={styles.content}
        refreshControl={
          <RefreshControl refreshing={accountsLoading} onRefresh={() => void refreshAccounts()} />
        }
      >
        <View style={styles.container}>
          <View style={styles.masthead}>
            <View style={styles.mark} />
            <Text style={styles.wordmark}>{DEMO_SELECTOR_COPY.wordmark}</Text>
            <Text style={styles.mastheadTag}>{DEMO_SELECTOR_COPY.mastheadTag}</Text>
          </View>

          <View style={styles.demoBanner}>
            <Text style={styles.demoBannerText}>{DEMO_SELECTOR_COPY.banner}</Text>
          </View>

          <View style={styles.intro}>
            <Text style={styles.title}>{DEMO_SELECTOR_COPY.title}</Text>
            <Text style={styles.subtitle}>{DEMO_SELECTOR_COPY.subtitle}</Text>
          </View>

          <View style={styles.registerSection}>
            <Text style={styles.sectionLabel}>{DEMO_SELECTOR_COPY.accountSectionLabel}</Text>
            <View style={styles.register}>
              {accounts.map((account, index) => (
                <Pressable
                  key={account.id}
                  accessibilityRole="button"
                  disabled={!localDataLoaded || !accountsLoaded || accountsLoading}
                  onPress={() => {
                    signIn(account);
                    router.replace('/(tabs)/plan');
                  }}
                  style={({ pressed }) => [
                    styles.account,
                    index > 0 && styles.accountDivided,
                    (!localDataLoaded || !accountsLoaded || accountsLoading) && styles.disabled,
                    pressed && styles.pressed,
                  ]}
                >
                  <View style={styles.accountCopy}>
                    <Text style={styles.accountName}>{account.name}</Text>
                    <Text style={styles.accountRole}>
                      {(patientLanguages[account.dataId] ?? account.language) === 'te'
                        ? 'తెలుగు'
                        : 'English'}
                      {account.age ? ` · age ${account.age}` : ''}
                    </Text>
                  </View>
                  <Text style={styles.role}>PATIENT</Text>
                </Pressable>
              ))}
              {accountsLoaded && accounts.length === 0 ? (
                <Text style={styles.emptyAccounts}>
                  No patient accounts yet. Assign a generated plan from the web dashboard.
                </Text>
              ) : null}
            </View>
          </View>

          <Text style={styles.note}>
            {!accountsLoaded || accountsLoading
              ? 'Loading patient accounts from the MedPlan server…'
              : accountsSyncStatus === 'error'
                ? 'Server sync failed. Showing available local demo accounts; pull or press Retry to sync.'
                : accountsSyncStatus === 'not_configured'
                  ? 'Bundled offline demo mode (EXPO_PUBLIC_MEDPLAIN_API_URL is not set). Showing bundled Patient A and Patient B.'
                  : accountsSyncStatus === 'empty'
                    ? 'Connected to the MedPlan server — no assigned server accounts yet. Showing bundled Patient A and Patient B.'
                    : `Synced with the MedPlan server (${serverCreatedCount} assigned ${serverCreatedCount === 1 ? 'account' : 'accounts'} plus bundled demo plans).`}
          </Text>
          <Pressable
            accessibilityRole="button"
            disabled={accountsLoading}
            onPress={() => void refreshAccounts()}
            style={({ pressed }) => [
              styles.retryButton,
              accountsLoading && styles.disabled,
              pressed && !accountsLoading && styles.pressed,
            ]}
          >
            <Text style={styles.retryText}>
              {accountsLoading ? 'Checking server…' : 'Refresh accounts'}
            </Text>
          </Pressable>
          {accountsError ? <Text style={styles.error}>{accountsError}</Text> : null}
          {storageError ? <Text style={styles.error}>{storageError}</Text> : null}
        </View>
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safeArea: {
    flex: 1,
    backgroundColor: colors.paper,
  },
  content: {
    flexGrow: 1,
    justifyContent: 'center',
    paddingHorizontal: space.x5,
    paddingVertical: space.x6,
  },
  container: {
    width: '100%',
    maxWidth: 680,
    alignSelf: 'center',
    gap: space.x5,
  },
  masthead: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.x2,
    paddingBottom: space.x3,
    borderBottomWidth: 1,
    borderBottomColor: colors.rule,
  },
  mark: {
    width: 9,
    height: 9,
    borderRadius: 2,
    backgroundColor: colors.accent,
  },
  wordmark: {
    color: colors.ink,
    fontFamily: fonts.serif,
    fontSize: 20,
    fontWeight: Platform.OS === 'android' ? '700' : '600',
    letterSpacing: -0.2,
  },
  mastheadTag: {
    ...label,
    marginLeft: 'auto',
  },
  demoBanner: {
    alignSelf: 'flex-start',
    paddingHorizontal: space.x3,
    paddingVertical: 6,
    borderRadius: 6,
    borderWidth: 1,
    borderColor: colors.rule,
    backgroundColor: colors.accentSoft,
  },
  demoBannerText: {
    ...label,
    color: colors.accent,
  },
  intro: {
    gap: space.x2,
  },
  registerSection: {
    gap: space.x2,
  },
  sectionLabel: {
    ...label,
  },
  title: {
    color: colors.ink,
    fontFamily: fonts.serif,
    fontSize: sizes.display,
    lineHeight: 36,
    fontWeight: Platform.OS === 'android' ? '700' : '600',
    letterSpacing: -0.5,
  },
  subtitle: {
    color: colors.muted,
    fontFamily: fonts.sans,
    fontSize: sizes.body,
    lineHeight: 23,
  },
  register: {
    borderWidth: 1,
    borderColor: colors.rule,
    borderRadius: 6,
    backgroundColor: colors.surface,
    overflow: 'hidden',
  },
  emptyAccounts: {
    padding: space.x4,
    color: colors.muted,
    fontFamily: fonts.sans,
    fontSize: sizes.small,
    lineHeight: 20,
  },
  account: {
    minHeight: 68,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: space.x4,
    paddingVertical: space.x3,
  },
  accountDivided: {
    borderTopWidth: 1,
    borderTopColor: colors.rule,
  },
  pressed: {
    backgroundColor: colors.accentSoft,
  },
  disabled: {
    opacity: 0.55,
  },
  accountCopy: {
    gap: 3,
    flexShrink: 1,
  },
  accountName: {
    color: colors.ink,
    fontFamily: fonts.serif,
    fontSize: 17,
    lineHeight: 22,
    fontWeight: Platform.OS === 'android' ? '700' : '600',
  },
  accountRole: {
    color: colors.muted,
    fontFamily: fonts.sans,
    fontSize: sizes.small,
  },
  role: {
    ...label,
    color: colors.accent,
  },
  note: {
    color: colors.muted,
    fontFamily: fonts.sans,
    fontSize: 12,
    lineHeight: 18,
    textAlign: 'center',
  },
  error: {
    color: colors.hold,
    fontFamily: fonts.sans,
    fontSize: 12,
    lineHeight: 18,
    textAlign: 'center',
  },
  retryButton: {
    alignSelf: 'center',
    minHeight: 44,
    justifyContent: 'center',
    borderWidth: 1,
    borderColor: colors.rule,
    borderRadius: 6,
    backgroundColor: colors.surface,
    paddingHorizontal: space.x4,
    paddingVertical: space.x2,
  },
  retryText: {
    color: colors.accent,
    fontFamily: fonts.sans,
    fontSize: sizes.small,
    fontWeight: '600',
  },
});
