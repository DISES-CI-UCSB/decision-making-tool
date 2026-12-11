import { randomBytes } from 'node:crypto';
import { expect, test } from '@playwright/test';
import {
  chooseContinueWithGoogle,
  expectNoEnglish,
  openAppInSpanish,
  openSignInDialog,
  signInDialog,
  spanish,
} from '../../../../support/browser/spanish-sign-in.ts';
import { provideTestSignInCredentials } from '../../../../support/browser/test-sign-in.ts';
import type { TestAccount } from '../../../../support/downloads/test-accounts.ts';
import { observeLiveReadiness } from '../../../../support/network/live-readiness.ts';
import { narrateCatalogTest } from '../../../../support/reporting/test-narration.ts';

const signInRequest = /identitytoolkit\.googleapis\.com\/v1\/accounts:signInWithPassword/;
const unrecognizedServerError = 'DMT_UNRECOGNIZED_FAILURE';

test('A person whose sign-in fails in Spanish gets a Spanish explanation, never raw error text.', async ({ page }) => {
  test.setTimeout(60_000);
  await narrateCatalogTest('FBT-051');
  const { networkSummary, whenServicesRespond } = observeLiveReadiness(page);
  const dialog = signInDialog(page);
  const error = page.locator('#auth-modal-entry-error');
  const supportCodeLine = page.locator('#auth-modal-entry-error-code');
  // No account exists for this address: both sign-in requests are answered by the test and never reach Firebase.
  const nobody = {
    email: `dmt-test-${randomBytes(8).toString('hex')}@dmt-test.invalid`,
    password: randomBytes(24).toString('base64url'),
  } as TestAccount;

  /** The dialog's text without the labelled support-code line, which is the one place a code may appear. */
  const textOutsideSupportCode = () =>
    dialog.evaluate((card) => {
      const copy = card.cloneNode(true) as HTMLElement;
      copy.querySelector('#auth-modal-entry-error-code')?.remove();
      return copy.textContent ?? '';
    });
  const expectNoRawErrorText = async () => {
    const text = await textOutsideSupportCode();
    expect(text).not.toContain('Firebase');
    expect(text).not.toContain('Error (');
    expect(text).not.toContain('auth/');
    await expectNoEnglish(dialog);
  };
  const expectStillSignedOut = async () => {
    // By id: the open dialog hides the header from role queries, which would make an absence check vacuous.
    await expect(page.locator('#foundation-header-logout-button')).toHaveCount(0);
    await expect(page.locator('#foundation-header-auth-toggle-button')).toBeVisible();
  };

  try {
    await test.step('A person using the tool in Spanish opens sign-in', async () => {
      await provideTestSignInCredentials(page, nobody);
      await whenServicesRespond(async () => {
        await openAppInSpanish(page);
        await openSignInDialog(page);
      });
    });

    await test.step('A dropped connection is explained in Spanish', async () => {
      await page.route(signInRequest, (route) => route.abort('connectionfailed'), { times: 1 });
      await chooseContinueWithGoogle(page);
      await expect(error).toHaveText(spanish['errors']['network']);
      await expect(supportCodeLine).toHaveCount(0);
      await expectNoRawErrorText();
      await expectStillSignedOut();
    });

    await test.step('A server error the app does not recognize is explained in Spanish', async () => {
      await page.route(
        signInRequest,
        (route) =>
          route.fulfill({
            status: 400,
            headers: { 'access-control-allow-origin': '*' },
            json: { error: { code: 400, message: unrecognizedServerError, errors: [] } },
          }),
        { times: 1 },
      );
      await chooseContinueWithGoogle(page);
      await expect(error).toContainText(spanish['errors']['signInFailed']);
      await expect(supportCodeLine).toHaveText(
        spanish['supportCode'].replace('{{code}}', 'auth/dmt-unrecognized-failure'),
      );
      await expectNoRawErrorText();
      await expectStillSignedOut();
    });
  } finally {
    await test.info().attach('live network summary', {
      body: JSON.stringify(networkSummary(), null, 2),
      contentType: 'application/json',
    });
  }
});
