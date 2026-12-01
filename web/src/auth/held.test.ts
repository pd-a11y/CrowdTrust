// The vote kept in this tab while a full-page sign-in has the page.
import { heldVote } from './held';

const KEY = 'ct:vote';
const refuse = () => {
  throw new DOMException('refused', 'SecurityError');
};

beforeEach(() => sessionStorage.clear());

test('is read once and removed', () => {
  heldVote().set('x:1845000000000000000', 'real');
  expect(sessionStorage).toHaveLength(1);
  expect(sessionStorage.getItem(KEY)).not.toBeNull();
  // Another page of the tab.
  const next = heldVote();
  expect(next.take()).toEqual({ postId: 'x:1845000000000000000', vote: 'real' });
  expect(sessionStorage).toHaveLength(0);
  expect(next.take()).toBeNull();
});

test('is the last one set', () => {
  heldVote().set('x:1845000000000000000', 'real');
  heldVote().set('x:1845000000000000001', 'fake');
  expect(heldVote().take()).toEqual({ postId: 'x:1845000000000000001', vote: 'fake' });
});

test.each(['not JSON', 'null', '"real"', '{"vote":"real"}', '{"postId":1,"vote":"real"}', '{"postId":"x:1","vote":"maybe"}'])('what is not a vote (%s) is dropped', (raw) => {
  sessionStorage.setItem(KEY, raw);
  expect(heldVote().take()).toBeNull();
  expect(sessionStorage).toHaveLength(0);
});

test.each<[string, () => Storage]>([
  ['refuses its storage', refuse],
  ['has none', () => undefined as unknown as Storage],
  ['has a full one', () => ({ setItem: refuse, getItem: () => null }) as unknown as Storage],
])('a browser that %s drops the vote and goes on', (_, storage) => {
  const held = heldVote(storage);
  expect(() => held.set('x:1', 'real')).not.toThrow();
  expect(held.take()).toBeNull();
});

test('one that can’t be removed is not given: a later load would send it again', () => {
  const stuck = { getItem: () => '{"postId":"x:1","vote":"real"}', removeItem: refuse } as unknown as Storage;
  expect(heldVote(() => stuck).take()).toBeNull();
});
