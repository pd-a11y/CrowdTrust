import { bandLine, barWidth, calibrationNote, day, leaning, signed, votersSentence } from './format';

test('dates read like the screens, with "Sep"', () => {
  expect(day('2026-09-28')).toEqual({ iso: '2026-09-28', text: '28 Sep 2026' });
  expect(day('2026-10-12T12:00:00Z').text).toBe('12 Oct 2026');
});

test('signed values use the minus sign', () => {
  expect([signed(-6), signed(4), signed(0)]).toEqual(['−6', '+4', '0']);
});

test.each([
  [14, 'Very likely false'], [15, 'Likely false'], [29, 'Likely false'], [30, 'Leans false'], [44, 'Leans false'],
  [45, 'Evenly balanced'], [55, 'Evenly balanced'], [56, 'Leans true'], [69, 'Leans true'], [70, 'Likely true'],
  [84, 'Likely true'], [85, 'Very likely true'],
])('score %i leans %s', (score, word) => expect(leaning(score)).toBe(word));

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
