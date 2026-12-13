// The private record in the side panel (system design 4.1.6.8): Your vote weight on Account, whose sentence goes into the
// page in place when GET /me has answered, and how each vote settled in Your votes.
import * as f from '../../mock/fixtures.ts';
import type { Api } from '../api/client';
import { ApiError } from '../api/errors';
import type { Settlement, User, VoteList } from '../api/types';
import { applyFixes, lines, screen } from '../test/parity';
import { links, on } from '../test/states';
import { Panel } from './controller';
import { renderView } from './view';

const EMAIL = 'sample.reader@example.com';

interface Ask {
  retry?: boolean;
  answer(me: User): void;
  refuse(error: unknown): void;
}

/** A panel whose every GET /me waits until the test answers or refuses it. */
function setup() {
  const asks: Ask[] = [];
  const api = { getMe: (o?: { retry?: boolean }) => new Promise<User>((answer, refuse) => asks.push({ ...o, answer, refuse })) } as unknown as Api;
  const root = document.createElement('div');
  document.body.replaceChildren(root);
  const panel = new Panel(root, { api, links });
  return { panel, root, asks };
}

/** Account, open, with GET /me on its way. */
function opened() {
  const s = setup();
  s.panel.showAccount(EMAIL, 'password');
  return s;
}

const settle = () => new Promise((r) => setTimeout(r, 0));
const title = (root: Element) => root.querySelector('.ct-appbar__title')?.textContent;
const sentence = (root: Element) => root.querySelector('.ct-weight__text')?.textContent ?? null;
const block = (root: Element) => Array.from(root.querySelector('.ct-weight')!.children, (el) => el.textContent);
const back = (root: Element) => root.querySelector<HTMLAnchorElement>('.ct-appbar a')!.click();
/** The page as it stands, and as a screen file draws it. */
const page = (root: Element) => lines(root.querySelector('.ct-panel')!);
const drawn = (name: string) => lines(applyFixes(screen(`panel/${name}.html`)).querySelector('.ct-panel')!);

describe('Your vote weight (19, 19e, 19f)', () => {
  test('the page is there at once, with the block’s title and link; the answer puts the sentence in place and moves nothing else', async () => {
    const { root, asks } = opened();
    expect(title(root)).toBe('Account');
    expect(block(root)).toEqual(['Your vote weight', 'How your vote is weighted, opens in a new tab']);
    const focused = document.activeElement;
    expect(focused?.getAttribute('aria-label')).toBe('Back');
    const main = root.querySelector('main');
    asks[0]!.answer(f.user14());
    await settle();
    expect(page(root)).toEqual(drawn('19-account'));
    expect(root.querySelector('main')).toBe(main);
    expect(document.activeElement).toBe(focused);
    // Asked once, and again by itself when the service is busy: the reader waits for a line.
    expect(asks.map((a) => a.retry)).toEqual([true]);
  });

  test.each([
    ['19e-new-account', f.user()],
    ['19f-votes-settled', f.user20Nov()],
  ])('%s is what its answer gives', async (name, me) => {
    const { root, asks } = opened();
    asks[0]!.answer(me);
    await settle();
    expect(page(root)).toEqual(drawn(name));
  });

  test.each([
    [0, 0, 'New accounts start with a small weight. It grows when a vote of yours matches a published fact-check.'],
    [0, 1, 'None of your votes matched a published fact-check; 1 didn’t.'],
    [0, 12, 'None of your votes matched a published fact-check; 12 didn’t.'],
    [1, 0, '1 of your votes matched a published fact-check.'],
    [1, 1, '1 of your votes matched a published fact-check; 1 didn’t.'],
    [2, 0, '2 of your votes matched published fact-checks.'],
    [2, 1, '2 of your votes matched published fact-checks; 1 didn’t.'],
    [3, 0, '3 of your votes matched published fact-checks.'],
    [21, 11, '21 of your votes matched published fact-checks; 11 didn’t.'],
  ])('%i matched and %i missed', async (matched, missed, expected) => {
    const { root, asks } = opened();
    asks[0]!.answer({ ...f.user(), record: { new_account: matched + missed === 0, matched, missed } });
    await settle();
    expect(sentence(root)).toBe(expected);
  });

  test('the weight and the reputation it comes from are nowhere on the page', async () => {
    const { root, asks } = opened();
    asks[0]!.answer({ ...f.user20Nov(), reputation: 0.6 });
    await settle();
    expect(root.querySelector('main')!.textContent!.match(/[\d.%]*\d[\d.%]*/g)).toEqual(['2', '1']);
  });

  test.each<[string, (ask: Ask) => void]>([
    ['the service is busy', (ask) => ask.refuse(new ApiError(503, 'service_unavailable'))],
    ['there is no connection', (ask) => ask.refuse(new ApiError(0, 'network'))],
    ['the sign-in has ended', (ask) => ask.refuse(new ApiError(401, 'unauthorized'))],
    ['the service doesn’t give the record', (ask) => ask.answer({ ...f.user(), record: undefined } as unknown as User)],
  ])('when %s, the block keeps its title and its link, and nothing is guessed', async (_, end) => {
    const { root, asks } = opened();
    end(asks[0]!);
    await settle();
    expect(block(root)).toEqual(['Your vote weight', 'How your vote is weighted, opens in a new tab']);
    expect(title(root)).toBe('Account');
  });

  test('an answer that comes while a sheet is open over the page (19b) leaves the sheet, and is there when it closes', async () => {
    const { root, asks } = opened();
    const sheet = document.createElement('dialog');
    root.querySelector('.ct-panel')!.append(sheet);
    asks[0]!.answer(f.user14());
    await settle();
    expect(sheet.isConnected).toBe(true);
    sheet.remove();
    expect(page(root)).toEqual(drawn('19-account'));
  });

  test('an answer that comes under Your votes is on the page Back gives', async () => {
    const { panel, root, asks } = opened();
    panel.showVotes(f.myVotes());
    asks[0]!.answer(f.user14());
    await settle();
    expect(page(root)).toEqual(drawn('19c-your-votes'));
    back(root);
    expect(page(root)).toEqual(drawn('19-account'));
  });

  test('an answer that comes when the reader has gone back draws nothing', async () => {
    const { root, asks } = opened();
    back(root);
    const screenNow = root.firstElementChild;
    asks[0]!.answer(f.user14());
    await settle();
    expect(root.firstElementChild).toBe(screenNow);
    expect(root.querySelector('.ct-weight')).toBeNull();
  });

  test('the answer for an account that has signed out is not shown to the next one', async () => {
    const { panel, root, asks } = opened();
    panel.leaveAccount();
    panel.showAccount('another.reader@example.com', 'google');
    asks[0]!.answer(f.user20Nov());
    await settle();
    expect(sentence(root)).toBeNull();
    asks[1]!.answer(f.user());
    await settle();
    expect(sentence(root)).toMatch(/^New accounts start/);
  });

  test('opened again, the page asks again: a fact-check can have settled a vote since', async () => {
    const { panel, root, asks } = opened();
    asks[0]!.answer(f.user());
    await settle();
    back(root);
    panel.showAccount(EMAIL, 'password');
    expect(sentence(root)).toBeNull();
    asks[1]!.answer(f.user14());
    await settle();
    expect(page(root)).toEqual(drawn('19-account'));
    expect(asks).toHaveLength(2);
  });

  test('two answers out for the same account: the sentence is there once, the later one’s', async () => {
    const { panel, root, asks } = opened();
    back(root);
    panel.showAccount(EMAIL, 'password');
    asks[0]!.answer(f.user());
    await settle();
    asks[1]!.answer(f.user14());
    await settle();
    expect(page(root)).toEqual(drawn('19-account'));
  });

  test('Clear data on this device leaves the sentence where it is (19d), also when the answer comes after it', async () => {
    const first = opened();
    first.asks[0]!.answer(f.user14());
    await settle();
    const clear = (root: Element) => root.querySelector<HTMLButtonElement>('.ct-account > .ct-button--text')!.click();
    clear(first.root);
    await settle();
    expect(page(first.root)).toEqual(drawn('19d-data-cleared'));
    const second = opened();
    clear(second.root);
    await settle();
    second.asks[0]!.answer(f.user14());
    await settle();
    expect(page(second.root)).toEqual(drawn('19d-data-cleared'));
  });
});

describe('how each vote settled (19c, 19c2, 19c3)', () => {
  const list = (votes: VoteList['votes']) => renderView({ kind: 'votes', votes: { votes } }, on, links);
  const [vote] = f.myVotes().votes;

  test.each<[Settlement, string, string]>([
    ['waiting', 'waiting', 'Waiting for a fact-check.'],
    ['matched', 'matched', 'Matched the fact-check.'],
    ['missed', 'not-matched', 'Didn’t match the fact-check.'],
    ['not_counted', 'not-counted', 'Not counted for your weight.'],
    ['no_fact_check', 'no-fact-check', 'No fact-check found.'],
  ])('%s is the row’s last line, with words and an icon of its own', (settlement, mark, words) => {
    const row = list([{ ...vote!, settlement }]).querySelector('.ct-needs__row')!;
    const line = row.lastElementChild!;
    expect([line.className, line.textContent]).toEqual([`ct-needs__settle ct-needs__settle--${mark}`, words]);
    // The icon beside the same words in the package.
    const drawnLine = screen('../components.html').querySelector(`#weight .ct-needs__settle--${mark}`)!;
    expect(line.querySelector('path')!.getAttribute('d')).toBe(drawnLine.querySelector('path')!.getAttribute('d'));
  });

  test.each([['half_matched'], ['constructor'], [''], [null], [undefined]])('a row whose settlement is %s reads without the line', (settlement) => {
    const main = list([{ ...vote!, settlement: settlement as Settlement }, vote!]);
    const rows = Array.from(main.querySelectorAll('.ct-needs__row'), (row) => Array.from(row.children, (el) => el.className));
    expect(rows).toEqual([
      ['ct-needs__text', 'ct-needs__you', 'ct-needs__score'],
      ['ct-needs__text', 'ct-needs__you', 'ct-needs__score', 'ct-needs__settle ct-needs__settle--waiting'],
    ]);
  });

  test('before the first vote, one sentence stands in place of the list', () => {
    const main = list([]).querySelector('main')!;
    expect(Array.from(main.children, (el) => el.textContent)).toEqual(['You haven’t voted on a post yet. Posts you vote on appear here, newest first.', 'Only you see this list.']);
  });
});
