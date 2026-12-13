// @vitest-environment node
import * as f from '../../../shared/mock/fixtures.ts';
import { validate } from './spec';

const results = {
  b12: f.b12(),
  b12in: f.b12(true),
  b12Removed: f.b12Removed(),
  b13: f.b13(),
  b13NotSearched: f.b13NotSearched(),
  b13Related: f.b13Related(),
  b14: f.b14(),
  a13: f.a13(),
  c13: f.c13(),
  c13Anyway: f.c13Anyway(),
  d13: f.d13(),
  d13Split: f.d13Split(),
  d14: f.d14(),
  d13Nov: f.d13Nov(),
  pasted13: f.pasted13(),
};

// Contract v1.5: every score carries `blended_band` and `params_version`, and a result has no `reasons_status`.
test.each(Object.entries(results))('result %s matches Result', (_, value) => {
  expect(validate('Result', value)).toEqual([]);
});

test('every score carries its blended band, the band of blended_index', () => {
  const band = (n: number) => (n < 30 ? 'fake' : n < 70 ? 'uncertain' : 'real');
  for (const r of [...Object.values(results), f.b13Voted()]) {
    if (r.score) expect(r.score.blended_band).toBe(band(r.score.blended_index));
  }
});

test('an author’s record removed at the author’s request is a null reputation, and the post is scored without it (09e)', () => {
  const r = f.b12Removed();
  expect(r.machine?.author?.reputation).toBeNull();
  expect(r.reasons?.items.map((i) => i.factor)).toEqual(['content']);
});

test('Sample D’s daily rechecks have ended by 13 Nov (12c): no next recheck, the last day kept', () => {
  expect(f.d13Nov().fact_check).toMatchObject({ found: false, next_recheck_at: null, recheck_until: '2026-11-12' });
});

test.each(Object.entries(f.history))('history %s matches History', (_, value) => {
  expect(validate('History', value)).toEqual([]);
});

test('the other fixtures match their schemas', () => {
  expect(validate('VoteResult', f.b13Voted())).toEqual([]);
  expect(validate('NeedsVotesList', f.needsVotes())).toEqual([]);
});

// The private record (system design 4.1.6.8; contract v1.12): what Account counts is what Your votes shows line by line.
test.each([
  ['13 Oct (19e, 19c3, 26c)', f.user(), { votes: [] }, 0, 0],
  ['14 Oct (19, 19c, 26)', f.user14(), f.myVotes(), 0, 1],
  ['20 Nov (19f, 19c2, 26d)', f.user20Nov(), f.myVotes20Nov(), 2, 1],
])('the reader on %s: the account and its votes match their schemas and tell the same story', (_, me, list, matched, missed) => {
  expect(validate('User', me)).toEqual([]);
  expect(validate('VoteList', list)).toEqual([]);
  const settled = (kind: string) => list.votes.filter((v) => v.settlement === kind).length;
  expect([settled('matched'), settled('missed')]).toEqual([matched, missed]);
  expect(me.record).toEqual({ new_account: matched + missed === 0, matched, missed });
  expect(me.is_new_account).toBe(me.record.new_account);
  const cast = list.votes.map((v) => v.cast_at);
  expect(cast).toEqual([...cast].sort().reverse());
});

test('the votes of 20 Nov show every way a vote can stand', () => {
  expect(new Set(f.myVotes20Nov().votes.map((v) => v.settlement))).toEqual(new Set(['waiting', 'matched', 'missed', 'not_counted', 'no_fact_check']));
});

test('reasons add up to blended_index', () => {
  // With every item present: after voting or once voting closed, or before anyone voted (the crowd adds 0).
  for (const r of [f.b14(), f.a13(), f.b12(), f.b12Removed(), f.pasted13()]) {
    const sum = r.reasons!.items.reduce((s, i) => s + i.effect, r.reasons!.baseline);
    expect(sum).toBe(r.score!.blended_index);
  }
});

// Which words mattered (B.6): at most 10 words, at most five a group on the screen, each as written
// in its post, the largest weight first and at 1, since a weight is relative to the largest (UI package README).
test.each([
  ['a', f.a13()],
  ['b', f.b13()],
  ['c', f.c13()],
  ['d', f.d13()],
] as const)('Sample %s’s words are as B.6 and the package give them', (key, result) => {
  const words = f.words[key];
  const asWritten = result.post.text.split(/[\s.,!?]+/);
  expect(words.length).toBeLessThanOrEqual(10);
  for (const direction of ['real', 'fake']) expect(words.filter((w) => w.direction === direction).length).toBeLessThanOrEqual(5);
  expect(words[0]?.weight).toBe(1);
  expect(words.map((w) => w.weight)).toEqual(words.map((w) => w.weight).sort((x, y) => y - x));
  for (const w of words) {
    expect(asWritten).toContain(w.word);
    expect(w.weight).toBeGreaterThan(0);
    expect(w.weight).toBeLessThanOrEqual(1);
  }
  expect(f.wordsFor(result.post.text)).toEqual(words);
});

test('Sample B’s words give 16f’s rows and bars, and so does its pasted wording (22j)', () => {
  expect(f.words.b.map((w) => [w.word, w.direction, `${Math.round(w.weight * 100)}%`])).toEqual([
    ['council', 'real', '100%'],
    ['confirmed', 'real', '76%'],
    ['all', 'fake', '60%'],
    ['today', 'real', '44%'],
    ['free', 'fake', '32%'],
  ]);
  expect(f.wordsFor(f.pasted13().post.text)).toEqual(f.words.b);
});

test('a text outside the samples has no words, and nothing on the prototype is taken for a text', () => {
  expect(f.wordsFor('A text no sample has.')).toBeNull();
  expect(f.wordsFor('constructor')).toBeNull();
  const copy = f.wordsFor(f.texts.buses)!;
  copy[0]!.weight = 0;
  expect(f.words.b[0]?.weight).toBe(1);
});

test('the article pasted in 01c is over 5,000 characters', () => {
  expect(f.texts.article.length).toBeGreaterThan(5000);
});
