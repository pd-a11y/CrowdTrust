import * as f from '../../mock/fixtures.ts';
import { barPercent, group, knownWord, readyWords } from './words';

const ready = (words: unknown) => ({ status: 'ready', words, model_version: '4i4o-2026-10', text_sha256: 'a'.repeat(64) });

test('each group is its direction’s words, largest first (16f)', () => {
  expect(group(f.words.b, 'real').map((w) => w.word)).toEqual(['council', 'confirmed', 'today']);
  expect(group(f.words.b, 'fake').map((w) => w.word)).toEqual(['all', 'free']);
});

test('a group holds at most five words, whatever the answer’s order', () => {
  const many = [0.1, 0.9, 0.3, 1, 0.5, 0.7, 0.2].map((weight, i) => ({ word: `w${i}`, direction: 'real' as const, weight }));
  expect(group(many, 'real').map((w) => w.weight)).toEqual([1, 0.9, 0.7, 0.5, 0.3]);
  expect(group(many, 'fake')).toEqual([]);
});

test('a bar is its weight as a share of 120 px, never more than all of it (README: 0.76 is 91 px)', () => {
  expect(f.words.b.map((w) => barPercent(w.weight))).toEqual([100, 76, 60, 44, 32]);
  expect((barPercent(0.76) / 100) * 120).toBeCloseTo(91.2);
  expect([barPercent(-0.2), barPercent(1.4), barPercent(0.004)]).toEqual([0, 100, 0]);
});

test('a word this version can’t show is left out: no text, a direction it doesn’t know, a weight that isn’t a number', () => {
  expect(knownWord({ word: 'council', direction: 'real', weight: 1 })).toBe(true);
  for (const w of [null, 'council', { word: ' ', direction: 'real', weight: 1 }, { word: 'all', direction: 'neutral', weight: 1 }, { word: 'all', direction: 'fake', weight: '1' }, { word: 'all', direction: 'fake', weight: Number.NaN }]) {
    expect(knownWord(w)).toBe(false);
  }
  expect(readyWords(ready([{ word: 'all', direction: 'neutral', weight: 1 }, f.words.b[0]]))).toEqual([f.words.b[0]]);
});

test.each([
  ['unavailable', { ...ready(f.words.b), status: 'unavailable' }],
  ['a status this version doesn’t know', { ...ready(f.words.b), status: 'partial' }],
  ['ready with no words', ready([])],
  ['ready with no word it can show', ready([{ word: 'all', direction: 'neutral', weight: 1 }])],
  ['ready with words that aren’t a list', ready({ council: 1 })],
  ['no answer at all', null],
])('%s has no words to show, so the section gives 16g’s line', (_, answer) => {
  expect(readyWords(answer)).toBeNull();
});
