// The Firebase adapter's verification link (29, 29b): the email it was sent to, read before the code is used up.
import { firebaseAuthPort, type FirebaseAuthModule } from './firebase';
import { AuthError } from './port';

function setup(check: () => Promise<{ data: { email?: string | null } }>) {
  const calls: string[] = [];
  const fb = {
    checkActionCode: async (_: unknown, code: string) => (calls.push(`check ${code}`), check()),
    applyActionCode: async (_: unknown, code: string) => void calls.push(`apply ${code}`),
  } as unknown as FirebaseAuthModule;
  return { port: firebaseAuthPort(fb, { currentUser: null }, async () => Promise.reject(new Error('unused'))), calls };
}

test('the link from 14d verifies the email and gives it, for 29 to name', async () => {
  const { port, calls } = setup(async () => ({ data: { email: 'sample.reader@example.com' } }));
  await expect(port.verifyEmail('sample-verify-code')).resolves.toBe('sample.reader@example.com');
  expect(calls).toEqual(['check sample-verify-code', 'apply sample-verify-code']);
});

test('a link that expired or was used is link_expired (29b), and nothing is applied', async () => {
  const { port, calls } = setup(async () => Promise.reject(Object.assign(new Error('used'), { code: 'auth/invalid-action-code' })));
  await expect(port.verifyEmail('old-code')).rejects.toEqual(new AuthError('link_expired'));
  expect(calls).toEqual(['check old-code']);
});
