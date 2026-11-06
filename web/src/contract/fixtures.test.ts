// @vitest-environment node
import * as f from '../../../shared/mock/fixtures.ts';
import { validate } from './spec';

const results = {
  b12: f.b12(),
  b12in: f.b12(true),
  b12Pending: f.b12Pending(),
  b12Unavailable: f.b12Unavailable(),
  b13: f.b13(),
  b13NotSearched: f.b13NotSearched(),
  b13Related: f.b13Related(),
  b14: f.b14(),
  a13: f.a13(),
  c13: f.c13(),
  d13: f.d13(),
  d13Split: f.d13Split(),
  pasted13: f.pasted13(),
};

test.each(Object.entries(results))('result %s matches Result', (_, value) => {
  expect(validate('Result', value)).toEqual([]);
});

test.each(Object.entries(f.history))('history %s matches History', (_, value) => {
  expect(validate('History', value)).toEqual([]);
});

test('the other fixtures match their schemas', () => {
  expect(validate('VoteResult', f.b13Voted())).toEqual([]);
  expect(validate('User', f.user())).toEqual([]);
  expect(validate('VoteList', f.myVotes())).toEqual([]);
  expect(validate('NeedsVotesList', f.needsVotes())).toEqual([]);
});

test('reasons add up to blended_index', () => {
  for (const r of [f.b14(), f.a13()]) {
    const sum = r.reasons!.items.reduce((s, i) => s + i.effect, r.reasons!.baseline);
    expect(sum).toBe(r.score!.blended_index);
  }
});

test('the article pasted in 01c is over 5,000 characters', () => {
  expect(f.texts.article.length).toBeGreaterThan(5000);
});
