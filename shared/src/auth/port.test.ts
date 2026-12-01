// The start of the sign-in: one that throws, or whose module fails to load, leaves a reader signed out, not a blank page.
import { fakeAuth } from './fake';
import { AuthError, startAuth } from './port';

test('a start that works is the app’s sign-in', async () => {
  const fake = fakeAuth();
  expect(await startAuth(() => fake)).toBe(fake);
});

for (const [how, make] of [
  ['throws', () => fakeAuth({ broken: true })],
  ['fails to load its module', () => Promise.reject(new TypeError('Failed to fetch dynamically imported module'))],
] as const) {
  test(`a start that ${how} leaves a reader signed out, whose sign-in fails as Google not reached (14e)`, async () => {
    const auth = await startAuth(make);
    await expect(auth.ready()).resolves.toBeUndefined();
    expect(auth.current()).toBeNull();
    await expect(auth.token()).resolves.toBeNull();
    expect(auth.onChange(() => {})).toBeTypeOf('function');
    await expect(auth.signInWithGoogle()).rejects.toEqual(new AuthError('failed'));
    await expect(auth.signInWithEmail('sample.reader@example.com', 'samplepassword')).rejects.toEqual(new AuthError('failed'));
  });
}

test('a reader signed out that way came back from no full-page sign-in', async () => {
  const auth = await startAuth(() => fakeAuth({ broken: true }));
  await expect(auth.redirected!()).resolves.toBeNull();
});
