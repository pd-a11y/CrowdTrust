// A fact-check as the panel draws it when the API gives a review without a rating or a publisher, which the contract
// allows (both may be null): what is missing is left out, and no "null" or empty quotation marks are drawn.
import * as f from '../../mock/fixtures.ts';
import type { FactCheck, Result } from '../api/types';
import { ledger, relatedFactCheck, verdict, why } from './parts';

const related = (fc: Partial<FactCheck> = {}): FactCheck => ({ ...f.b13Related().fact_check!, ...fc });
const applied = (fc: Partial<FactCheck>): Result => {
  const result = f.b14();
  return { ...result, fact_check: { ...result.fact_check!, ...fc } };
};
const text = (el: Element | null | undefined) => el?.textContent?.replace(/\s+/g, ' ').trim();

describe('08, a related fact-check', () => {
  test('names its publisher and quotes its rating', () => {
    const part = relatedFactCheck(related());
    expect([...part.querySelectorAll('.ct-factcheck__meta span')].map(text)).toEqual(['Related fact-check', 'Sample Fact Desk']);
    expect(text(part.querySelector('.ct-factcheck__note'))).toBe('Rated “Mostly false”. It doesn’t change this score.');
  });

  test('without a rating says only that it doesn’t change the score', () => {
    const part = relatedFactCheck(related({ rating_text: null, mapped_score: null }));
    expect(text(part.querySelector('.ct-factcheck__note'))).toBe('It doesn’t change this score.');
  });

  test('without a publisher draws no empty place for one', () => {
    const part = relatedFactCheck(related({ publisher: null }));
    expect([...part.querySelectorAll('.ct-factcheck__meta span')].map(text)).toEqual(['Related fact-check']);
    expect(part.textContent).not.toContain('null');
  });
});

describe('07, a fact-check that applies, without a publisher', () => {
  test('the verdict and the ledger say who rated it only when the API names them', () => {
    expect(text(verdict(applied({}), null).querySelector('.ct-verdict__line'))).toBe('Rated “False” by Sample Fact Desk.');
    const line = verdict(applied({ publisher: null }), null).querySelector('.ct-verdict__line');
    expect(text(line)).toBe('Rated “False”.');
    const rows = ledger(applied({ publisher: null }), null).textContent ?? '';
    expect(rows).toContain('Rated “False” on ');
    expect(rows).not.toContain('null');
  });

  test('the Why group names it only when the API does, and keeps no empty place for one', () => {
    const nav = { details: () => {}, history: () => {} };
    const named = (fc: Partial<FactCheck>) => [...why(applied(fc), nav).querySelectorAll('.ct-factcheck__meta > *')].map((el) => el.tagName);
    expect(named({})).toEqual(['SPAN', 'TIME']);
    expect(named({ publisher: null })).toEqual(['TIME']);
  });
});
