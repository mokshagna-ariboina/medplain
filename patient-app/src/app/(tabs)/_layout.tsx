import { Redirect, Tabs, router } from 'expo-router';
import { Platform, Pressable, StyleSheet, Text } from 'react-native';

import { TAB_HEADER_COPY, performPatientLogout } from '@/accountNavigation';
import { colors } from '@/components/PatientScreen';
import { useCurrentPatientLanguage } from '@/hooks/useCurrentPatientBundle';
import { useSession } from '@/state/SessionContext';
import { fonts, label } from '@/theme';

export default function TabLayout() {
  const { currentUser, signOut } = useSession();
  const language = useCurrentPatientLanguage();
  if (!currentUser) {
    return <Redirect href="/login" />;
  }

  const headerCopy = TAB_HEADER_COPY[language];
  const logOut = () => {
    void performPatientLogout(signOut, (href) => router.replace(href));
  };

  return (
    <Tabs
      screenOptions={{
        headerStyle: {
          backgroundColor: colors.paper,
          borderBottomColor: colors.rule,
          borderBottomWidth: 1,
        },
        headerTitleStyle: {
          color: colors.ink,
          fontFamily: fonts.serif,
          fontSize: 17,
          fontWeight: Platform.OS === 'android' ? '700' : '600',
        },
        headerShadowVisible: false,
        tabBarActiveTintColor: colors.accent,
        tabBarInactiveTintColor: colors.muted,
        tabBarStyle: {
          backgroundColor: colors.surface,
          borderTopColor: colors.rule,
          borderTopWidth: 1,
          height: 56,
          paddingTop: 6,
          paddingBottom: 8,
        },
        tabBarIconStyle: { display: 'none' },
        tabBarLabelPosition: 'beside-icon',
        tabBarLabelStyle: {
          fontFamily: fonts.sans,
          fontSize: 12,
          fontWeight: '600',
          letterSpacing: 0.2,
        },
        headerRight: () => (
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={headerCopy.logoutAccessibilityLabel}
            hitSlop={6}
            onPress={logOut}
            style={({ pressed }) => [styles.accountButton, pressed && styles.accountButtonPressed]}
          >
            <Text style={styles.accountText}>{headerCopy.logoutLabel}</Text>
          </Pressable>
        ),
      }}
    >
      <Tabs.Screen
        name="plan"
        options={{
          title: language === 'te' ? 'ప్రణాళిక' : 'Plan',
          tabBarLabel: language === 'te' ? 'ప్రణాళిక' : 'Plan',
        }}
      />
      <Tabs.Screen
        name="timetable"
        options={{
          title: language === 'te' ? 'మందుల సమయాలు' : 'Timetable',
          tabBarLabel: language === 'te' ? 'సమయాలు' : 'Timetable',
        }}
      />
      <Tabs.Screen
        name="fridge-sheet"
        options={{
          title: language === 'te' ? 'ఫ్రిజ్ షీట్' : 'Fridge sheet',
          tabBarLabel: language === 'te' ? 'ఫ్రిజ్' : 'Fridge',
        }}
      />
      <Tabs.Screen
        name="voice"
        options={{
          title: language === 'te' ? 'వాయిస్' : 'Voice',
          tabBarLabel: language === 'te' ? 'వాయిస్' : 'Voice',
        }}
      />
    </Tabs>
  );
}

const styles = StyleSheet.create({
  accountButton: {
    minHeight: 44,
    minWidth: 44,
    justifyContent: 'center',
    paddingHorizontal: 14,
    paddingVertical: 8,
    marginRight: 4,
    borderRadius: 6,
  },
  accountButtonPressed: {
    backgroundColor: colors.accentSoft,
  },
  accountText: {
    ...label,
    color: colors.accent,
  },
});
