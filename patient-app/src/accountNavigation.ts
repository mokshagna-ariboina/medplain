import type { PatientLanguage } from './demoAccounts';

export const DEMO_SELECTOR_COPY = {
  banner: 'Demo Mode — Select a Synthetic Patient',
  wordmark: 'MedPlan',
  mastheadTag: 'Synthetic demo',
  title: 'Select a patient demo plan',
  subtitle:
    'Selecting an account opens only that patient’s discharged care plan, medicine schedule, and fridge sheet.',
  accountSectionLabel: 'Available demo accounts',
} as const;

export const TAB_HEADER_COPY: Record<
  PatientLanguage,
  { logoutLabel: string; logoutAccessibilityLabel: string }
> = {
  en: {
    logoutLabel: 'Log out',
    logoutAccessibilityLabel: 'Log out and return to demo patient selection',
  },
  te: {
    logoutLabel: 'లాగ్ అవుట్',
    logoutAccessibilityLabel: 'లాగ్ అవుట్ చేసి డెమో రోగి ఎంపికకు వెళ్లండి',
  },
};

export async function performPatientLogout(
  signOut: () => void,
  replaceRoute: (href: '/login') => void,
  cancelNotifications?: () => Promise<void>,
): Promise<void> {
  if (cancelNotifications) {
    await cancelNotifications().catch(() => undefined);
  }
  signOut();
  replaceRoute('/login');
}
