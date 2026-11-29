import { chromeRecognitionFailures, RECOGNITION_FAILURES_KEY } from './recognition-failures';

function fakeArea(start: Record<string, unknown> = {}) {
  const data: Record<string, unknown> = { ...start };
  return {
    data,
    area: {
      get: async (key: string) => (key in data ? { [key]: data[key] } : {}),
      set: async (items: Record<string, unknown>) => void Object.assign(data, items),
    } as unknown as chrome.storage.StorageArea,
  };
}

test('each failure adds one to the count waiting', async () => {
  const { area, data } = fakeArea();
  const failures = chromeRecognitionFailures(area);
  expect(await failures.waiting()).toBe(0);
  await failures.add();
  await failures.add();
  expect(await failures.waiting()).toBe(2);
  expect(data).toEqual({ [RECOGNITION_FAILURES_KEY]: 2 });
});

test('what was reported is taken away, never below zero', async () => {
  const { area, data } = fakeArea({ [RECOGNITION_FAILURES_KEY]: 5 });
  const failures = chromeRecognitionFailures(area);
  await failures.reported(3);
  expect(await failures.waiting()).toBe(2);
  await failures.reported(3);
  expect(data[RECOGNITION_FAILURES_KEY]).toBe(0);
});

test.each([['-2', -2], ['1.5', 1.5], ['"3"', '3'], ['null', null]])('a stored %s reads as zero', async (_, stored) => {
  const { area } = fakeArea({ [RECOGNITION_FAILURES_KEY]: stored });
  const failures = chromeRecognitionFailures(area);
  expect(await failures.waiting()).toBe(0);
  await failures.add();
  expect(await failures.waiting()).toBe(1);
});
