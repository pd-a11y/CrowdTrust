import { bandLine, barWidth, calibrationNote, causeLabel, changeCause, day, signed, votersSentence, weightLevel, withoutFactCheck } from './format';

test('dates read like the screens, with "Sep"', () => {
  expect(day('2026-09-28')).toEqual({ iso: '2026-09-28', text: '28 Sep 2026' });
  expect(day('2026-10-12T12:00:00Z').text).toBe('12 Oct 2026');
});

test('signed values use the minus sign', () => {
  expect([signed(-6), signed(4), signed(0)]).toEqual(['−6', '+4', '0']);
});

test('the score without its fact-check takes its band word (07, 13), and reads without one it doesn’t know', () => {
  expect(withoutFactCheck({ blended_index: 21, blended_band: 'fake' })).toBe('21 (Fake).');
  expect(withoutFactCheck({ blended_index: 51, blended_band: 'uncertain' })).toBe('51 (Uncertain).');
  expect(withoutFactCheck({ blended_index: 72, blended_band: 'real' })).toBe('72 (Real).');
  expect(withoutFactCheck({ blended_index: 21 })).toBe('21.');
  expect(withoutFactCheck({ blended_index: 21, blended_band: 'mostly_fake' as never })).toBe('21.');
});

test('the line under the number is the band’s definition', () => {
  expect(bandLine.fake).toBe('The evidence points to the claim being false.');
  expect(bandLine.uncertain).toBe('The evidence doesn’t point clearly either way yet.');
  expect(bandLine.real).toBe('The evidence points to the claim being true.');
});

test('the calibration note matches the handover copy', () => {
  expect(calibrationNote(51)).toBe('About half of posts scored near 50 turned out true.');
  expect(calibrationNote(57)).toBe('About 6 in 10 posts scored near 60 turned out true.');
  expect(calibrationNote(82)).toBe('About 8 in 10 posts scored near 80 turned out true.');
  expect(calibrationNote(3)).toBe('Fewer than 1 in 10 posts scored under 5 turned out true.');
  expect(calibrationNote(97)).toBe('More than 9 in 10 posts scored over 95 turned out true.');
});

test('bars are 4 px a point, at most 40 px', () => {
  expect([barWidth(-6, 6), barWidth(4, 6), barWidth(3, 6)]).toEqual([24, 16, 12]);
  expect([barWidth(-14, 14), barWidth(-12, 14)]).toEqual([40, 34]);
});

test('voters sentence', () => {
  const crowd = { weight: 0.07, real_share: 90, n_eff: 3.2 } as Parameters<typeof votersSentence>[0];
  expect(votersSentence(crowd)).toBe('7% weight: 90% Real from about 3 weighted votes.');
  expect(votersSentence({ ...crowd, weight: 0.2, real_share: 10, n_eff: 10.2 })).toBe('20% weight: 90% Fake from about 10 weighted votes.');
});

test('before you vote, Voters gives its level, and leaves out one it doesn’t know', () => {
  const crowd = (level: string) => ({ weight_level: level }) as Parameters<typeof weightLevel>[0];
  expect(['low', 'medium', 'high'].map((l) => weightLevel(crowd(l)))).toEqual(['low weight', 'medium weight', 'high weight']);
  expect(weightLevel(crowd('very_high'))).toBeNull();
  expect(weightLevel(crowd('constructor'))).toBeNull();
});

test('causes in the history and the change line; a cause without words is left out', () => {
  expect(['first_check', 'votes', 'fact_check', 'correction'].map(causeLabel)).toEqual(['First checked', 'Voters', 'Fact-check published', 'Fact-check removed']);
  expect(['first_check', 'votes', 'fact_check', 'correction'].map(changeCause)).toEqual(['first checked', 'voters', 'fact-check published', 'fact-check removed']);
  expect(causeLabel('reviewed')).toBeNull();
  expect(changeCause('reviewed')).toBeNull();
  expect(changeCause('toString')).toBeNull();
});
