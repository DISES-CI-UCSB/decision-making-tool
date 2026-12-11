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
  authenticatorSetupScreen,
  firebaseTotpParameters,
  headerSignOutButton,
  provideTestSignInCredentials,
  readAuthenticatorSetupKey,
  scannerRemovalNoticeScreen,
} from '../../../../support/browser/test-sign-in.ts';
import {
  createTestAccountFactory,
  type TestAccount,
  type TestAccountFactory,
} from '../../../../support/downloads/test-accounts.ts';
import { serviceConfig } from '../../../../support/downloads/service-config.ts';
import { totpCode } from '../../../../support/downloads/totp.ts';
import { observeLiveReadiness } from '../../../../support/network/live-readiness.ts';
import { narrateCatalogTest } from '../../../../support/reporting/test-narration.ts';

test.describe('FBT-050', () => {
  let factory: TestAccountFactory;
  let scannedUser: TestAccount;

  test.beforeAll(async () => {
    test.setTimeout(60_000);
    factory = createTestAccountFactory();
    scannedUser = await factory.create({ status: 'active', role: 'user', allowedSirapIds: [], authenticator: false });
  });

  test.afterAll(async () => {
    test.setTimeout(60_000);
    await factory?.cleanUp();
  });

  test('A person whose authenticator was removed reads the email-scanner explanation in Spanish.', async ({ page }) => {
    test.setTimeout(90_000);
    await narrateCatalogTest('FBT-050');
    const { networkSummary, whenServicesRespond } = observeLiveReadiness(page);
    const setupScreen = authenticatorSetupScreen(page);
    const notice = scannerRemovalNoticeScreen(page);
    const { tierChip } = approvedAccessControls(page);

    try {
      await test.step('A person using the tool in Spanish signs in and sets up an authenticator', async () => {
        await provideTestSignInCredentials(page, scannedUser);
        await whenServicesRespond(async () => {
          await openAppInSpanish(page);
          await openSignInDialog(page);
          await chooseContinueWithGoogle(page);
          await expect(setupScreen.getByRole('img', { name: spanish['enroll']['qrAlt'], exact: true })).toBeVisible({
            timeout: 20_000,
          });
        });
        const setupKey = await readAuthenticatorSetupKey(page);
        await setupScreen
          .getByLabel(spanish['codeLabel'])
          .fill(totpCode(setupKey, firebaseTotpParameters, Date.now()));
        await setupScreen.getByRole('button', { name: spanish['enroll']['verifyAndContinue'], exact: true }).click();
        await whenServicesRespond(async () => {
          await expect(setupScreen).toHaveCount(0, { timeout: 20_000 });
        });
        await expect(tierChip).toHaveText(/^\s*Nivel 2\s*$/);
      });

      await test.step('The authenticator is removed, as an email scanner would, and the person signs out', async () => {
        await factory.removeAuthenticatorAndEndSessions(scannedUser.uid);
        await headerSignOutButton(page).click();
        await expect(tierChip).toHaveCount(0);
      });

      await test.step('Signing in again explains in Spanish what happened and what to do', async () => {
        await openSignInDialog(page);
        await chooseContinueWithGoogle(page);
        await whenServicesRespond(async () => {
          await expect(notice).toBeVisible({ timeout: 20_000 });
        });
        const { scannerNotice } = spanish;
        await expectSpanishDialog(page, {
          sentences: [
            scannerNotice['title'],
            scannerNotice['removed'],
            scannerNotice['explanation'],
            scannerNotice['stepsTitle'],
          ],
          buttons: [scannerNotice['setUpAgain'], spanish['cancel']],
        });
        await expect(notice.getByRole('listitem')).toHaveText([
          scannerNotice['stepSetUpAgain'],
          `${scannerNotice['stepExcludeBeforeDomain']} ${serviceConfig.firebaseWebConfig.authDomain} ${scannerNotice['stepExcludeAfterDomain']}`,
          scannerNotice['stepContactAdmin'],
        ]);
      });

      await test.step('No new QR code appears before the person chooses to set up again', async () => {
        await expect(setupScreen).toHaveCount(0);
        await expect(page.locator('#auth-modal-mfa-enroll-qr')).toHaveCount(0);
      });
    } finally {
      await test.info().attach('live network summary', {
        body: JSON.stringify(networkSummary(), null, 2),
        contentType: 'application/json',
      });
    }
  });
});
