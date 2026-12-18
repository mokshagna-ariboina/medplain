import AsyncStorage from '@react-native-async-storage/async-storage';
import { AppState } from 'react-native';
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type PropsWithChildren,
} from 'react';

import { refreshAccountsState, resolvePatientBundleForAccount } from '@/carePlanBundle';
import { resolvePatientBundle } from '@/data/plans';
import {
  BUNDLED_PATIENT_ACCOUNTS,
  mergePatientAccounts,
  syncPatientAccounts,
  type AccountSyncStatus,
  type DemoAccount,
  type PatientDataId,
  type PatientLanguage,
} from '@/demoAccounts';
import type { ReconcileOutcome } from '@/notificationPlanner';
import {
  cancelDeviceNotifications,
  syncPatientNotifications,
} from '@/notificationService';

const LANGUAGE_KEY_PREFIX = '@patient-app/language:';
const NOTIFICATION_OPT_IN_PREFIX = '@patient-app/notifications:opt-in:';

interface SessionValue {
  currentUser: DemoAccount | null;
  currentPatientId: PatientDataId | null;
  accounts: DemoAccount[];
  accountsLoading: boolean;
  accountsLoaded: boolean;
  accountsSyncStatus: AccountSyncStatus;
  serverCreatedCount: number;
  accountsError: string | null;
  refreshAccounts: () => Promise<void>;
  signIn: (user: DemoAccount) => void;
  signOut: () => void;
  patientLanguages: Partial<Record<PatientDataId, PatientLanguage>>;
  setPatientLanguage: (id: PatientDataId, language: PatientLanguage) => void;
  notificationOptIns: Partial<Record<PatientDataId, boolean>>;
  notificationOutcome: ReconcileOutcome | null;
  notificationBusy: boolean;
  notificationError: string | null;
  setPatientNotificationsEnabled: (id: PatientDataId, enabled: boolean) => Promise<void>;
  localDataLoaded: boolean;
  storageError: string | null;
}

const SessionContext = createContext<SessionValue | null>(null);

function isPatientDataId(value: string): value is PatientDataId {
  return (
    value === 'patient-a' ||
    value === 'patient-b' ||
    (value.startsWith('patient-created-') && value.length > 'patient-created-'.length)
  );
}

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : String(error);
}

function resolvePatientBundleAndLanguage(
  patientId: PatientDataId,
  accounts: readonly DemoAccount[],
  patientLanguages: Partial<Record<PatientDataId, PatientLanguage>>,
) {
  const bundle = resolvePatientBundleForAccount(
    patientId,
    accounts,
    resolvePatientBundle(patientId),
  );
  const language =
    patientLanguages[patientId] ??
    accounts.find((account) => account.dataId === patientId)?.language ??
    bundle?.language ??
    'en';
  return { bundle, language };
}

export function SessionProvider({ children }: PropsWithChildren) {
  const [currentUser, setCurrentUser] = useState<DemoAccount | null>(null);
  const [currentPatientId, setCurrentPatientId] = useState<PatientDataId | null>(null);
  const [accounts, setAccounts] = useState<DemoAccount[]>(() =>
    mergePatientAccounts(BUNDLED_PATIENT_ACCOUNTS),
  );
  const [accountsLoading, setAccountsLoading] = useState(false);
  const [accountsLoaded, setAccountsLoaded] = useState(false);
  const [accountsSyncStatus, setAccountsSyncStatus] = useState<AccountSyncStatus>('not_configured');
  const [serverCreatedCount, setServerCreatedCount] = useState(0);
  const [accountsError, setAccountsError] = useState<string | null>(null);
  const [patientLanguages, setPatientLanguages] = useState<
    Partial<Record<PatientDataId, PatientLanguage>>
  >({});
  const [notificationOptIns, setNotificationOptIns] = useState<
    Partial<Record<PatientDataId, boolean>>
  >({});
  const [notificationOutcome, setNotificationOutcome] = useState<ReconcileOutcome | null>(null);
  const [notificationBusy, setNotificationBusy] = useState(false);
  const [notificationError, setNotificationError] = useState<string | null>(null);
  const [localDataLoaded, setLocalDataLoaded] = useState(false);
  const [storageError, setStorageError] = useState<string | null>(null);
  const [foregroundTick, setForegroundTick] = useState(0);
  const accountRequest = useRef<Promise<void> | null>(null);
  const storageQueue = useRef<Promise<void>>(Promise.resolve());
  const accountsRef = useRef<DemoAccount[]>(accounts);
  const currentPatientIdRef = useRef<PatientDataId | null>(currentPatientId);

  useEffect(() => {
    accountsRef.current = accounts;
  }, [accounts]);

  useEffect(() => {
    currentPatientIdRef.current = currentPatientId;
  }, [currentPatientId]);

  useEffect(() => {
    let active = true;

    const loadLocalPreferences = async () => {
      try {
        const allKeys = await AsyncStorage.getAllKeys();
        const languageKeys = allKeys.filter((key) => key.startsWith(LANGUAGE_KEY_PREFIX));
        const notificationKeys = allKeys.filter((key) =>
          key.startsWith(NOTIFICATION_OPT_IN_PREFIX),
        );
        const targetKeys = [...languageKeys, ...notificationKeys];
        const savedEntries = targetKeys.length ? await AsyncStorage.multiGet(targetKeys) : [];
        const loadedLanguages: Partial<Record<PatientDataId, PatientLanguage>> = {};
        const loadedOptIns: Partial<Record<PatientDataId, boolean>> = {};
        const errors: string[] = [];

        for (const [key, value] of savedEntries) {
          if (value === null) continue;
          if (key.startsWith(LANGUAGE_KEY_PREFIX)) {
            const idText = key.slice(LANGUAGE_KEY_PREFIX.length);
            if (!isPatientDataId(idText)) {
              errors.push(`Unexpected language preference key: ${key}`);
            } else if (value !== 'en' && value !== 'te') {
              errors.push(`Invalid language preference for ${idText}.`);
            } else {
              loadedLanguages[idText] = value;
            }
          } else if (key.startsWith(NOTIFICATION_OPT_IN_PREFIX)) {
            const idText = key.slice(NOTIFICATION_OPT_IN_PREFIX.length);
            if (isPatientDataId(idText)) {
              loadedOptIns[idText] = value === 'true';
            }
          }
        }

        if (active) {
          setPatientLanguages(loadedLanguages);
          setNotificationOptIns(loadedOptIns);
          setStorageError(errors.length ? errors.join('; ') : null);
        }
      } catch (error) {
        if (active) {
          setStorageError(`Could not load saved language choices: ${errorMessage(error)}`);
        }
      } finally {
        if (active) setLocalDataLoaded(true);
      }
    };

    void loadLocalPreferences();
    return () => {
      active = false;
    };
  }, []);

  const refreshAccounts = useCallback(() => {
    if (accountRequest.current) return accountRequest.current;
    setAccountsLoading(true);
    setAccountsError(null);
    const request = refreshAccountsState(
      accountsRef.current,
      currentPatientIdRef.current,
      syncPatientAccounts,
      mergePatientAccounts,
    )
      .then((outcome) => {
        setAccounts(outcome.accounts);
        setAccountsSyncStatus(outcome.syncStatus);
        setServerCreatedCount(outcome.serverCreatedCount);
        if (outcome.error === null && currentPatientIdRef.current) {
          if (outcome.refreshedCurrentUser) {
            setCurrentUser(outcome.refreshedCurrentUser);
          } else if (outcome.refreshedCurrentUser === null) {
            setCurrentUser(null);
            setCurrentPatientId(null);
            setNotificationOutcome(null);
            setNotificationError(null);
            void cancelDeviceNotifications().catch(() => undefined);
            setAccountsError('This patient account is no longer available on the server.');
            setAccountsLoaded(true);
            return;
          }
        }
        setAccountsError(outcome.error);
        setAccountsLoaded(true);
      })
      .finally(() => {
        setAccountsLoading(false);
        accountRequest.current = null;
      });
    accountRequest.current = request;
    return request;
  }, []);

  const signIn = useCallback((user: DemoAccount) => {
    setCurrentUser(user);
    setCurrentPatientId(user.dataId);
  }, []);

  const signOut = useCallback(() => {
    setCurrentUser(null);
    setCurrentPatientId(null);
    setNotificationOutcome(null);
    setNotificationError(null);
    void cancelDeviceNotifications().catch(() => undefined);
  }, []);

  useEffect(() => {
    const subscription = AppState.addEventListener('change', (nextState) => {
      if (nextState === 'active') {
        setForegroundTick((tick) => tick + 1);
      }
    });
    return () => {
      subscription.remove();
    };
  }, []);

  useEffect(() => {
    if (!localDataLoaded) return;
    let active = true;

    if (!currentPatientId) {
      void cancelDeviceNotifications()
        .then(() => {
          if (active) {
            setNotificationOutcome(null);
            setNotificationError(null);
          }
        })
        .catch(() => undefined);
      return () => {
        active = false;
      };
    }

    const { bundle, language } = resolvePatientBundleAndLanguage(
      currentPatientId,
      accounts,
      patientLanguages,
    );
    const optedIn = Boolean(notificationOptIns[currentPatientId]);

    void syncPatientNotifications({
      bundle,
      language,
      optedIn,
      requestPermissionIfNeeded: false,
    })
      .then((outcome) => {
        if (active) {
          setNotificationOutcome(outcome);
          setNotificationError(null);
        }
      })
      .catch((error: unknown) => {
        if (active) {
          setNotificationError(errorMessage(error));
        }
      });

    return () => {
      active = false;
    };
  }, [accounts, currentPatientId, foregroundTick, localDataLoaded, notificationOptIns, patientLanguages]);

  const setPatientNotificationsEnabled = useCallback(
    async (id: PatientDataId, enabled: boolean) => {
      setNotificationBusy(true);
      setNotificationError(null);
      try {
        const { bundle, language } = resolvePatientBundleAndLanguage(
          id,
          accountsRef.current,
          patientLanguages,
        );

        const outcome = await syncPatientNotifications({
          bundle,
          language,
          optedIn: enabled,
          requestPermissionIfNeeded: enabled,
        });
        const persistedValue =
          enabled && outcome.status !== 'permission_denied';
        setNotificationOptIns((previous) => ({ ...previous, [id]: persistedValue }));
        setNotificationOutcome(outcome);
        await AsyncStorage.setItem(
          `${NOTIFICATION_OPT_IN_PREFIX}${id}`,
          persistedValue ? 'true' : 'false',
        );
      } catch (error) {
        setNotificationError(errorMessage(error));
      } finally {
        setNotificationBusy(false);
      }
    },
    [patientLanguages],
  );

  const setPatientLanguage = useCallback(
    (id: PatientDataId, language: PatientLanguage) => {
      setPatientLanguages((previous) => ({ ...previous, [id]: language }));
      storageQueue.current = storageQueue.current
        .catch(() => undefined)
        .then(() => AsyncStorage.setItem(`${LANGUAGE_KEY_PREFIX}${id}`, language))
        .then(() => setStorageError(null))
        .catch((error: unknown) => {
          setStorageError(`Could not save this language choice: ${errorMessage(error)}`);
        });
    },
    [],
  );

  const value = useMemo<SessionValue>(
    () => ({
      currentUser,
      currentPatientId,
      accounts,
      accountsLoading,
      accountsLoaded,
      accountsSyncStatus,
      serverCreatedCount,
      accountsError,
      refreshAccounts,
      signIn,
      signOut,
      patientLanguages,
      setPatientLanguage,
      notificationOptIns,
      notificationOutcome,
      notificationBusy,
      notificationError,
      setPatientNotificationsEnabled,
      localDataLoaded,
      storageError,
    }),
    [
      accounts,
      accountsError,
      accountsLoaded,
      accountsLoading,
      accountsSyncStatus,
      serverCreatedCount,
      currentPatientId,
      currentUser,
      localDataLoaded,
      notificationBusy,
      notificationError,
      notificationOptIns,
      notificationOutcome,
      patientLanguages,
      refreshAccounts,
      setPatientLanguage,
      setPatientNotificationsEnabled,
      signIn,
      signOut,
      storageError,
    ],
  );

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession() {
  const value = useContext(SessionContext);
  if (!value) {
    throw new Error('useSession must be used inside SessionProvider.');
  }
  return value;
}
