import { useEffect, useRef, useState } from 'react';
import { Pressable, StyleSheet, Text } from 'react-native';
import * as Speech from 'expo-speech';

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
import {
  cleanSpeechParagraphs,
  createSpeechPlaybackController,
  voiceMissingTextMessage,
} from '@/speechText';
import { fonts } from '@/theme';

export default function VoiceScreen() {
  const bundle = useCurrentPatientBundle();
  const selectedLanguage = useCurrentPatientLanguage();
  const [speaking, setSpeaking] = useState(false);
  const controllerRef = useRef(
    createSpeechPlaybackController({
      speak: (text, callbacks) => Speech.speak(text, callbacks),
      stop: () => Speech.stop(),
    }),
  );

  useEffect(() => {
    const controller = controllerRef.current;
    return () => {
      void controller.stop(() => {}).catch(() => undefined);
      setSpeaking(false);
    };
  }, [bundle?.id, selectedLanguage]);

  if (!bundle) {
    return (
      <PatientScreen title={selectedLanguage === 'te' ? 'వాయిస్' : 'Voice'}>
        <Card>
          <Text style={textStyles.body}>
            {selectedLanguage === 'te' ? 'చూపించడానికి ప్రణాళిక లేదు.' : 'No plan to display.'}
          </Text>
        </Card>
      </PatientScreen>
    );
  }
  const localizedPlan = planTextInLanguage(bundle, selectedLanguage);
  const paragraphs = cleanSpeechParagraphs(localizedPlan ?? '');

  const speak = () => {
    controllerRef.current.start(
      paragraphs,
      selectedLanguage === 'te' ? 'te-IN' : 'en-US',
      setSpeaking,
    );
  };

  const stop = () => {
    void controllerRef.current.stop(setSpeaking).catch(() => setSpeaking(false));
  };

  if (!bundle.review.verified) {
    return <PlanHeld bundle={bundle} />;
  }

  return (
    <PatientScreen
      title={selectedLanguage === 'te' ? 'వినండి' : 'Listen'}
      subtitle={
        selectedLanguage === 'te'
          ? 'మీ ప్రణాళికను శబ్దంగా వినండి'
          : 'Listen to your care plan'
      }
    >
      <Card>
        <SectionTitle>{selectedLanguage === 'te' ? 'మీ ప్రణాళిక' : 'Your plan'}</SectionTitle>
        {paragraphs.length ? (
          <Text style={selectedLanguage === 'te' ? [textStyles.body, styles.bodyTe] : textStyles.body}>
            {localizedPlan}
          </Text>
        ) : (
          <Text style={selectedLanguage === 'te' ? [textStyles.body, styles.bodyTe] : textStyles.body}>
            {voiceMissingTextMessage(selectedLanguage)}
          </Text>
        )}
      </Card>
      {paragraphs.length ? (
        <Pressable
          accessibilityRole="button"
          onPress={speaking ? stop : speak}
          style={({ pressed }) => [styles.button, pressed && styles.buttonPressed]}
        >
          <Text style={styles.buttonText}>
            {speaking
              ? selectedLanguage === 'te' ? 'ఆపండి' : 'Stop'
              : selectedLanguage === 'te' ? 'చదివి వినిపించండి' : 'Read aloud'}
          </Text>
        </Pressable>
      ) : null}
      <Text style={textStyles.muted}>
        {selectedLanguage === 'te'
          ? 'మీ పరికరంలోని స్వర సదుపాయం ఉపయోగించబడుతుంది.'
          : 'Uses the voice available on your device.'}
      </Text>
    </PatientScreen>
  );
}

const styles = StyleSheet.create({
  bodyTe: {
    lineHeight: 28,
  },
  button: {
    minHeight: 48,
    alignItems: 'center',
    justifyContent: 'center',
    paddingVertical: 14,
    paddingHorizontal: 16,
    borderRadius: 6,
    backgroundColor: colors.accent,
  },
  buttonPressed: {
    opacity: 0.85,
  },
  buttonText: {
    color: colors.onAccent,
    fontFamily: fonts.sans,
    fontSize: 16,
    fontWeight: '600',
  },
});
