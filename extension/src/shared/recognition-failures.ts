// How often the extension failed to recognise a post (table 4.10, appendix B.13): one number in chrome.storage.local,
// added to by the background worker and reported by the panel's next request. No address and no text, only the count.
import type { RecognitionFailures } from '@shared/api/client';

export const RECOGNITION_FAILURES_KEY = 'recognitionFailures';

/** A stored value that is not a whole number above zero reads as zero. */
const asCount = (value: unknown) => (typeof value === 'number' && Number.isInteger(value) && value > 0 ? value : 0);

export interface StoredRecognitionFailures extends RecognitionFailures {
  /** One more use of Check with CrowdTrust that ended without a post. */
  add(): Promise<void>;
}

export function chromeRecognitionFailures(area: chrome.storage.StorageArea = chrome.storage.local): StoredRecognitionFailures {
  const read = async () => asCount((await area.get(RECOGNITION_FAILURES_KEY))[RECOGNITION_FAILURES_KEY]);
  const write = (count: number) => area.set({ [RECOGNITION_FAILURES_KEY]: count });
  return {
    waiting: read,
    async add() {
      await write((await read()) + 1);
    },
    async reported(count) {
      await write(Math.max(0, (await read()) - count));
    },
  };
}
