/**
 * Test Sign-In Hook, production stub: always null, so Google Identity Services is the only sign-in.
 * Only the `e2e` Angular build configuration swaps this file for test-sign-in-hook.e2e.ts.
 */
export function testGoogleIdToken(): string | null {
  return null;
}
