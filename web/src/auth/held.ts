// The vote chosen before a full-page sign-in, kept in this tab while Google has the page (system design 4.1.7, C.2).
import type { FlowOptions, HeldVote } from '@shared/auth/flow';

const KEY = 'ct:vote';

/** `storage` is asked for each time: a browser that refuses it throws. A vote that can't be kept is dropped. */
export function heldVote(storage: () => Storage = () => sessionStorage): NonNullable<FlowOptions['held']> {
  return {
    set(postId, vote) {
      try {
        storage().setItem(KEY, JSON.stringify({ postId, vote } satisfies HeldVote));
      } catch {
        // Full or refused: the vote is dropped.
      }
    },
    take() {
      try {
        const raw = storage().getItem(KEY);
        if (raw === null) return null;
        storage().removeItem(KEY);
        const held = JSON.parse(raw) as Partial<HeldVote> | null;
        return typeof held?.postId === 'string' && (held.vote === 'fake' || held.vote === 'real') ? { postId: held.postId, vote: held.vote } : null;
      } catch {
        // One that can't be read, or removed, is not sent.
        return null;
      }
    },
  };
}
