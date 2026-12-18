import assert from 'node:assert/strict';
import test from 'node:test';

import {
  cleanSpeechParagraphs,
  createSpeechPlaybackController,
  voiceMissingTextMessage,
} from '../src/speechText.ts';

test('speech cleaning removes list and bold markers without changing medicine digits', () => {
  assert.deepEqual(cleanSpeechParagraphs('- **Metformin** 500 mg'), ['Metformin 500 mg']);
});

test('speech cleaning speaks non-empty paragraphs separately', () => {
  assert.deepEqual(
    cleanSpeechParagraphs('## Morning\n- Metformin 500 mg\n\n> Take with food.'),
    ['Morning Metformin 500 mg', 'Take with food.'],
  );
});

test('speech playback controller stops on switch/unmount and ignores stale callbacks', async () => {
  const spoken = [];
  let stopCalls = 0;
  let speakingState = false;
  const controller = createSpeechPlaybackController({
    speak: (text, callbacks) => spoken.push({ text, callbacks }),
    stop: async () => {
      stopCalls += 1;
    },
  });

  controller.start(['Paragraph 1', 'Paragraph 2'], 'en-US', (val) => {
    speakingState = val;
  });
  assert.equal(speakingState, true);
  assert.equal(spoken.length, 1);
  assert.equal(spoken[0].text, 'Paragraph 1');

  // Simulate account/language change or unmount stopping active playback before stale callbacks fire.
  await controller.stop((val) => {
    speakingState = val;
  });
  assert.equal(stopCalls, 1);
  assert.equal(speakingState, false);

  // Stale onDone from prior patient must not advance to Paragraph 2 or turn speaking back on.
  spoken[0].callbacks.onDone();
  assert.equal(spoken.length, 1);
  assert.equal(speakingState, false);

  // New run in Telugu after switching works normally while old error callbacks are ignored.
  controller.start(['తెలుగు పేరా'], 'te-IN', (val) => {
    speakingState = val;
  });
  assert.equal(speakingState, true);
  spoken[0].callbacks.onError();
  assert.equal(speakingState, true);
  spoken[1].callbacks.onDone();
  assert.equal(speakingState, false);
});

test('speech stop swallows driver rejections and missing-text message respects selected language', async () => {
  let speakingState = true;
  const controller = createSpeechPlaybackController({
    speak: () => {},
    stop: async () => {
      throw new Error('Native TTS stop error');
    },
  });

  await assert.doesNotReject(() =>
    controller.stop((val) => {
      speakingState = val;
    }),
  );
  assert.equal(speakingState, false);

  assert.match(voiceMissingTextMessage('en'), /English/);
  assert.match(voiceMissingTextMessage('te'), /తెలుగు/);
});
