import { TEST_SIGN_IN_HOOK_MARKER, testGoogleIdToken } from './test-sign-in-hook.e2e';
import { testGoogleIdToken as stubGoogleIdToken } from './test-sign-in-hook';

describe('test-sign-in-hook', () => {
  afterEach(() => {
    delete (window as { __dmtTestGoogleIdToken?: string }).__dmtTestGoogleIdToken;
  });

  it('returns null in production stub', () => {
    expect(stubGoogleIdToken()).toBeNull();
  });

  it('returns configured __dmtTestGoogleIdToken on localhost in e2e build', () => {
    expect(TEST_SIGN_IN_HOOK_MARKER).toBe('dmt-test-sign-in-hook:e2e-build-only');
    (window as { __dmtTestGoogleIdToken?: string }).__dmtTestGoogleIdToken = 'google-jwt-token';
    expect(testGoogleIdToken()).toBe('google-jwt-token');
  });
});
