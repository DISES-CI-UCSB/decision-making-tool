import { Injectable, inject } from '@angular/core';
import {
  BackendApiError,
  BackendSessionService,
  type BackendUserRecord,
} from '@core/services/backend-session.service';
import { QrCodeService } from './qr-code.service';

export const AUTH_ERROR_MFA_REQUIRED = 'auth/multi-factor-auth-required';
export const AUTH_ERROR_INVALID_OTP = 'auth/invalid-verification-code';
export const AUTH_ERROR_INVALID_VERIFICATION_ID = 'auth/invalid-verification-id';
export const AUTH_ERROR_CODE_EXPIRED = 'auth/code-expired';
export const AUTH_ERROR_REQUIRES_RECENT_LOGIN = 'auth/requires-recent-login';
export const AUTH_ERROR_USER_TOKEN_EXPIRED = 'auth/user-token-expired';
export const AUTH_ERROR_MISSING_MFA_INFO = 'auth/missing-multi-factor-info';
export const AUTH_ERROR_SECOND_FACTOR_ALREADY_ENROLLED = 'auth/second-factor-already-in-use';
export const AUTH_ERROR_TOO_MANY_REQUESTS = 'auth/too-many-requests';
export const TOTP_ENROLLMENT_EXPIRED_CODE = 'totp/enrollment-expired';

export const TOTP_ISSUER = 'Eco Plan Tool';
export const TOTP_DISPLAY_NAME = 'Authenticator app';
export const TOTP_INVALID_FORMAT_CODE = 'totp/invalid-format';

export function totpAccountLabel(accountName: string, issuer = TOTP_ISSUER): string {
  const trimmed = accountName.trim();
  if (!trimmed || trimmed === issuer || trimmed.startsWith(`${issuer} (`)) {
    return trimmed || issuer;
  }
  return `${issuer} (${trimmed})`;
}

export interface TotpOtpauthInput {
  issuer: string;
  accountName: string;
  secretKey: string;
  algorithm: string;
  digits: number;
  periodSeconds: number;
}

export function buildTotpOtpauthUri(input: TotpOtpauthInput): string {
  const issuer = input.issuer.trim() || TOTP_ISSUER;
  const accountName = input.accountName.trim() || 'unknownuser';
  const label = totpAccountLabel(accountName, issuer);
  const query = [
    ['secret', input.secretKey],
    ['issuer', issuer],
    ['algorithm', (input.algorithm || 'SHA1').toUpperCase()],
    ['digits', String(input.digits || 6)],
    ['period', String(input.periodSeconds || 30)],
  ]
    .map(([key, value]) => `${encodeURIComponent(key)}=${encodeURIComponent(value)}`)
    .join('&');
  return `otpauth://totp/${encodeURIComponent(label)}?${query}`;
}

export function reuseOpenEnrollment<T>(
  cached: { uid: string; session: T } | null,
  uid: string,
): T | null {
  if (!cached || cached.uid !== uid) {
    return null;
  }
  return cached.session;
}

export const TOTP_RETRY_MESSAGE =
  'That code was incorrect or expired. Try the current 6-digit code.';
export const TOTP_FORMAT_MESSAGE = 'Enter the 6-digit code from your authenticator app.';
export const TOTP_NO_HINT_MESSAGE =
  'This account needs an authenticator app. SMS is not supported.';
export const TOTP_RESTART_MESSAGE = 'This sign-in challenge expired. Sign in with Google again.';
/** Same text as the backend's lockout error (backend/app/auth/service.py). */
export const TOTP_TOO_MANY_CODES_MESSAGE =
  'Too many incorrect codes. Wait 15 minutes, then try again.';
export const TOTP_USER_TOKEN_EXPIRED_MESSAGE =
  'This sign-in expired. Sign in with Google again to continue authenticator setup.';
export const TOTP_ENROLLMENT_UNCONFIRMED_CODE = 'totp/enrollment-unconfirmed';
export const TOTP_ENROLLMENT_UNCONFIRMED_MESSAGE =
  'The authenticator code was not confirmed yet. Keep this QR code and enter the current 6-digit code again.';
export const TOTP_ENROLLMENT_REPLACE_WARNING =
  'Creating a new QR code stops the Eco Plan Tool entry already in Duo Mobile from working.';
export const TOTP_ENROLLMENT_REPLACE_REQUIRED_MESSAGE =
  'This authenticator setup can no longer be confirmed. Create a new QR code to replace it.';
export const TOTP_RECENT_LOGIN_MESSAGE =
  'Google confirmed this sign-in. The same QR code is still valid. Enter the current 6-digit code.';
export const TOTP_RECENT_LOGIN_FAILED_MESSAGE =
  'Google needs a fresh sign-in before this authenticator can be saved. The same QR code is still valid. Try again, then enter the current code.';
export const TOTP_ALREADY_ENROLLED_CODE = 'totp/already-enrolled';
export const TOTP_ALREADY_ENROLLED_MESSAGE =
  'This account already has an authenticator app. Continue signing in.';

const TOTP_MESSAGE_KEYS = new Map<string, string>(
  [
    [TOTP_RETRY_MESSAGE, 'retry'],
    [TOTP_FORMAT_MESSAGE, 'format'],
    [TOTP_NO_HINT_MESSAGE, 'noAuthenticator'],
    [TOTP_RESTART_MESSAGE, 'restart'],
    [TOTP_TOO_MANY_CODES_MESSAGE, 'tooManyCodes'],
    [TOTP_USER_TOKEN_EXPIRED_MESSAGE, 'userTokenExpired'],
    [TOTP_ENROLLMENT_UNCONFIRMED_MESSAGE, 'unconfirmed'],
    [TOTP_ENROLLMENT_REPLACE_WARNING, 'replaceWarning'],
    [TOTP_ENROLLMENT_REPLACE_REQUIRED_MESSAGE, 'replaceRequired'],
    [TOTP_RECENT_LOGIN_MESSAGE, 'recentLogin'],
    [TOTP_RECENT_LOGIN_FAILED_MESSAGE, 'recentLoginFailed'],
    [TOTP_ALREADY_ENROLLED_MESSAGE, 'alreadyEnrolled'],
  ].map(([message, name]) => [message, `auth.modal.totpErrors.${name}`]),
);

/**
 * Translation key for one of the messages above. The English constants stay the
 * `Error.message`; the dialog shows only the translated key.
 */
export function totpMessageKey(message: string): string {
  return TOTP_MESSAGE_KEYS.get(message) ?? 'auth.modal.totpErrors.restart';
}

export type TotpErrorKind = 'retry' | 'restart' | 'recover';

export class TotpMfaError extends Error {
  readonly kind: TotpErrorKind;
  readonly code: string;

  constructor(kind: TotpErrorKind, code: string, message: string) {
    super(message);
    this.name = 'TotpMfaError';
    this.kind = kind;
    this.code = code;
  }
}

export interface TotpEnrollmentSession {
  readonly factorId: string;
  readonly qrCodeUrl: string;
  readonly qrCodeDataUrl: string;
  readonly secretKey: string;
  readonly accountName: string;
  readonly issuer: string;
  readonly enrollmentCompletionDeadline: string;
  readonly codeLength: number;
  readonly codeIntervalSeconds: number;
}

export interface TotpChallengeSession {
  readonly challengeToken: string;
  readonly factorId: string;
  readonly email?: string;
  readonly hintDisplayName?: string | null;
}

export function isAuthError(error: unknown): error is { code: string; message?: string } {
  return (
    typeof error === 'object' &&
    error !== null &&
    'code' in error &&
    typeof (error as { code: unknown }).code === 'string'
  );
}

export function isMultiFactorAuthRequired(error: unknown): boolean {
  return isAuthError(error) && error.code === AUTH_ERROR_MFA_REQUIRED;
}

export function isTotpMfaError(error: unknown): error is TotpMfaError {
  return error instanceof TotpMfaError;
}

const TOTP_SUPPORT_CODE_PATTERN = /^(auth|totp)\/[a-z0-9-]+$/;

export function totpSupportCode(code: string | null | undefined): string | null {
  if (!code || !TOTP_SUPPORT_CODE_PATTERN.test(code)) {
    return null;
  }
  return code;
}

export function normalizeTotpCode(otp: string): string {
  return otp.replace(/\s+/g, '');
}

export function isSixDigitTotpCode(otp: string): boolean {
  return /^\d{6}$/.test(normalizeTotpCode(otp));
}

export function requireSixDigitTotpCode(otp: string): string {
  const code = normalizeTotpCode(otp);
  if (!isSixDigitTotpCode(code)) {
    throw new TotpMfaError('retry', TOTP_INVALID_FORMAT_CODE, TOTP_FORMAT_MESSAGE);
  }
  return code;
}

export function classifyTotpErrorCode(code: string): TotpErrorKind {
  if (code === TOTP_ENROLLMENT_UNCONFIRMED_CODE || code === TOTP_ENROLLMENT_EXPIRED_CODE) {
    return 'recover';
  }
  if (
    code === AUTH_ERROR_INVALID_OTP ||
    code === AUTH_ERROR_INVALID_VERIFICATION_ID ||
    code === AUTH_ERROR_CODE_EXPIRED ||
    code === AUTH_ERROR_REQUIRES_RECENT_LOGIN ||
    code === AUTH_ERROR_TOO_MANY_REQUESTS ||
    code === TOTP_INVALID_FORMAT_CODE
  ) {
    return 'retry';
  }
  if (code === AUTH_ERROR_USER_TOKEN_EXPIRED || code === 'token_expired') {
    return 'restart';
  }
  return 'restart';
}

export function totpErrorMessage(code: string, kind: TotpErrorKind): string {
  if (code === AUTH_ERROR_TOO_MANY_REQUESTS) {
    return TOTP_TOO_MANY_CODES_MESSAGE;
  }
  if (code === AUTH_ERROR_REQUIRES_RECENT_LOGIN) {
    return TOTP_RECENT_LOGIN_FAILED_MESSAGE;
  }
  if (code === AUTH_ERROR_USER_TOKEN_EXPIRED || code === 'token_expired') {
    return TOTP_USER_TOKEN_EXPIRED_MESSAGE;
  }
  if (code === TOTP_ENROLLMENT_UNCONFIRMED_CODE) {
    return TOTP_ENROLLMENT_UNCONFIRMED_MESSAGE;
  }
  if (code === TOTP_ENROLLMENT_EXPIRED_CODE) {
    return TOTP_ENROLLMENT_REPLACE_REQUIRED_MESSAGE;
  }
  if (code === TOTP_INVALID_FORMAT_CODE) {
    return TOTP_FORMAT_MESSAGE;
  }
  if (code === TOTP_ALREADY_ENROLLED_CODE) {
    return TOTP_ALREADY_ENROLLED_MESSAGE;
  }
  return kind === 'retry' ? TOTP_RETRY_MESSAGE : TOTP_RESTART_MESSAGE;
}

export function toTotpMfaError(error: unknown): TotpMfaError {
  if (error instanceof TotpMfaError) {
    return error;
  }
  if (error instanceof BackendApiError) {
    const kind = classifyTotpErrorCode(error.code);
    return new TotpMfaError(kind, error.code, error.message || totpErrorMessage(error.code, kind));
  }
  const code = isAuthError(error) ? error.code : 'auth/internal-error';
  const kind = classifyTotpErrorCode(code);
  return new TotpMfaError(kind, code, totpErrorMessage(code, kind));
}

export function readEnrollmentDeadlineMs(deadline: string): number | null {
  const expiresAt = Date.parse(deadline);
  return Number.isFinite(expiresAt) ? expiresAt : null;
}

export function requireOpenEnrollmentDeadline(deadline: string, nowMs = Date.now()): void {
  const expiresAt = readEnrollmentDeadlineMs(deadline);
  if (expiresAt !== null && nowMs >= expiresAt) {
    throw new TotpMfaError(
      'recover',
      TOTP_ENROLLMENT_EXPIRED_CODE,
      TOTP_ENROLLMENT_REPLACE_REQUIRED_MESSAGE,
    );
  }
}

export function canBeginTotpEnrollment(enrolledAfterRefresh: boolean): boolean {
  return !enrolledAfterRefresh;
}

export function requireVisibleTotpEnrollment(enrolledAfterRefresh: boolean): void {
  if (!enrolledAfterRefresh) {
    throw new TotpMfaError(
      'recover',
      TOTP_ENROLLMENT_UNCONFIRMED_CODE,
      TOTP_ENROLLMENT_UNCONFIRMED_MESSAGE,
    );
  }
}

@Injectable({ providedIn: 'root' })
export class TotpMfaService {
  private readonly qrCode = inject(QrCodeService);
  private readonly backendSession = inject(BackendSessionService);
  private openEnrollment: { uid: string; session: TotpEnrollmentSession } | null = null;
  private unconfirmedEnrollmentUid: string | null = null;
  private enrollmentInProgressUid: string | null = null;

  markEnrollmentInProgress(uid: string): void {
    this.enrollmentInProgressUid = uid;
  }

  clearEnrollmentInProgress(uid?: string): void {
    if (!uid || this.enrollmentInProgressUid === uid) {
      this.enrollmentInProgressUid = null;
    }
  }

  isEnrollmentHeld(uid: string): boolean {
    return this.enrollmentInProgressUid === uid || this.openEnrollment?.uid === uid;
  }

  async userHasEnrolledTotp(): Promise<boolean> {
    const me = await this.backendSession.fetchMe();
    return Boolean(me?.hasActiveTotpFactor);
  }

  openEnrollmentFor(uid: string): TotpEnrollmentSession | null {
    return reuseOpenEnrollment(this.openEnrollment, uid);
  }

  forgetOpenEnrollment(uid?: string): void {
    if (!uid || this.openEnrollment?.uid === uid) {
      this.openEnrollment = null;
    }
    if (!uid || this.unconfirmedEnrollmentUid === uid) {
      this.unconfirmedEnrollmentUid = null;
    }
    this.clearEnrollmentInProgress(uid);
  }

  rememberOpenEnrollment(uid: string, session: TotpEnrollmentSession): void {
    this.openEnrollment = { uid, session };
  }

  markEnrollmentUnconfirmed(uid: string): void {
    this.unconfirmedEnrollmentUid = uid;
  }

  enrollmentNeedsRecovery(uid: string): boolean {
    return this.unconfirmedEnrollmentUid === uid;
  }

  async beginEnrollment(
    user: Pick<BackendUserRecord, 'uid' | 'email' | 'displayName'>,
    _accountName: string,
    options?: { skipEnrolledCheck?: boolean; replace?: boolean },
  ): Promise<TotpEnrollmentSession> {
    this.markEnrollmentInProgress(user.uid);
    if (!options?.replace) {
      const existing = this.openEnrollmentFor(user.uid);
      if (existing) {
        return existing;
      }
    }
    try {
      const started = await this.backendSession.startTotpEnrollment(Boolean(options?.replace));
      const session: TotpEnrollmentSession = {
        factorId: started.factorId,
        qrCodeUrl: started.qrCodeUrl,
        qrCodeDataUrl: this.qrCode.toDataUrl(started.qrCodeUrl),
        secretKey: started.secretKey,
        accountName: started.accountName,
        issuer: started.issuer,
        enrollmentCompletionDeadline: started.enrollmentCompletionDeadline,
        codeLength: started.codeLength,
        codeIntervalSeconds: started.codeIntervalSeconds,
      };
      this.openEnrollment = { uid: user.uid, session };
      return session;
    } catch (error) {
      throw toTotpMfaError(error);
    }
  }

  async completeEnrollment(
    uid: string,
    session: TotpEnrollmentSession,
    otp: string,
  ): Promise<BackendUserRecord> {
    requireOpenEnrollmentDeadline(session.enrollmentCompletionDeadline);
    const code = requireSixDigitTotpCode(otp);
    try {
      const result = await this.backendSession.confirmTotpEnrollment(session.factorId, code);
      this.forgetOpenEnrollment(uid);
      return result.user;
    } catch (error) {
      throw toTotpMfaError(error);
    }
  }

  async completeChallenge(
    session: TotpChallengeSession,
    otp: string,
  ): Promise<BackendUserRecord> {
    const code = requireSixDigitTotpCode(otp);
    try {
      const result = await this.backendSession.verifyTotpChallenge(session.challengeToken, code);
      return result.user;
    } catch (error) {
      throw toTotpMfaError(error);
    }
  }
}
