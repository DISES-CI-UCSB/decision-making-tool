import { readFileSync } from 'node:fs';
import { expect, type Locator, type Page } from '@playwright/test';
import { headerSignInButton, openAppSignedOut } from './test-sign-in.ts';

/** The sign-in dialog's Spanish text, read from the app's translation file so approved rewording needs no test change. */
export const spanish = JSON.parse(
  readFileSync(new URL('../../../../public/i18n/es.json', import.meta.url), 'utf8'),
).auth.modal as Record<string, string> & Record<string, Record<string, string>>;

/** The English the sign-in dialog showed before it was translated (UCS-401), plus its newer error messages. */
const englishSentences = [
  'Close sign-in dialog',
  'Cancel',
  'Sign in with Google',
  'Verifying',
  'Authentication code',
  'Support code',
  'A Google account is required',
  'Google sign-in creates your account',
  'SMS is not used',
  'Continue with Google',
  'Sessions last 7 days',
  'Your authenticator was removed',
  'You set up an authenticator for this account',
  'email security most likely removed it',
  'After setup, you get an email',
  'You did nothing wrong',
  'What to do now',
  'Set up your authenticator again now',
  'Ask your IT team',
  'from email link scanning',
  'If your authenticator keeps disappearing',
  'Set up authenticator',
  'Scan this QR code',
  'Works with Duo Mobile',
  'Duo Mobile lists this',
  'Authenticator QR code',
  'Can’t scan',
  'Setting up',
  'Verify and continue',
  'Create a new QR code',
  'Enter authenticator code',
  'Open your authenticator app',
  'In Duo Mobile this is',
  'Use that entry',
  'Lost your authenticator',
  'Contact your administrator',
  'to reset MFA',
  'Verify',
  'Google sign-in failed',
  'Google sign-in did not finish',
  'Google sign-in was cancelled',
  'Your browser blocked',
  'could not reach the network',
  'Too many sign-in attempts',
  'This Google account is not active',
  'That code was incorrect or expired',
  'Enter the 6-digit code',
  'This account needs an authenticator app',
  'This sign-in challenge expired',
  'This sign-in expired',
  'was not confirmed yet',
  'Creating a new QR code',
  'can no longer be confirmed',
  'Google confirmed this sign-in',
  'Google needs a fresh sign-in',
  'already has an authenticator app',
];

export const signInDialog = (page: Page) => page.locator('#auth-modal-card');

/** Opens the app signed out, closes the welcome video, and switches to Spanish with the header's language switcher. */
export async function openAppInSpanish(page: Page): Promise<void> {
  await openAppSignedOut(page);
  await page.locator('#foundation-header-language-toggle-link-es').click();
  await expect(page.getByRole('button', { name: 'Iniciar sesión / Registrarse' })).toBeVisible();
}

/** Opens the sign-in dialog from the header without choosing anything yet. */
export async function openSignInDialog(page: Page): Promise<void> {
  await headerSignInButton(page).click();
  await expect(signInDialog(page)).toBeVisible();
}

/**
 * By id, not by name: an untranslated dialog must get past this click and fail on what the test actually checks.
 * The button's Spanish name is asserted where the first screen is checked.
 */
export async function chooseContinueWithGoogle(page: Page): Promise<void> {
  await page.locator('#auth-modal-entry-google-btn').click();
}

/** Each sentence is in the dialog, each button exists under that exact name, and none of the old English remains. */
export async function expectSpanishDialog(
  page: Page,
  { sentences, buttons }: { sentences: string[]; buttons: string[] },
): Promise<void> {
  const dialog = signInDialog(page);
  for (const sentence of sentences) {
    await expect(dialog).toContainText(sentence);
  }
  for (const name of [...buttons, spanish['close']]) {
    await expect(dialog.getByRole('button', { name, exact: true })).toBeVisible();
  }
  await expectNoEnglish(dialog);
}

/** Checks the visible text and the spoken labels (aria-label and image alt text). */
export async function expectNoEnglish(dialog: Locator): Promise<void> {
  const shown = await dialog.evaluate((card) => {
    const labels = [...card.querySelectorAll('[aria-label], [alt]')].map(
      (element) => element.getAttribute('aria-label') ?? element.getAttribute('alt') ?? '',
    );
    return [(card as HTMLElement).innerText, ...labels].join(' ').replace(/\s+/g, ' ');
  });
  const found = englishSentences.filter((sentence) => new RegExp(`\\b${sentence}\\b`).test(shown));
  expect(found, 'English sentences still shown in the sign-in dialog').toEqual([]);
}
