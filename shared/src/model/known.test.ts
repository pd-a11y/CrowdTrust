import * as f from '../../mock/fixtures.ts';
import type { Result } from '../api/types';
import { drawable, isBand, lookup } from './known';

test('every sample can be drawn', () => {
  for (const r of [f.b12(), f.b12Removed(), f.b13(), f.b13Related(), f.b13NotSearched(), f.b14(), f.a13(), f.c13(), f.c13Anyway(), f.d13(), f.d13Split(), f.d14(), f.d13Nov(), f.pasted13()]) {
    expect(drawable(r)).toBe(true);
  }
});

test('a band, basis or gate status this version doesn’t know can’t be drawn (20e)', () => {
  const r = f.b13();
  expect(drawable({ ...r, score: { ...r.score!, band: 'mostly_real' as never } })).toBe(false);
  expect(drawable({ ...r, score: { ...r.score!, basis: 'crowd' as never } })).toBe(false);
  expect(drawable({ ...r, gate: { ...r.gate, status: 'not_a_claim' as never } })).toBe(false);
});

test('a scored result needs the parts every result draws; a stopped one needs only the gate', () => {
  expect(drawable({ ...f.b13(), crowd: null })).toBe(false);
  expect(drawable({ ...f.b13(), score: null })).toBe(false);
  expect(drawable(f.c13())).toBe(true);
  expect(drawable(null)).toBe(false);
  expect(drawable({} as Result)).toBe(false);
});

test('lookups never reach the prototype', () => {
  expect(lookup({ a: 'A' }, 'a')).toBe('A');
  expect(lookup({ a: 'A' }, 'constructor')).toBeNull();
  expect(lookup({ a: 'A' }, null)).toBeNull();
  expect([isBand('fake'), isBand('Fake'), isBand(undefined)]).toEqual([true, false, false]);
});
