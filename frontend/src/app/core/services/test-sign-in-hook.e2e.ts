export const TEST_SIGN_IN_HOOK_MARKER = 'dmt-test-sign-in-hook:e2e-build-only';

const LOCAL_HOSTNAMES = new Set(['127.0.0.1', 'localhost']);

interface TestSignInWindow {
  __dmtTestGoogleIdToken?: string;
}

export function testGoogleIdToken(): string | null {
  const token = (window as TestSignInWindow).__dmtTestGoogleIdToken;
  if (!token || typeof token !== 'string') {
    return null;
  }
  if (!LOCAL_HOSTNAMES.has(location.hostname)) {
    console.warn(`${TEST_SIGN_IN_HOOK_MARKER}: refused outside 127.0.0.1 or localhost.`);
    return null;
  }
  return token;
}
