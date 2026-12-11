import { expect, test } from '@playwright/test';
import {
  chooseContinueWithGoogle,
  expectSpanishDialog,
  openAppInSpanish,
  openSignInDialog,
  spanish,
} from '../../../../support/browser/spanish-sign-in.ts';
import {
  approvedAccessControls,
  authenticatorCodeScreen,
  authenticatorSetupScreen,
  firebaseTotpParameters,
  headerSignOutButton,
  provideTestSignInCredentials,
  readAuthenticatorSetupKey,
  waitForFreshCodeWindow,
  wrongAuthenticatorCode,
} from '../../../../support/browser/test-sign-in.ts';
import {
  createTestAccountFactory,
  type TestAccount,
  type TestAccountFactory,
} from '../../../../support/downloads/test-accounts.ts';
import { totpCode } from '../../../../support/downloads/totp.ts';
import { observeLiveReadiness } from '../../../../support/network/live-readiness.ts';
import { narrateCatalogTest } from '../../../../support/reporting/test-narration.ts';

test.describe('FBT-049', () => {
  let factory: TestAccountFactory;
  let newUser: TestAccount;

  test.beforeAll(async () => {
    test.setTimeout(60_000);
    factory = createTestAccountFactory();
    newUser = await factory.create({ status: 'active', role: 'user', allowedSirapIds: [], authenticator: false });
  });

  test.afterAll(async () => {
    test.setTimeout(60_000);
    await factory?.cleanUp();
  });

  test('A person using the tool in Spanish reads every step of sign-in in Spanish.', async ({ page }) => {
    test.setTimeout(90_000);
    await narrateCatalogTest('FBT-049');
    const { networkSummary, whenServicesRespond } = observeLiveReadiness(page);
    const setupScreen = authenticatorSetupScreen(page);
    const codeScreen = authenticatorCodeScreen(page);
    const { tierChip } = approvedAccessControls(page);
    const codeField = (screen: typeof setupScreen) => screen.getByLabel(spanish['codeLabel']);
    let setupKey = '';
    let setupCodeAcceptedAtMs = 0;

    try {
      await test.step('The first sign-in screen is in Spanish', async () => {
        await provideTestSignInCredentials(page, newUser);
        await whenServicesRespond(async () => {
          await openAppInSpanish(page);
          await openSignInDialog(page);
        });
        const { entry } = spanish;
        await expectSpanishDialog(page, {
          sentences: [entry['title'], entry['requirementGoogle'], entry['requirementAuthenticator'], entry['sessionNotice']],
          buttons: [entry['continueWithGoogle']],
        });
      });

      await test.step('The authenticator setup screen is in Spanish', async () => {
        await chooseContinueWithGoogle(page);
        const { enroll } = spanish;
        await whenServicesRespond(async () => {
          await expect(setupScreen.getByRole('img', { name: enroll['qrAlt'], exact: true })).toBeVisible({
            timeout: 20_000,
          });
        });
        setupKey = await readAuthenticatorSetupKey(page);
        await expect(codeField(setupScreen)).toBeVisible();
        await expectSpanishDialog(page, {
          sentences: [
            enroll['title'],
            enroll['instructions'],
            enroll['supportedApps'],
            enroll['duoHintBeforeIssuer'],
            enroll['cantScan'],
            spanish['codeLabel'],
          ],
          buttons: [enroll['verifyAndContinue'], spanish['cancel']],
        });
      });

      await test.step('A wrong code gets a Spanish error', async () => {
        await codeField(setupScreen).fill(wrongAuthenticatorCode(setupKey, firebaseTotpParameters, Date.now()));
        await setupScreen.getByRole('button', { name: spanish['enroll']['verifyAndContinue'], exact: true }).click();
        await whenServicesRespond(async () => {
          await expect(setupScreen.getByRole('alert')).toContainText(spanish['totpErrors']['retry'], { timeout: 20_000 });
        });
        await expectSpanishDialog(page, {
          sentences: [spanish['supportCode'].replace('{{code}}', 'auth/invalid-verification-code')],
          buttons: [spanish['enroll']['verifyAndContinue']],
        });
      });

      await test.step('The right code signs the person in, and they sign out', async () => {
        setupCodeAcceptedAtMs = Date.now();
        await codeField(setupScreen).fill(totpCode(setupKey, firebaseTotpParameters, setupCodeAcceptedAtMs));
        await setupScreen.getByRole('button', { name: spanish['enroll']['verifyAndContinue'], exact: true }).click();
        await whenServicesRespond(async () => {
          await expect(setupScreen).toHaveCount(0, { timeout: 20_000 });
        });
        await expect(tierChip).toHaveText(/^\s*Nivel 2\s*$/);
        await headerSignOutButton(page).click();
        await expect(tierChip).toHaveCount(0);
      });

      await test.step('The authenticator code screen is in Spanish', async () => {
        await openSignInDialog(page);
        await chooseContinueWithGoogle(page);
        await whenServicesRespond(async () => {
          await expect(codeScreen).toBeVisible({ timeout: 20_000 });
        });
        const { challenge } = spanish;
        await expect(codeField(codeScreen)).toBeVisible();
        await expectSpanishDialog(page, {
          sentences: [
            challenge['title'],
            challenge['instructions'],
            challenge['duoHintBeforeIssuer'],
            challenge['duoHintAfterIssuer'],
            challenge['lost'],
            challenge['contactAdmin'],
            challenge['resetNext'],
            spanish['codeLabel'],
          ],
          buttons: [challenge['verify'], spanish['cancel']],
        });
      });

      await test.step('The right code signs the person in again', async () => {
        await waitForFreshCodeWindow(setupCodeAcceptedAtMs, firebaseTotpParameters);
        await codeField(codeScreen).fill(totpCode(setupKey, firebaseTotpParameters, Date.now()));
        await codeScreen.getByRole('button', { name: spanish['challenge']['verify'], exact: true }).click();
        await whenServicesRespond(async () => {
          await expect(codeScreen).toHaveCount(0, { timeout: 20_000 });
        });
        await expect(tierChip).toHaveText(/^\s*Nivel 2\s*$/);
      });
    } finally {
      await test.info().attach('live network summary', {
        body: JSON.stringify(networkSummary(), null, 2),
        contentType: 'application/json',
      });
    }
  });
});
