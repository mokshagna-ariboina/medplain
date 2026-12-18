import type { PatientLanguage } from './demoAccounts';

export function voiceMissingTextMessage(language: PatientLanguage): string {
  return language === 'te'
    ? 'ఈ బండిల్‌లో తెలుగు ప్రణాళిక లేదు. Englishలో చూపించడానికి English ఎంచుకోండి.'
    : 'No readable care plan text is available in English.';
}

export function cleanSpeechParagraphs(text: string): string[] {
  return text
    .split(/\n{2,}/)
    .map((paragraph) =>
      paragraph
        .split('\n')
        .map((line) => line.trim().replace(/^#{1,6}\s+|^>\s*|^\s*[-*•]\s+|\*\*/g, '').trim())
        .filter(Boolean)
        .join(' '),
    )
    .filter(Boolean);
}

export interface SpeechCallbacks {
  language: string;
  onDone: () => void;
  onStopped: () => void;
  onError: () => void;
}

export interface SpeechDriver {
  speak: (text: string, callbacks: SpeechCallbacks) => void;
  stop: () => Promise<void> | void;
}

export interface SpeechPlaybackController {
  start: (
    paragraphs: readonly string[],
    languageCode: string,
    onSpeakingChange: (speaking: boolean) => void,
  ) => void;
  stop: (onSpeakingChange: (speaking: boolean) => void) => Promise<void>;
  invalidate: () => void;
}

/**
 * Create a token-guarded sequential paragraph player so patient switches, language toggles,
 * and component unmounts cancel active speech and ignore stale callbacks from prior runs.
 */
export function createSpeechPlaybackController(driver: SpeechDriver): SpeechPlaybackController {
  let runToken = 0;

  return {
    start(paragraphs, languageCode, onSpeakingChange) {
      runToken += 1;
      const myToken = runToken;
      if (!paragraphs.length) {
        onSpeakingChange(false);
        return;
      }

      onSpeakingChange(true);
      const speakAt = (index: number) => {
        if (runToken !== myToken) {
          return;
        }
        if (index >= paragraphs.length) {
          onSpeakingChange(false);
          return;
        }
        driver.speak(paragraphs[index], {
          language: languageCode,
          onDone: () => {
            if (runToken !== myToken) return;
            speakAt(index + 1);
          },
          onStopped: () => {
            if (runToken !== myToken) return;
            onSpeakingChange(false);
          },
          onError: () => {
            if (runToken !== myToken) return;
            onSpeakingChange(false);
          },
        });
      };

      speakAt(0);
    },
    async stop(onSpeakingChange) {
      runToken += 1;
      onSpeakingChange(false);
      try {
        await driver.stop();
      } catch {
        // Native TTS stop failures must not trigger unhandled promise rejections.
      }
    },
    invalidate() {
      runToken += 1;
    },
  };
}
