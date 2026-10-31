// Last score shown per post, for state 13. Post IDs and scores only, at most 500.
import type { LastSeen } from '@shared/panel/controller';

const INDEX = 'seen:index';
const LIMIT = 500;

export function chromeLastSeen(area: chrome.storage.StorageArea = chrome.storage.local): LastSeen {
  return {
    async get(postId) {
      const key = `seen:${postId}`;
      const got = await area.get(key);
      return typeof got[key] === 'number' ? (got[key] as number) : null;
    },
    async set(postId, score) {
      const index = ((await area.get(INDEX))[INDEX] as string[] | undefined) ?? [];
      const next = [...index.filter((id) => id !== postId), postId];
      const dropped = next.splice(0, Math.max(0, next.length - LIMIT));
      await area.set({ [INDEX]: next, [`seen:${postId}`]: score });
      if (dropped.length) await area.remove(dropped.map((id) => `seen:${id}`));
    },
  };
}
