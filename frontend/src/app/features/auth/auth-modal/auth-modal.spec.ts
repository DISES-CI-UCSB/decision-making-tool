import { signal } from '@angular/core';
import { type ComponentFixture, TestBed } from '@angular/core/testing';
import { AuthService } from '@core/services/auth.service';
import { environment } from '../../../../environments/environment';
import { FirebaseClientService } from '@core/services/firebase-client.service';
import { ACCOUNT_NOT_ACTIVE_MESSAGE } from './auth-modal';
import { GoogleIdentityService } from '../services/google-identity.service';
import {
  AUTH_ERROR_CODE_EXPIRED,
  AUTH_ERROR_INVALID_VERIFICATION_ID,
  AUTH_ERROR_REQUIRES_RECENT_LOGIN,
  AUTH_ERROR_USER_TOKEN_EXPIRED,
  TOTP_ENROLLMENT_EXPIRED_CODE,
  TOTP_ENROLLMENT_REPLACE_REQUIRED_MESSAGE,
  TOTP_ENROLLMENT_UNCONFIRMED_CODE,
  TOTP_ENROLLMENT_UNCONFIRMED_MESSAGE,
  TOTP_RECENT_LOGIN_FAILED_MESSAGE,
  TOTP_RECENT_LOGIN_MESSAGE,
  TOTP_RESTART_MESSAGE,
  TOTP_RETRY_MESSAGE,
  TOTP_USER_TOKEN_EXPIRED_MESSAGE,
  TotpMfaError,
  TotpMfaService,
} from '../services/totp-mfa.service';
import { AuthModalComponent } from './auth-modal';
import {
  provideTranslateLoader,
  provideTranslateService,
  TranslateNoOpLoader,
  TranslateService,
} from '@ngx-translate/core';
import englishTranslations from '../../../../../public/i18n/en.json';

describe('AuthModalComponent launch authentication', () => {
  const profile = {
    uid: 'google-user',
    idToken: 'token',
    name: 'Google User',
    email: 'google@example.com',
    avatarInitials: 'GU',
    isStub: false,
  };
  const enrollment = {
    qrCodeDataUrl: 'data:image/png;base64,qr',
    secretKey: 'MFASECRETKEY',
    qrCodeUrl: 'otpauth://totp/Eco%20Plan%20Tool',
    accountName: 'google@example.com',
    issuer: 'Eco Plan Tool',
    enrollmentCompletionDeadline: '',
    codeLength: 6,
    codeIntervalSeconds: 30,
    secret: {},
  };
  const challengeSession = {
    email: 'google@example.com',
    hint: { uid: 'totp-1', factorId: 'totp' },
    resolver: {},
  };
  const firebaseUser = {
    uid: 'google-user',
    email: 'google@example.com',
    displayName: 'Google User',
    getIdTokenResult: vi.fn().mockResolvedValue({ signInSecondFactor: null }),
  };
  const authService = {
    refreshCurrentUserTier: vi.fn().mockResolvedValue(undefined),
    logout: vi.fn().mockResolvedValue(undefined),
    mfaEnrollmentRequired$: signal(false),
  };
  const googleIdentity = {
    signIn: vi.fn().mockResolvedValue({ kind: 'completed', profile }),
    profileFromCredential: vi.fn().mockResolvedValue(profile),
  };
  let unconfirmedEnrollmentUid: string | null = null;
  const totpMfa = {
    hasEnrolledTotp: vi.fn().mockReturnValue(false),
    userHasEnrolledTotp: vi.fn(async () => false),
    openEnrollmentFor: vi.fn().mockReturnValue(null),
    forgetOpenEnrollment: vi.fn(),
    rememberOpenEnrollment: vi.fn(),
    markEnrollmentInProgress: vi.fn(),
    clearEnrollmentInProgress: vi.fn(),
    isEnrollmentHeld: vi.fn(() => false),
    markEnrollmentUnconfirmed: vi.fn((uid: string) => {
      unconfirmedEnrollmentUid = uid;
    }),
    enrollmentNeedsRecovery: vi.fn((uid: string) => unconfirmedEnrollmentUid === uid),
    beginEnrollment: vi.fn().mockResolvedValue(enrollment),
    completeEnrollment: vi.fn().mockResolvedValue(undefined),
    completeChallenge: vi.fn(),
  };
  const firebase = {
    currentUser: firebaseUser,
    reauthenticateWithGooglePopup: vi.fn().mockResolvedValue({ user: firebaseUser }),
    ensureSelfUserRecord: vi.fn().mockResolvedValue({
      created: true,
      status: 'active',
      authenticatorSetupRecorded: false,
    }),
    recordAuthenticatorSetup: vi.fn().mockResolvedValue(undefined),
  };

  let fixture: ComponentFixture<AuthModalComponent>;

  beforeEach(async () => {
    vi.clearAllMocks();
    firebase.currentUser = firebaseUser;
    firebaseUser.getIdTokenResult.mockReset();
    firebaseUser.getIdTokenResult.mockResolvedValue({ signInSecondFactor: null });
    googleIdentity.signIn.mockResolvedValue({ kind: 'completed', profile });
    googleIdentity.profileFromCredential.mockResolvedValue(profile);
    totpMfa.hasEnrolledTotp.mockReset();
    totpMfa.hasEnrolledTotp.mockReturnValue(false);
    totpMfa.userHasEnrolledTotp.mockReset();
    totpMfa.userHasEnrolledTotp.mockImplementation(async () => totpMfa.hasEnrolledTotp());
    unconfirmedEnrollmentUid = null;
    totpMfa.openEnrollmentFor.mockReset();
    totpMfa.openEnrollmentFor.mockReturnValue(null);
    totpMfa.forgetOpenEnrollment.mockReset();
    totpMfa.forgetOpenEnrollment.mockImplementation((uid?: string) => {
      if (!uid || unconfirmedEnrollmentUid === uid) {
        unconfirmedEnrollmentUid = null;
      }
    });
    totpMfa.beginEnrollment.mockReset();
    totpMfa.beginEnrollment.mockResolvedValue(enrollment);
    totpMfa.completeEnrollment.mockReset();
    totpMfa.completeEnrollment.mockResolvedValue(undefined);
    totpMfa.completeChallenge.mockReset();
    totpMfa.completeChallenge.mockResolvedValue({ user: firebaseUser });
    authService.refreshCurrentUserTier.mockResolvedValue(undefined);
    authService.logout.mockResolvedValue(undefined);
    authService.mfaEnrollmentRequired$.set(false);
    firebase.reauthenticateWithGooglePopup.mockResolvedValue({ user: firebaseUser });
    firebase.ensureSelfUserRecord.mockResolvedValue({
      created: true,
      status: 'active',
      authenticatorSetupRecorded: false,
    });
    firebase.recordAuthenticatorSetup.mockReset();
    firebase.recordAuthenticatorSetup.mockResolvedValue(undefined);
    await TestBed.configureTestingModule({
      imports: [AuthModalComponent],
      providers: [
        { provide: AuthService, useValue: authService },
        { provide: GoogleIdentityService, useValue: googleIdentity },
        { provide: TotpMfaService, useValue: totpMfa },
        { provide: FirebaseClientService, useValue: firebase },
        provideTranslateService({
          lang: 'en',
          fallbackLang: 'en',
          loader: provideTranslateLoader(TranslateNoOpLoader),
        }),
      ],
    }).compileComponents();
    // UCS-401 translated the dialog; load the real English strings so the assertions see the shipped text.
    TestBed.inject(TranslateService).setTranslation('en', englishTranslations);
    fixture = TestBed.createComponent(AuthModalComponent);
    fixture.detectChanges();
  });

  function element(): HTMLElement {
    return fixture.nativeElement as HTMLElement;
  }

  function click(id: string): void {
    element().querySelector<HTMLButtonElement>(id)?.click();
  }

  async function flush(): Promise<void> {
    await Promise.resolve();
    await Promise.resolve();
    await Promise.resolve();
    await fixture.whenStable();
    fixture.detectChanges();
  }

  async function typeCode(id: string, value: string): Promise<void> {
    const input = element().querySelector<HTMLInputElement>(id);
    expect(input).not.toBeNull();
    input!.value = value;
    input!.dispatchEvent(new Event('input'));
    await flush();
  }

  it('offers Google sign-in without an account-approval request', () => {
    expect(element().querySelector('#auth-modal-entry-google-btn')).not.toBeNull();
    expect(element().querySelector('#auth-modal-entry-request-btn')).toBeNull();
    expect(element().querySelector('#auth-modal-entry-email-btn')).toBeNull();
    expect(element().querySelector('#auth-modal-email-login-form')).toBeNull();
    expect(element().querySelector('#auth-modal-email-request-form')).toBeNull();
    expect(element().querySelector('#auth-modal-entry-req-google')?.textContent).toContain(
      'A Google account is required',
    );
    expect(element().querySelector('#auth-modal-entry-req-authenticator')?.textContent).toContain(
      'creates your account',
    );
    expect(element().querySelector('#auth-modal-entry-req-authenticator')?.textContent).toContain(
      'Then set up an authenticator app',
    );
    expect(
      element().querySelector('#auth-modal-entry-req-authenticator')?.textContent,
    ).not.toContain('Confirm with Google again');
    expect(element().textContent).not.toContain('admin review');
    expect(element().textContent).not.toContain('After approval');
  });

  it('shows a visible error when Google sign-in fails', async () => {
    googleIdentity.signIn.mockRejectedValueOnce(new Error('Google sign-in failed.'));

    click('#auth-modal-entry-google-btn');
    await flush();

    expect(element().querySelector('#auth-modal-entry-error')?.textContent).toContain(
      'Google sign-in failed.',
    );
  });

  it('creates an account and starts authenticator setup after Google sign-in', async () => {
    click('#auth-modal-entry-google-btn');
    await flush();

    expect(firebase.ensureSelfUserRecord).toHaveBeenCalledOnce();
    expect(element().querySelector('#auth-modal-mfa-enroll')).not.toBeNull();
    expect(element().querySelector('#auth-modal-pending-review')).toBeNull();
    expect(totpMfa.beginEnrollment).toHaveBeenCalledOnce();
    expect(authService.refreshCurrentUserTier).not.toHaveBeenCalled();
  });

  it('starts enrollment after a completed Google sign-in without a factor refresh', async () => {
    totpMfa.userHasEnrolledTotp.mockClear();
    totpMfa.userHasEnrolledTotp.mockResolvedValue(false);

    click('#auth-modal-entry-google-btn');
    await flush();

    expect(firebase.reauthenticateWithGooglePopup).not.toHaveBeenCalled();
    expect(totpMfa.userHasEnrolledTotp).not.toHaveBeenCalled();
    expect(firebaseUser.getIdTokenResult).toHaveBeenCalledWith(false);
    expect(totpMfa.markEnrollmentInProgress).toHaveBeenCalledWith('google-user');
    expect(totpMfa.beginEnrollment).toHaveBeenCalledWith(firebaseUser, 'google@example.com', {
      skipEnrolledCheck: true,
    });
    expect(element().querySelector('#auth-modal-mfa-enroll-qr')?.getAttribute('src')).toBe(
      enrollment.qrCodeDataUrl,
    );
    expect(authService.logout).not.toHaveBeenCalled();
  });

  it('reuses an open enrollment without another Google confirmation', async () => {
    fixture.destroy();
    authService.mfaEnrollmentRequired$.set(true);
    totpMfa.openEnrollmentFor.mockReturnValue(enrollment);
    fixture = TestBed.createComponent(AuthModalComponent);
    fixture.detectChanges();
    await flush();

    expect(firebase.reauthenticateWithGooglePopup).not.toHaveBeenCalled();
    expect(totpMfa.beginEnrollment).not.toHaveBeenCalled();
    expect(element().querySelector('#auth-modal-mfa-enroll-qr')?.getAttribute('src')).toBe(
      enrollment.qrCodeDataUrl,
    );
    expect(authService.logout).not.toHaveBeenCalled();
  });

  it('starts authenticator setup from the Google access button without an approval form', async () => {
    click('#auth-modal-entry-google-btn');
    await flush();

    expect(firebase.ensureSelfUserRecord).toHaveBeenCalledOnce();
    expect(element().querySelector('#auth-modal-mfa-enroll')).not.toBeNull();
    expect(element().querySelector('#auth-modal-post-google')).toBeNull();
    expect(element().querySelector('#auth-modal-pending-review')).toBeNull();
    expect(totpMfa.beginEnrollment).toHaveBeenCalledOnce();
  });

  it('starts required enrollment when a request-intent Google user is already active', async () => {
    click('#auth-modal-entry-google-btn');
    await flush();

    expect(element().querySelector('#auth-modal-mfa-enroll')).not.toBeNull();
    expect(element().querySelector('#auth-modal-post-google')).toBeNull();
    expect(totpMfa.beginEnrollment).toHaveBeenCalledWith(firebaseUser, 'google@example.com', {
      skipEnrolledCheck: true,
    });
    expect(authService.refreshCurrentUserTier).not.toHaveBeenCalled();
  });

  it('starts enrollment after a request-intent Google sign-in because MFA would already have been required', async () => {
    const closed = vi.fn();
    fixture.componentInstance.closeRequested.subscribe(closed);

    click('#auth-modal-entry-google-btn');
    await flush();

    expect(element().querySelector('#auth-modal-post-google')).toBeNull();
    expect(totpMfa.userHasEnrolledTotp).not.toHaveBeenCalled();
    expect(totpMfa.beginEnrollment).toHaveBeenCalledOnce();
    expect(authService.refreshCurrentUserTier).not.toHaveBeenCalled();
    expect(closed).not.toHaveBeenCalled();
  });

  it('signs out a denied Google request and returns to entry', async () => {
    firebase.ensureSelfUserRecord.mockResolvedValueOnce({ created: false, status: 'denied' });

    click('#auth-modal-entry-google-btn');
    await flush();

    expect(authService.logout).toHaveBeenCalledOnce();
    expect(element().querySelector('#auth-modal-entry-error')?.textContent).toContain(
      ACCOUNT_NOT_ACTIVE_MESSAGE,
    );
    expect(element().querySelector('#auth-modal-post-google')).toBeNull();
    expect(totpMfa.beginEnrollment).not.toHaveBeenCalled();
  });

  it('shows enrollment QR and manual key for an active user without TOTP', async () => {
    click('#auth-modal-entry-google-btn');
    await flush();

    expect(element().querySelector('#auth-modal-mfa-enroll')).not.toBeNull();
    expect(element().querySelector('#auth-modal-mfa-enroll-qr')?.getAttribute('src')).toBe(
      enrollment.qrCodeDataUrl,
    );
    expect(element().querySelector('#auth-modal-mfa-enroll-secret-value')?.textContent).toContain(
      'MFASECRETKEY',
    );
    expect(element().querySelector('#auth-modal-mfa-enroll-apps')?.textContent).toContain(
      'Duo Mobile',
    );
    expect(element().querySelector('#auth-modal-mfa-enroll-duo-hint')?.textContent).toContain(
      'Third Party',
    );
    expect(element().querySelector('#auth-modal-mfa-enroll-issuer')?.textContent).toContain(
      'Eco Plan Tool',
    );
    expect(totpMfa.beginEnrollment).toHaveBeenCalledWith(firebaseUser, 'google@example.com', {
      skipEnrolledCheck: true,
    });
    expect(authService.refreshCurrentUserTier).not.toHaveBeenCalled();
  });

  it('starts enrollment after completed Google sign-in when a stale local factor list looks enrolled', async () => {
    totpMfa.hasEnrolledTotp.mockReturnValue(true);
    totpMfa.userHasEnrolledTotp.mockResolvedValue(false);
    const closed = vi.fn();
    fixture.componentInstance.closeRequested.subscribe(closed);

    click('#auth-modal-entry-google-btn');
    await flush();

    expect(totpMfa.userHasEnrolledTotp).not.toHaveBeenCalled();
    expect(totpMfa.beginEnrollment).toHaveBeenCalledOnce();
    expect(authService.refreshCurrentUserTier).not.toHaveBeenCalled();
    expect(closed).not.toHaveBeenCalled();
    expect(element().querySelector('#auth-modal-mfa-enroll')).not.toBeNull();
  });

  it('does not treat a first-factor-only session as a returning MFA account', async () => {
    totpMfa.userHasEnrolledTotp.mockResolvedValue(true);
    totpMfa.hasEnrolledTotp.mockReturnValue(true);
    firebaseUser.getIdTokenResult.mockResolvedValue({ signInSecondFactor: null });
    const closed = vi.fn();
    fixture.componentInstance.closeRequested.subscribe(closed);

    click('#auth-modal-entry-google-btn');
    await flush();

    expect(totpMfa.userHasEnrolledTotp).not.toHaveBeenCalled();
    expect(firebaseUser.getIdTokenResult).toHaveBeenCalledWith(false);
    expect(totpMfa.beginEnrollment).toHaveBeenCalledWith(firebaseUser, 'google@example.com', {
      skipEnrolledCheck: true,
    });
    expect(authService.refreshCurrentUserTier).not.toHaveBeenCalled();
    expect(authService.logout).not.toHaveBeenCalled();
    expect(closed).not.toHaveBeenCalled();
    expect(element().querySelector('#auth-modal-mfa-enroll')).not.toBeNull();
  });

  it('finishes a completed Google sign-in that already has a TOTP second-factor claim', async () => {
    totpMfa.userHasEnrolledTotp.mockResolvedValue(true);
    firebaseUser.getIdTokenResult.mockResolvedValue({ signInSecondFactor: 'totp' });
    const closed = vi.fn();
    fixture.componentInstance.closeRequested.subscribe(closed);

    click('#auth-modal-entry-google-btn');
    await flush();

    expect(totpMfa.beginEnrollment).not.toHaveBeenCalled();
    expect(authService.refreshCurrentUserTier).toHaveBeenCalledWith({
      totpEnrollmentConfirmed: true,
    });
    expect(closed).toHaveBeenCalledOnce();
    expect(element().querySelector('#auth-modal-mfa-enroll')).toBeNull();
  });

  it('stays signed in after verified enrollment and closes the modal', async () => {
    const closed = vi.fn();
    fixture.componentInstance.closeRequested.subscribe(closed);

    click('#auth-modal-entry-google-btn');
    await flush();
    await typeCode('#auth-modal-mfa-enroll-code-input', '12-34-56');
    click('#auth-modal-mfa-enroll-submit-btn');
    await flush();

    expect(totpMfa.completeEnrollment).toHaveBeenCalledWith(firebaseUser, enrollment, '123456');
    expect(totpMfa.beginEnrollment).toHaveBeenCalledTimes(1);
    expect(authService.logout).not.toHaveBeenCalled();
    expect(authService.refreshCurrentUserTier).toHaveBeenCalledOnce();
    expect(authService.refreshCurrentUserTier).toHaveBeenCalledWith({
      totpEnrollmentConfirmed: true,
    });
    expect(closed).toHaveBeenCalledOnce();
    expect(element().querySelector('#auth-modal-mfa-enroll')).toBeNull();
  });

  it('keeps an invalid enrollment code visible and retryable', async () => {
    totpMfa.completeEnrollment
      .mockRejectedValueOnce(
        new TotpMfaError('retry', 'auth/invalid-verification-code', TOTP_RETRY_MESSAGE),
      )
      .mockRejectedValueOnce({ code: AUTH_ERROR_CODE_EXPIRED })
      .mockResolvedValueOnce(undefined);

    click('#auth-modal-entry-google-btn');
    await flush();
    await typeCode('#auth-modal-mfa-enroll-code-input', '000000');
    click('#auth-modal-mfa-enroll-submit-btn');
    await flush();

    expect(element().querySelector('#auth-modal-mfa-enroll')).not.toBeNull();
    expect(element().querySelector('#auth-modal-mfa-enroll-error')?.textContent).toContain(
      TOTP_RETRY_MESSAGE,
    );
    expect(element().querySelector('#auth-modal-mfa-enroll-error-code')?.textContent).toContain(
      'auth/invalid-verification-code',
    );
    expect(element().querySelector('#auth-modal-mfa-enroll-error')?.textContent).not.toContain(
      'MFASECRETKEY',
    );
    expect(element().querySelector('#auth-modal-mfa-enroll-replace-btn')).toBeNull();
    expect(element().querySelector('#auth-modal-mfa-enroll-replace-warning')).toBeNull();
    expect(
      element().querySelector<HTMLInputElement>('#auth-modal-mfa-enroll-code-input')?.value,
    ).toBe('');
    expect(authService.logout).not.toHaveBeenCalled();

    await typeCode('#auth-modal-mfa-enroll-code-input', '111111');
    click('#auth-modal-mfa-enroll-submit-btn');
    await flush();

    expect(element().querySelector('#auth-modal-mfa-enroll-error')?.textContent).toContain(
      TOTP_RETRY_MESSAGE,
    );
    expect(element().querySelector('#auth-modal-mfa-enroll-replace-btn')).toBeNull();
    expect(totpMfa.beginEnrollment).toHaveBeenCalledTimes(1);
    expect(authService.logout).not.toHaveBeenCalled();

    await typeCode('#auth-modal-mfa-enroll-code-input', '654321');
    click('#auth-modal-mfa-enroll-submit-btn');
    await flush();

    expect(totpMfa.completeEnrollment).toHaveBeenCalledTimes(3);
    expect(totpMfa.beginEnrollment).toHaveBeenCalledTimes(1);
    expect(authService.refreshCurrentUserTier).toHaveBeenCalledOnce();
    expect(authService.refreshCurrentUserTier).toHaveBeenCalledWith({
      totpEnrollmentConfirmed: true,
    });
    expect(authService.logout).not.toHaveBeenCalled();
    expect(element().querySelector('#auth-modal-mfa-enroll')).toBeNull();
  });

  it('shows a sanitized enrollment support code and hides secret-like codes', async () => {
    totpMfa.completeEnrollment
      .mockRejectedValueOnce(
        new TotpMfaError('retry', 'auth/invalid-verification-code', TOTP_RETRY_MESSAGE),
      )
      .mockRejectedValueOnce(
        new TotpMfaError(
          'retry',
          'sessionInfo=abc secretKey=MFASECRETKEY otp=123456',
          TOTP_RETRY_MESSAGE,
        ),
      );

    click('#auth-modal-entry-google-btn');
    await flush();
    await typeCode('#auth-modal-mfa-enroll-code-input', '000000');
    click('#auth-modal-mfa-enroll-submit-btn');
    await flush();

    const banner = element().querySelector('#auth-modal-mfa-enroll-error');
    expect(banner?.textContent).toContain(TOTP_RETRY_MESSAGE);
    expect(element().querySelector('#auth-modal-mfa-enroll-error-code')?.textContent).toContain(
      'Support code: auth/invalid-verification-code',
    );
    expect(banner?.textContent).not.toContain('sessionInfo');
    expect(banner?.textContent).not.toContain('secretKey');
    expect(banner?.textContent).not.toContain('otp=');

    await typeCode('#auth-modal-mfa-enroll-code-input', '111111');
    click('#auth-modal-mfa-enroll-submit-btn');
    await flush();

    const hidden = element().querySelector('#auth-modal-mfa-enroll-error');
    expect(element().querySelector('#auth-modal-mfa-enroll-error-code')).toBeNull();
    expect(hidden?.textContent).not.toContain('sessionInfo');
    expect(hidden?.textContent).not.toContain('MFASECRETKEY');
    expect(hidden?.textContent).not.toContain('otp=123456');
    expect(element().querySelector('#auth-modal-mfa-enroll')).not.toBeNull();
    expect(authService.logout).not.toHaveBeenCalled();
  });

  it('signs out a denied Google login and shows the existing denial', async () => {
    firebase.ensureSelfUserRecord.mockResolvedValueOnce({ created: false, status: 'denied' });

    click('#auth-modal-entry-google-btn');
    await flush();

    expect(authService.logout).toHaveBeenCalledOnce();
    expect(element().querySelector('#auth-modal-entry-error')?.textContent).toContain(
      ACCOUNT_NOT_ACTIVE_MESSAGE,
    );
    expect(totpMfa.beginEnrollment).not.toHaveBeenCalled();
  });

  it('shows a TOTP challenge, retries an invalid code, then resumes login', async () => {
    googleIdentity.signIn.mockResolvedValueOnce({
      kind: 'totp-assertion-required',
      assertion: challengeSession,
    });
    totpMfa.completeChallenge
      .mockRejectedValueOnce(
        new TotpMfaError('retry', 'auth/invalid-verification-code', TOTP_RETRY_MESSAGE),
      )
      .mockResolvedValueOnce({ user: firebaseUser });

    click('#auth-modal-entry-google-btn');
    await flush();

    expect(element().querySelector('#auth-modal-mfa-challenge')).not.toBeNull();
    expect(element().querySelector('#auth-modal-mfa-challenge-apps')?.textContent).toContain(
      'Third Party',
    );
    expect(element().querySelector('#auth-modal-mfa-challenge-issuer')?.textContent).toContain(
      'Eco Plan Tool',
    );
    expect(element().querySelector('#auth-modal-mfa-challenge-lost')?.textContent).toContain(
      'Contact your administrator',
    );
    expect(element().querySelector('#auth-modal-mfa-challenge-it-email')).toBeNull();
    expect(element().querySelector('#auth-modal-mfa-challenge-replace-btn')).toBeNull();
    expect(element().querySelector('#auth-modal-mfa-enroll')).toBeNull();
    expect(
      element().querySelector<HTMLButtonElement>('#auth-modal-mfa-challenge-submit-btn')?.disabled,
    ).toBe(true);

    await typeCode('#auth-modal-mfa-challenge-code-input', '111111');
    click('#auth-modal-mfa-challenge-submit-btn');
    await flush();

    expect(element().querySelector('#auth-modal-mfa-challenge-error')?.textContent).toContain(
      TOTP_RETRY_MESSAGE,
    );
    expect(element().querySelector('#auth-modal-mfa-challenge')).not.toBeNull();

    await typeCode('#auth-modal-mfa-challenge-code-input', '222222');
    click('#auth-modal-mfa-challenge-submit-btn');
    await flush();

    expect(totpMfa.completeChallenge).toHaveBeenNthCalledWith(1, challengeSession, '111111');
    expect(totpMfa.completeChallenge).toHaveBeenNthCalledWith(2, challengeSession, '222222');
    expect(googleIdentity.profileFromCredential).toHaveBeenCalledWith({ user: firebaseUser });
    expect(element().querySelector('#auth-modal-pending-review')).toBeNull();
    expect(element().querySelector('#auth-modal-mfa-enroll')).toBeNull();
    expect(totpMfa.beginEnrollment).not.toHaveBeenCalled();
    expect(totpMfa.userHasEnrolledTotp).not.toHaveBeenCalled();
    expect(authService.refreshCurrentUserTier).toHaveBeenCalledOnce();
    expect(authService.refreshCurrentUserTier).toHaveBeenCalledWith({
      totpEnrollmentConfirmed: true,
    });
    expect(authService.logout).not.toHaveBeenCalled();
  });

  it('does not open setup again when a challenge user looks unenrolled until factor refresh', async () => {
    googleIdentity.signIn.mockResolvedValueOnce({
      kind: 'totp-assertion-required',
      assertion: challengeSession,
    });
    totpMfa.hasEnrolledTotp.mockReturnValue(false);
    totpMfa.userHasEnrolledTotp.mockResolvedValue(true);
    totpMfa.completeChallenge.mockResolvedValue({ user: firebaseUser });
    const closed = vi.fn();
    fixture.componentInstance.closeRequested.subscribe(closed);

    click('#auth-modal-entry-google-btn');
    await flush();
    expect(element().querySelector('#auth-modal-mfa-challenge')).not.toBeNull();
    expect(element().querySelector('#auth-modal-mfa-enroll')).toBeNull();

    await typeCode('#auth-modal-mfa-challenge-code-input', '654321');
    click('#auth-modal-mfa-challenge-submit-btn');
    await flush();

    expect(totpMfa.completeChallenge).toHaveBeenCalledWith(challengeSession, '654321');
    expect(totpMfa.userHasEnrolledTotp).not.toHaveBeenCalled();
    expect(totpMfa.beginEnrollment).not.toHaveBeenCalled();
    expect(authService.refreshCurrentUserTier).toHaveBeenCalledOnce();
    expect(authService.refreshCurrentUserTier).toHaveBeenCalledWith({
      totpEnrollmentConfirmed: true,
    });
    expect(authService.logout).not.toHaveBeenCalled();
    expect(closed).toHaveBeenCalledOnce();
  });

  it('closes after verified enrollment using the enrollment-confirmed bypass', async () => {
    authService.refreshCurrentUserTier.mockImplementation(
      async (options?: { totpEnrollmentConfirmed?: boolean }) => {
        authService.mfaEnrollmentRequired$.set(!options?.totpEnrollmentConfirmed);
      },
    );
    const closed = vi.fn();
    fixture.componentInstance.closeRequested.subscribe(closed);

    click('#auth-modal-entry-google-btn');
    await flush();
    await typeCode('#auth-modal-mfa-enroll-code-input', '123456');
    click('#auth-modal-mfa-enroll-submit-btn');
    await flush();

    expect(totpMfa.beginEnrollment).toHaveBeenCalledTimes(1);
    expect(authService.refreshCurrentUserTier).toHaveBeenCalledOnce();
    expect(authService.refreshCurrentUserTier).toHaveBeenCalledWith({
      totpEnrollmentConfirmed: true,
    });
    expect(authService.logout).not.toHaveBeenCalled();
    expect(closed).toHaveBeenCalledOnce();
    expect(element().querySelector('#auth-modal-mfa-enroll')).toBeNull();
  });

  it('reuses an expired enrollment after remount until a new QR is created', async () => {
    const expiredEnrollment = {
      ...enrollment,
      enrollmentCompletionDeadline: '2020-01-01T00:00:00.000Z',
    };
    const replacement = {
      ...expiredEnrollment,
      qrCodeDataUrl: 'data:image/png;base64,replacement',
      secretKey: 'REPLACEMENTSECRET',
    };
    totpMfa.beginEnrollment.mockResolvedValue(expiredEnrollment);
    totpMfa.completeEnrollment.mockRejectedValueOnce(
      new TotpMfaError(
        'recover',
        TOTP_ENROLLMENT_EXPIRED_CODE,
        TOTP_ENROLLMENT_REPLACE_REQUIRED_MESSAGE,
      ),
    );

    click('#auth-modal-entry-google-btn');
    await flush();
    const qrSrc = element().querySelector('#auth-modal-mfa-enroll-qr')?.getAttribute('src');
    await typeCode('#auth-modal-mfa-enroll-code-input', '123456');
    click('#auth-modal-mfa-enroll-submit-btn');
    await flush();

    expect(qrSrc).toBe(expiredEnrollment.qrCodeDataUrl);
    expect(totpMfa.beginEnrollment).toHaveBeenCalledTimes(1);
    expect(totpMfa.forgetOpenEnrollment).not.toHaveBeenCalled();
    expect(authService.logout).not.toHaveBeenCalled();

    fixture.destroy();
    authService.mfaEnrollmentRequired$.set(true);
    totpMfa.openEnrollmentFor.mockReturnValue(expiredEnrollment);
    fixture = TestBed.createComponent(AuthModalComponent);
    fixture.detectChanges();
    await flush();

    expect(totpMfa.openEnrollmentFor).toHaveBeenCalledWith(firebaseUser);
    expect(totpMfa.beginEnrollment).toHaveBeenCalledTimes(1);
    expect(totpMfa.forgetOpenEnrollment).not.toHaveBeenCalled();
    expect(authService.logout).not.toHaveBeenCalled();
    expect(element().querySelector('#auth-modal-mfa-enroll-qr')?.getAttribute('src')).toBe(qrSrc);
    expect(element().querySelector('#auth-modal-mfa-enroll-secret-value')?.textContent).toContain(
      'MFASECRETKEY',
    );
    expect(element().querySelector('#auth-modal-mfa-enroll-replace-btn')).not.toBeNull();

    totpMfa.beginEnrollment.mockResolvedValueOnce(replacement);
    click('#auth-modal-mfa-enroll-replace-btn');
    await flush();

    const forgetOrder = totpMfa.forgetOpenEnrollment.mock.invocationCallOrder[0];
    const replacementBeginOrder = totpMfa.beginEnrollment.mock.invocationCallOrder[1];
    expect(forgetOrder).toBeLessThan(replacementBeginOrder);
    expect(totpMfa.forgetOpenEnrollment).toHaveBeenCalledWith('google-user');
    expect(totpMfa.beginEnrollment).toHaveBeenCalledTimes(2);
    expect(element().querySelector('#auth-modal-mfa-enroll-qr')?.getAttribute('src')).toBe(
      replacement.qrCodeDataUrl,
    );
    expect(authService.logout).not.toHaveBeenCalled();
  });

  it('keeps the same enrollment session when the code is not confirmed', async () => {
    totpMfa.completeEnrollment
      .mockRejectedValueOnce({ code: TOTP_ENROLLMENT_UNCONFIRMED_CODE })
      .mockResolvedValueOnce(undefined);

    click('#auth-modal-entry-google-btn');
    await flush();
    const qrSrc = element().querySelector('#auth-modal-mfa-enroll-qr')?.getAttribute('src');
    await typeCode('#auth-modal-mfa-enroll-code-input', '123456');
    click('#auth-modal-mfa-enroll-submit-btn');
    await flush();

    expect(element().querySelector('#auth-modal-mfa-enroll-qr')?.getAttribute('src')).toBe(qrSrc);
    expect(element().querySelector('#auth-modal-mfa-enroll-error')?.textContent).toContain(
      TOTP_ENROLLMENT_UNCONFIRMED_MESSAGE,
    );
    expect(element().querySelector('#auth-modal-mfa-enroll-error-code')?.textContent).toContain(
      'totp/enrollment-unconfirmed',
    );
    expect(
      element().querySelector('#auth-modal-mfa-enroll-replace-warning')?.textContent,
    ).toContain('Duo Mobile');
    expect(element().querySelector('#auth-modal-mfa-enroll-replace-btn')).not.toBeNull();
    expect(totpMfa.beginEnrollment).toHaveBeenCalledTimes(1);
    expect(totpMfa.forgetOpenEnrollment).not.toHaveBeenCalled();
    expect(authService.logout).not.toHaveBeenCalled();
    expect(authService.refreshCurrentUserTier).not.toHaveBeenCalled();

    await typeCode('#auth-modal-mfa-enroll-code-input', '654321');
    click('#auth-modal-mfa-enroll-submit-btn');
    await flush();

    expect(totpMfa.completeEnrollment).toHaveBeenNthCalledWith(
      2,
      firebaseUser,
      enrollment,
      '654321',
    );
    expect(totpMfa.beginEnrollment).toHaveBeenCalledTimes(1);
    expect(authService.logout).not.toHaveBeenCalled();
    expect(authService.refreshCurrentUserTier).toHaveBeenCalledOnce();
    expect(authService.refreshCurrentUserTier).toHaveBeenCalledWith({
      totpEnrollmentConfirmed: true,
    });
    expect(element().querySelector('#auth-modal-mfa-enroll')).toBeNull();
  });

  it('creates a new QR only after the explicit replace action warns about Duo', async () => {
    totpMfa.completeEnrollment.mockRejectedValueOnce({ code: TOTP_ENROLLMENT_UNCONFIRMED_CODE });
    const replacement = {
      ...enrollment,
      qrCodeDataUrl: 'data:image/png;base64,replacement',
      secretKey: 'REPLACEMENTSECRET',
    };

    click('#auth-modal-entry-google-btn');
    await flush();
    await typeCode('#auth-modal-mfa-enroll-code-input', '123456');
    click('#auth-modal-mfa-enroll-submit-btn');
    await flush();

    expect(totpMfa.beginEnrollment).toHaveBeenCalledTimes(1);
    expect(element().querySelector('#auth-modal-mfa-enroll-secret-value')?.textContent).toContain(
      'MFASECRETKEY',
    );
    expect(
      element().querySelector('#auth-modal-mfa-enroll-replace-warning')?.textContent,
    ).toContain('stops the Eco Plan Tool entry already in Duo Mobile from working');

    totpMfa.beginEnrollment.mockResolvedValueOnce(replacement);
    click('#auth-modal-mfa-enroll-replace-btn');
    await flush();

    const forgetOrder = totpMfa.forgetOpenEnrollment.mock.invocationCallOrder[0];
    const replacementBeginOrder = totpMfa.beginEnrollment.mock.invocationCallOrder[1];
    expect(forgetOrder).toBeLessThan(replacementBeginOrder);
    expect(totpMfa.forgetOpenEnrollment).toHaveBeenCalledWith('google-user');
    expect(totpMfa.beginEnrollment).toHaveBeenCalledTimes(2);
    expect(element().querySelector('#auth-modal-mfa-enroll-qr')?.getAttribute('src')).toBe(
      replacement.qrCodeDataUrl,
    );
    expect(element().querySelector('#auth-modal-mfa-enroll-secret-value')?.textContent).toContain(
      'REPLACEMENTSECRET',
    );
    expect(element().querySelector('#auth-modal-mfa-enroll-replace-btn')).toBeNull();
    expect(authService.logout).not.toHaveBeenCalled();
    expect(authService.refreshCurrentUserTier).not.toHaveBeenCalled();
  });

  it('keeps a dead enrollment on the same QR until the user creates a new one', async () => {
    totpMfa.completeEnrollment
      .mockRejectedValueOnce({ code: AUTH_ERROR_INVALID_VERIFICATION_ID })
      .mockRejectedValueOnce(
        new TotpMfaError(
          'recover',
          TOTP_ENROLLMENT_EXPIRED_CODE,
          TOTP_ENROLLMENT_REPLACE_REQUIRED_MESSAGE,
        ),
      )
      .mockRejectedValueOnce(new Error('finalize-failed'));
    const replacement = {
      ...enrollment,
      qrCodeDataUrl: 'data:image/png;base64,replacement',
      secretKey: 'REPLACEMENTSECRET',
    };

    click('#auth-modal-entry-google-btn');
    await flush();
    const qrSrc = element().querySelector('#auth-modal-mfa-enroll-qr')?.getAttribute('src');

    for (const code of ['111111', '222222', '333333']) {
      await typeCode('#auth-modal-mfa-enroll-code-input', code);
      click('#auth-modal-mfa-enroll-submit-btn');
      await flush();

      expect(element().querySelector('#auth-modal-mfa-enroll')).not.toBeNull();
      expect(element().querySelector('#auth-modal-mfa-enroll-qr')?.getAttribute('src')).toBe(qrSrc);
      expect(element().querySelector('#auth-modal-mfa-enroll-secret-value')?.textContent).toContain(
        'MFASECRETKEY',
      );
      expect(element().querySelector('#auth-modal-mfa-enroll-error')?.textContent).toContain(
        TOTP_ENROLLMENT_REPLACE_REQUIRED_MESSAGE,
      );
      expect(
        element().querySelector('#auth-modal-mfa-enroll-replace-warning')?.textContent,
      ).toContain('stops the Eco Plan Tool entry already in Duo Mobile from working');
      expect(element().querySelector('#auth-modal-mfa-enroll-replace-btn')).not.toBeNull();
      expect(element().querySelector('#auth-modal-mfa-enroll-restart-btn')).toBeNull();
      expect(totpMfa.beginEnrollment).toHaveBeenCalledTimes(1);
      expect(totpMfa.forgetOpenEnrollment).not.toHaveBeenCalled();
      expect(authService.logout).not.toHaveBeenCalled();
      expect(authService.refreshCurrentUserTier).not.toHaveBeenCalled();
    }

    totpMfa.beginEnrollment.mockResolvedValueOnce(replacement);
    click('#auth-modal-mfa-enroll-replace-btn');
    await flush();

    expect(totpMfa.forgetOpenEnrollment).toHaveBeenCalledWith('google-user');
    expect(totpMfa.beginEnrollment).toHaveBeenCalledTimes(2);
    expect(element().querySelector('#auth-modal-mfa-enroll-qr')?.getAttribute('src')).toBe(
      replacement.qrCodeDataUrl,
    );
    expect(element().querySelector('#auth-modal-mfa-enroll-secret-value')?.textContent).toContain(
      'REPLACEMENTSECRET',
    );
    expect(authService.logout).not.toHaveBeenCalled();
  });

  it('signs out and shows Google restart when the enrollment token expired', async () => {
    totpMfa.completeEnrollment.mockRejectedValueOnce({ code: AUTH_ERROR_USER_TOKEN_EXPIRED });

    click('#auth-modal-entry-google-btn');
    await flush();
    firebase.reauthenticateWithGooglePopup.mockClear();
    await typeCode('#auth-modal-mfa-enroll-code-input', '123456');
    click('#auth-modal-mfa-enroll-submit-btn');
    await flush();

    expect(element().querySelector('#auth-modal-mfa-enroll-error')?.textContent).toContain(
      TOTP_USER_TOKEN_EXPIRED_MESSAGE,
    );
    expect(element().querySelector('#auth-modal-mfa-enroll-error-code')?.textContent).toContain(
      AUTH_ERROR_USER_TOKEN_EXPIRED,
    );
    expect(element().querySelector('#auth-modal-mfa-enroll-restart-btn')).not.toBeNull();
    expect(element().querySelector('#auth-modal-mfa-enroll-replace-btn')).toBeNull();
    expect(element().querySelector('#auth-modal-mfa-enroll-replace-warning')).toBeNull();
    expect(element().querySelector('#auth-modal-mfa-enroll-qr')).toBeNull();
    expect(
      element().querySelector('#auth-modal-mfa-enroll-secret-value')?.textContent,
    ).not.toContain('MFASECRETKEY');
    expect(totpMfa.forgetOpenEnrollment).toHaveBeenCalledWith('google-user');
    expect(authService.logout).toHaveBeenCalled();
    expect(firebase.reauthenticateWithGooglePopup).not.toHaveBeenCalled();
    expect(totpMfa.beginEnrollment).toHaveBeenCalledTimes(1);
  });

  it('reauthenticates with Google and keeps the same QR when login is no longer recent', async () => {
    totpMfa.completeEnrollment
      .mockRejectedValueOnce({ code: AUTH_ERROR_REQUIRES_RECENT_LOGIN })
      .mockResolvedValueOnce(undefined);

    click('#auth-modal-entry-google-btn');
    await flush();
    firebase.reauthenticateWithGooglePopup.mockClear();
    const qrSrc = element().querySelector('#auth-modal-mfa-enroll-qr')?.getAttribute('src');
    await typeCode('#auth-modal-mfa-enroll-code-input', '123456');
    click('#auth-modal-mfa-enroll-submit-btn');
    await flush();

    expect(firebase.reauthenticateWithGooglePopup).toHaveBeenCalledWith(firebaseUser);
    expect(element().querySelector('#auth-modal-mfa-enroll-qr')?.getAttribute('src')).toBe(qrSrc);
    expect(element().querySelector('#auth-modal-mfa-enroll-error')?.textContent).toContain(
      TOTP_RECENT_LOGIN_MESSAGE,
    );
    expect(totpMfa.beginEnrollment).toHaveBeenCalledTimes(1);
    expect(authService.logout).not.toHaveBeenCalled();

    await typeCode('#auth-modal-mfa-enroll-code-input', '654321');
    click('#auth-modal-mfa-enroll-submit-btn');
    await flush();

    expect(totpMfa.completeEnrollment).toHaveBeenNthCalledWith(
      2,
      firebaseUser,
      enrollment,
      '654321',
    );
    expect(totpMfa.beginEnrollment).toHaveBeenCalledTimes(1);
    expect(firebase.reauthenticateWithGooglePopup).toHaveBeenCalledTimes(1);
    expect(authService.logout).not.toHaveBeenCalled();
    expect(authService.refreshCurrentUserTier).toHaveBeenCalledOnce();
    expect(authService.refreshCurrentUserTier).toHaveBeenCalledWith({
      totpEnrollmentConfirmed: true,
    });
    expect(element().querySelector('#auth-modal-mfa-enroll')).toBeNull();
  });

  it('keeps the same QR when Google reauthentication is cancelled', async () => {
    totpMfa.completeEnrollment.mockRejectedValueOnce({ code: AUTH_ERROR_REQUIRES_RECENT_LOGIN });

    click('#auth-modal-entry-google-btn');
    await flush();
    firebase.reauthenticateWithGooglePopup.mockRejectedValueOnce(new Error('popup-closed'));
    const qrSrc = element().querySelector('#auth-modal-mfa-enroll-qr')?.getAttribute('src');
    await typeCode('#auth-modal-mfa-enroll-code-input', '123456');
    click('#auth-modal-mfa-enroll-submit-btn');
    await flush();

    expect(element().querySelector('#auth-modal-mfa-enroll-qr')?.getAttribute('src')).toBe(qrSrc);
    expect(element().querySelector('#auth-modal-mfa-enroll-error')?.textContent).toContain(
      TOTP_RECENT_LOGIN_FAILED_MESSAGE,
    );
    expect(totpMfa.beginEnrollment).toHaveBeenCalledTimes(1);
    expect(authService.logout).not.toHaveBeenCalled();
    expect(element().querySelector('#auth-modal-mfa-enroll-restart-btn')).toBeNull();
  });

  it('keeps the same QR and secret when enroll fails before it resolves', async () => {
    totpMfa.completeEnrollment
      .mockRejectedValueOnce({ code: AUTH_ERROR_REQUIRES_RECENT_LOGIN })
      .mockRejectedValueOnce({ code: AUTH_ERROR_INVALID_VERIFICATION_ID })
      .mockResolvedValueOnce(undefined);

    click('#auth-modal-entry-google-btn');
    await flush();
    firebase.reauthenticateWithGooglePopup.mockClear();
    const qrSrc = element().querySelector('#auth-modal-mfa-enroll-qr')?.getAttribute('src');

    await typeCode('#auth-modal-mfa-enroll-code-input', '123456');
    click('#auth-modal-mfa-enroll-submit-btn');
    await flush();
    fixture.detectChanges();

    expect(firebase.reauthenticateWithGooglePopup).toHaveBeenCalledTimes(1);
    expect(totpMfa.beginEnrollment).toHaveBeenCalledTimes(1);
    expect(totpMfa.forgetOpenEnrollment).not.toHaveBeenCalled();
    expect(authService.logout).not.toHaveBeenCalled();
    expect(element().querySelector('#auth-modal-mfa-enroll-qr')?.getAttribute('src')).toBe(qrSrc);
    expect(element().querySelector('#auth-modal-mfa-enroll-secret-value')?.textContent).toContain(
      'MFASECRETKEY',
    );
    expect(element().querySelector('#auth-modal-mfa-enroll-replace-btn')).toBeNull();
    expect(element().querySelector('#auth-modal-mfa-enroll-restart-btn')).toBeNull();

    await typeCode('#auth-modal-mfa-enroll-code-input', '000000');
    click('#auth-modal-mfa-enroll-submit-btn');
    await flush();
    fixture.detectChanges();

    expect(totpMfa.beginEnrollment).toHaveBeenCalledTimes(1);
    expect(authService.logout).not.toHaveBeenCalled();
    expect(element().querySelector('#auth-modal-mfa-enroll-qr')?.getAttribute('src')).toBe(qrSrc);
    expect(element().querySelector('#auth-modal-mfa-enroll-secret-value')?.textContent).toContain(
      'MFASECRETKEY',
    );
    expect(element().querySelector('#auth-modal-mfa-enroll-error')?.textContent).toContain(
      TOTP_ENROLLMENT_REPLACE_REQUIRED_MESSAGE,
    );
    expect(
      element().querySelector('#auth-modal-mfa-enroll-replace-warning')?.textContent,
    ).toContain('stops the Eco Plan Tool entry already in Duo Mobile from working');
    expect(element().querySelector('#auth-modal-mfa-enroll-replace-btn')).not.toBeNull();
    expect(element().querySelector('#auth-modal-mfa-enroll-restart-btn')).toBeNull();

    fixture.destroy();
    authService.mfaEnrollmentRequired$.set(true);
    totpMfa.openEnrollmentFor.mockReturnValue(enrollment);
    fixture = TestBed.createComponent(AuthModalComponent);
    fixture.detectChanges();
    await flush();

    expect(totpMfa.beginEnrollment).toHaveBeenCalledTimes(1);
    expect(element().querySelector('#auth-modal-mfa-enroll-qr')?.getAttribute('src')).toBe(qrSrc);
    expect(element().querySelector('#auth-modal-mfa-enroll-secret-value')?.textContent).toContain(
      'MFASECRETKEY',
    );

    authService.mfaEnrollmentRequired$.set(false);
    await typeCode('#auth-modal-mfa-enroll-code-input', '654321');
    click('#auth-modal-mfa-enroll-submit-btn');
    await flush();

    expect(totpMfa.completeEnrollment).toHaveBeenNthCalledWith(
      3,
      firebaseUser,
      enrollment,
      '654321',
    );
    expect(totpMfa.beginEnrollment).toHaveBeenCalledTimes(1);
    expect(authService.logout).not.toHaveBeenCalled();
    expect(authService.refreshCurrentUserTier).toHaveBeenCalledOnce();
    expect(authService.refreshCurrentUserTier).toHaveBeenCalledWith({
      totpEnrollmentConfirmed: true,
    });
    expect(element().querySelector('#auth-modal-mfa-enroll')).toBeNull();
  });

  it('closes into the signed-in state when restored setup finds an authenticator after refresh', async () => {
    fixture.destroy();
    authService.mfaEnrollmentRequired$.set(true);
    totpMfa.hasEnrolledTotp.mockReturnValue(false);
    totpMfa.userHasEnrolledTotp.mockResolvedValue(true);
    authService.refreshCurrentUserTier.mockImplementation(async () => {
      authService.mfaEnrollmentRequired$.set(false);
    });
    const closed = vi.fn();
    fixture = TestBed.createComponent(AuthModalComponent);
    fixture.componentInstance.closeRequested.subscribe(closed);
    fixture.detectChanges();
    await flush();

    expect(totpMfa.beginEnrollment).not.toHaveBeenCalled();
    expect(authService.refreshCurrentUserTier).toHaveBeenCalled();
    expect(authService.logout).not.toHaveBeenCalled();
    expect(closed).toHaveBeenCalled();
  });

  it('closes into the app after a successful challenge instead of opening a SIRAP form', async () => {
    googleIdentity.signIn.mockResolvedValueOnce({
      kind: 'totp-assertion-required',
      assertion: challengeSession,
    });
    totpMfa.userHasEnrolledTotp.mockResolvedValue(true);
    const closed = vi.fn();
    fixture.componentInstance.closeRequested.subscribe(closed);

    click('#auth-modal-entry-google-btn');
    await flush();
    await typeCode('#auth-modal-mfa-challenge-code-input', '333333');
    click('#auth-modal-mfa-challenge-submit-btn');
    await flush();

    expect(element().querySelector('#auth-modal-post-google')).toBeNull();
    expect(totpMfa.beginEnrollment).not.toHaveBeenCalled();
    expect(totpMfa.userHasEnrolledTotp).not.toHaveBeenCalled();
    expect(authService.refreshCurrentUserTier).toHaveBeenCalledWith({
      totpEnrollmentConfirmed: true,
    });
    expect(closed).toHaveBeenCalled();
  });

  it('keeps the account signed in when enrollment is cancelled', async () => {
    const closed = vi.fn();
    fixture.componentInstance.closeRequested.subscribe(closed);

    click('#auth-modal-entry-google-btn');
    await flush();
    click('#auth-modal-mfa-enroll-cancel-btn');
    await flush();

    expect(authService.logout).not.toHaveBeenCalled();
    expect(authService.refreshCurrentUserTier).not.toHaveBeenCalled();
    expect(closed).toHaveBeenCalledOnce();
  });

  describe('email-scanner removal notice', () => {
    function buttonNamed(name: string): HTMLButtonElement | undefined {
      return Array.from(element().querySelectorAll<HTMLButtonElement>('button')).find(
        (button) => button.textContent?.trim() === name,
      );
    }

    it('explains a likely scanner removal before setup when a saved setup time has no authenticator', async () => {
      firebase.ensureSelfUserRecord.mockResolvedValueOnce({
        created: false,
        status: 'active',
        authenticatorSetupRecorded: true,
      });

      click('#auth-modal-entry-google-btn');
      await flush();

      const notice = element().querySelector('#auth-modal-scanner-removal-notice');
      expect(notice).not.toBeNull();
      expect(element().querySelector('#auth-modal-overlay')?.getAttribute('aria-labelledby')).toBe(
        'auth-modal-scanner-removal-notice-title',
      );
      expect(notice?.querySelector('h2')?.textContent?.trim()).toBe(
        'Your authenticator was removed',
      );
      expect(notice?.textContent).toContain('email security');
      const steps = Array.from(notice?.querySelectorAll('li') ?? []).map(
        (item) => item.textContent ?? '',
      );
      expect(steps).toHaveLength(3);
      expect(steps[0]).toContain('Set up your authenticator again');
      expect(steps[1]).toContain(environment.firebase.config.authDomain);
      expect(steps[2]).toContain('DISES administrator');
      expect(element().querySelector('#auth-modal-mfa-enroll')).toBeNull();
      expect(totpMfa.beginEnrollment).not.toHaveBeenCalled();
      expect(authService.logout).not.toHaveBeenCalled();
    });

    it('opens setup with a new QR code when the person chooses to set up again', async () => {
      firebase.ensureSelfUserRecord.mockResolvedValueOnce({
        created: false,
        status: 'active',
        authenticatorSetupRecorded: true,
      });
      click('#auth-modal-entry-google-btn');
      await flush();

      click('#auth-modal-scanner-removal-notice-setup-btn');
      await flush();

      expect(element().querySelector('#auth-modal-scanner-removal-notice')).toBeNull();
      expect(element().querySelector('#auth-modal-mfa-enroll-qr')).not.toBeNull();
      expect(totpMfa.beginEnrollment).toHaveBeenCalledOnce();
      expect(totpMfa.beginEnrollment).toHaveBeenCalledWith(firebaseUser, 'google@example.com', {
        skipEnrolledCheck: true,
      });
    });

    it('goes straight to setup for a returning account that never saved a setup time', async () => {
      firebase.ensureSelfUserRecord.mockResolvedValueOnce({
        created: false,
        status: 'active',
        authenticatorSetupRecorded: false,
      });

      click('#auth-modal-entry-google-btn');
      await flush();

      expect(element().querySelector('#auth-modal-scanner-removal-notice')).toBeNull();
      expect(element().querySelector('#auth-modal-mfa-enroll')).not.toBeNull();
      expect(element().textContent).not.toContain('email security');
    });

    it('keeps the account signed in when the notice is cancelled', async () => {
      const closed = vi.fn();
      fixture.componentInstance.closeRequested.subscribe(closed);
      firebase.ensureSelfUserRecord.mockResolvedValueOnce({
        created: false,
        status: 'active',
        authenticatorSetupRecorded: true,
      });
      click('#auth-modal-entry-google-btn');
      await flush();

      buttonNamed('Cancel')?.click();
      await flush();

      expect(authService.logout).not.toHaveBeenCalled();
      expect(closed).toHaveBeenCalledOnce();
      expect(totpMfa.beginEnrollment).not.toHaveBeenCalled();
    });

    it('saves the setup time once enrollment is confirmed', async () => {
      click('#auth-modal-entry-google-btn');
      await flush();
      await typeCode('#auth-modal-mfa-enroll-code-input', '123456');
      click('#auth-modal-mfa-enroll-submit-btn');
      await flush();

      expect(firebase.recordAuthenticatorSetup).toHaveBeenCalledOnce();
      expect(firebase.recordAuthenticatorSetup).toHaveBeenCalledWith('google-user');
    });

    it('finishes enrollment and closes even when saving the setup time fails', async () => {
      const closed = vi.fn();
      fixture.componentInstance.closeRequested.subscribe(closed);
      firebase.recordAuthenticatorSetup.mockRejectedValueOnce({ code: 'permission-denied' });

      click('#auth-modal-entry-google-btn');
      await flush();
      await typeCode('#auth-modal-mfa-enroll-code-input', '123456');
      click('#auth-modal-mfa-enroll-submit-btn');
      await flush();

      expect(authService.refreshCurrentUserTier).toHaveBeenCalledWith({
        totpEnrollmentConfirmed: true,
      });
      expect(authService.logout).not.toHaveBeenCalled();
      expect(closed).toHaveBeenCalledOnce();
      expect(element().querySelector('#auth-modal-mfa-enroll-error')).toBeNull();
    });

    it('does not save a setup time when the enrollment code is refused', async () => {
      totpMfa.completeEnrollment.mockRejectedValueOnce(
        new TotpMfaError('retry', 'auth/invalid-verification-code', TOTP_RETRY_MESSAGE),
      );

      click('#auth-modal-entry-google-btn');
      await flush();
      await typeCode('#auth-modal-mfa-enroll-code-input', '123456');
      click('#auth-modal-mfa-enroll-submit-btn');
      await flush();

      expect(firebase.recordAuthenticatorSetup).not.toHaveBeenCalled();
      expect(element().querySelector('#auth-modal-mfa-enroll-error')).not.toBeNull();
    });
  });

  it('returns to Google sign-in after a restart error', async () => {
    googleIdentity.signIn.mockResolvedValueOnce({
      kind: 'totp-assertion-required',
      assertion: challengeSession,
    });
    totpMfa.completeChallenge.mockRejectedValueOnce(
      new TotpMfaError('restart', 'auth/invalid-multi-factor-session', TOTP_RESTART_MESSAGE),
    );

    click('#auth-modal-entry-google-btn');
    await flush();
    await typeCode('#auth-modal-mfa-challenge-code-input', '444444');
    click('#auth-modal-mfa-challenge-submit-btn');
    await flush();

    expect(element().querySelector('#auth-modal-mfa-challenge-error')?.textContent).toContain(
      TOTP_RESTART_MESSAGE,
    );
    expect(authService.logout).toHaveBeenCalled();
    expect(element().querySelector('#auth-modal-mfa-challenge')).not.toBeNull();
    click('#auth-modal-mfa-challenge-restart-btn');
    await flush();

    expect(element().querySelector('#auth-modal-entry')).not.toBeNull();
    expect(element().querySelector('#auth-modal-entry-error')?.textContent).toContain(
      TOTP_RESTART_MESSAGE,
    );
  });

  it('resumes a fresh enrollment when opened with enrollment already required', async () => {
    fixture.destroy();
    authService.mfaEnrollmentRequired$.set(true);
    fixture = TestBed.createComponent(AuthModalComponent);
    fixture.detectChanges();
    await Promise.resolve();
    await flush();

    expect(totpMfa.beginEnrollment).toHaveBeenCalledWith(firebaseUser, 'google@example.com', {
      skipEnrolledCheck: true,
    });
    expect(element().querySelector('#auth-modal-mfa-enroll')).not.toBeNull();
    expect(element().querySelector('#auth-modal-mfa-enroll-qr')?.getAttribute('src')).toBe(
      enrollment.qrCodeDataUrl,
    );
    expect(
      element().querySelector<HTMLInputElement>('#auth-modal-mfa-enroll-code-input')?.disabled,
    ).toBe(false);
  });

  it('shows restart UI when restored enrollment cannot begin', async () => {
    fixture.destroy();
    authService.mfaEnrollmentRequired$.set(true);
    totpMfa.beginEnrollment.mockRejectedValueOnce(new Error('secret-failed'));
    fixture = TestBed.createComponent(AuthModalComponent);
    fixture.detectChanges();
    await Promise.resolve();
    await flush();

    expect(element().querySelector('#auth-modal-mfa-enroll')).not.toBeNull();
    expect(element().querySelector('#auth-modal-mfa-enroll-restart-btn')).not.toBeNull();
    expect(element().querySelector('#auth-modal-mfa-enroll-error')?.textContent).toContain(
      TOTP_RESTART_MESSAGE,
    );
    expect(authService.logout).not.toHaveBeenCalled();
  });

  it('keeps the Firebase identity when a restored factor read fails', async () => {
    fixture.destroy();
    authService.mfaEnrollmentRequired$.set(true);
    totpMfa.userHasEnrolledTotp.mockRejectedValueOnce({ code: AUTH_ERROR_USER_TOKEN_EXPIRED });
    fixture = TestBed.createComponent(AuthModalComponent);
    fixture.detectChanges();
    await Promise.resolve();
    await flush();

    expect(totpMfa.beginEnrollment).not.toHaveBeenCalled();
    expect(authService.logout).not.toHaveBeenCalled();
    expect(firebase.currentUser).toEqual(firebaseUser);
    expect(element().querySelector('#auth-modal-mfa-enroll')).not.toBeNull();
    expect(element().querySelector('#auth-modal-mfa-enroll-restart-btn')).not.toBeNull();
    expect(element().querySelector('#auth-modal-mfa-enroll-error')?.textContent).toContain(
      TOTP_USER_TOKEN_EXPIRED_MESSAGE,
    );
    expect(element().querySelector('#auth-modal-mfa-enroll-error-code')?.textContent).toContain(
      AUTH_ERROR_USER_TOKEN_EXPIRED,
    );

    click('#auth-modal-mfa-enroll-restart-btn');
    await flush();

    expect(authService.logout).not.toHaveBeenCalled();
    expect(firebase.currentUser).toEqual(firebaseUser);
    expect(element().querySelector('#auth-modal-entry')).not.toBeNull();
    expect(element().querySelector('#auth-modal-entry-error')?.textContent).toContain(
      TOTP_USER_TOKEN_EXPIRED_MESSAGE,
    );
  });

  it('keeps an expired displayed enrollment in the warned replacement state', async () => {
    totpMfa.completeEnrollment.mockRejectedValueOnce(
      new TotpMfaError('restart', TOTP_ENROLLMENT_EXPIRED_CODE, TOTP_RESTART_MESSAGE),
    );

    click('#auth-modal-entry-google-btn');
    await flush();
    const qrSrc = element().querySelector('#auth-modal-mfa-enroll-qr')?.getAttribute('src');
    await typeCode('#auth-modal-mfa-enroll-code-input', '123456');
    click('#auth-modal-mfa-enroll-submit-btn');
    await flush();

    expect(element().querySelector('#auth-modal-mfa-enroll')).not.toBeNull();
    expect(element().querySelector('#auth-modal-mfa-enroll-qr')?.getAttribute('src')).toBe(qrSrc);
    expect(element().querySelector('#auth-modal-mfa-enroll-secret-value')?.textContent).toContain(
      'MFASECRETKEY',
    );
    expect(element().querySelector('#auth-modal-mfa-enroll-restart-btn')).toBeNull();
    expect(element().querySelector('#auth-modal-mfa-enroll-replace-btn')).not.toBeNull();
    expect(
      element().querySelector('#auth-modal-mfa-enroll-replace-warning')?.textContent,
    ).toContain('stops the Eco Plan Tool entry already in Duo Mobile from working');
    expect(element().querySelector('#auth-modal-mfa-enroll-error')?.textContent).toContain(
      TOTP_ENROLLMENT_REPLACE_REQUIRED_MESSAGE,
    );
    expect(totpMfa.beginEnrollment).toHaveBeenCalledTimes(1);
    expect(authService.logout).not.toHaveBeenCalled();
    expect(authService.refreshCurrentUserTier).not.toHaveBeenCalled();
  });

  it('keeps the account signed in when Escape is pressed during enrollment', async () => {
    const closed = vi.fn();
    fixture.componentInstance.closeRequested.subscribe(closed);

    click('#auth-modal-entry-google-btn');
    await flush();
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    await flush();

    expect(authService.logout).not.toHaveBeenCalled();
    expect(authService.refreshCurrentUserTier).not.toHaveBeenCalled();
    expect(closed).toHaveBeenCalledOnce();
  });

  it('keeps the account signed in when the scrim is clicked during enrollment', async () => {
    const closed = vi.fn();
    fixture.componentInstance.closeRequested.subscribe(closed);

    click('#auth-modal-entry-google-btn');
    await flush();
    element()
      .querySelector('#auth-modal-overlay')
      ?.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }));
    await flush();

    expect(authService.logout).not.toHaveBeenCalled();
    expect(closed).toHaveBeenCalledOnce();
  });

  it('signs out and closes when a TOTP challenge is cancelled', async () => {
    googleIdentity.signIn.mockResolvedValueOnce({
      kind: 'totp-assertion-required',
      assertion: challengeSession,
    });
    const closed = vi.fn();
    fixture.componentInstance.closeRequested.subscribe(closed);

    click('#auth-modal-entry-google-btn');
    await flush();
    click('#auth-modal-mfa-challenge-cancel-btn');
    await flush();

    expect(authService.logout).toHaveBeenCalledOnce();
    expect(element().querySelector('#auth-modal-pending-review')).toBeNull();
    expect(element().querySelector('#auth-modal-post-google')).toBeNull();
    expect(closed).toHaveBeenCalledOnce();
  });

  it('focuses the enrollment code field on enter and after a retryable error', async () => {
    totpMfa.completeEnrollment.mockRejectedValueOnce(
      new TotpMfaError('retry', 'auth/invalid-verification-code', TOTP_RETRY_MESSAGE),
    );

    click('#auth-modal-entry-google-btn');
    await flush();

    expect(document.activeElement?.id).toBe('auth-modal-mfa-enroll-code-input');

    await typeCode('#auth-modal-mfa-enroll-code-input', '000000');
    click('#auth-modal-mfa-enroll-submit-btn');
    await flush();

    expect(element().querySelector('#auth-modal-mfa-enroll-error')).not.toBeNull();
    expect(document.activeElement?.id).toBe('auth-modal-mfa-enroll-code-input');
  });

  it('shows enrollment loading immediately on restore and ignores Escape until setup finishes', async () => {
    let resolveEnrollment: (value: typeof enrollment) => void = () => undefined;
    totpMfa.beginEnrollment.mockReturnValueOnce(
      new Promise((resolve) => {
        resolveEnrollment = resolve;
      }),
    );
    authService.mfaEnrollmentRequired$.set(true);
    fixture.destroy();
    const closed = vi.fn();
    fixture = TestBed.createComponent(AuthModalComponent);
    fixture.componentInstance.closeRequested.subscribe(closed);
    fixture.detectChanges();

    expect(element().querySelector('#auth-modal-mfa-enroll')).not.toBeNull();
    expect(element().querySelector('#auth-modal-mfa-enroll-qr-placeholder')).not.toBeNull();
    expect(element().querySelector('#auth-modal-mfa-enroll-submit-spinner')).not.toBeNull();
    expect(
      element().querySelector<HTMLButtonElement>('#auth-modal-mfa-enroll-cancel-btn')?.disabled,
    ).toBe(true);
    expect(element().querySelector<HTMLButtonElement>('#auth-modal-close-button')?.disabled).toBe(
      true,
    );

    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    fixture.detectChanges();

    expect(closed).not.toHaveBeenCalled();
    expect(authService.logout).not.toHaveBeenCalled();

    resolveEnrollment(enrollment);
    await Promise.resolve();
    await flush();

    expect(element().querySelector('#auth-modal-mfa-enroll-qr')?.getAttribute('src')).toBe(
      enrollment.qrCodeDataUrl,
    );
    expect(
      element().querySelector<HTMLButtonElement>('#auth-modal-mfa-enroll-cancel-btn')?.disabled,
    ).toBe(false);
    expect(element().querySelector<HTMLButtonElement>('#auth-modal-close-button')?.disabled).toBe(
      false,
    );
  });

  it('moves initial focus to Continue with Google', async () => {
    await flush();

    expect(document.activeElement?.id).toBe('auth-modal-entry-google-btn');
  });

  it('closes the entry dialog from the visible close button', () => {
    const closeButton = element().querySelector<HTMLButtonElement>('#auth-modal-close-button');
    const closed = vi.fn();
    fixture.componentInstance.closeRequested.subscribe(closed);

    expect(closeButton?.getAttribute('aria-label')).toBe('Close sign-in dialog');
    expect(closeButton?.disabled).toBe(false);
    closeButton?.click();

    expect(closed).toHaveBeenCalledOnce();
    expect(authService.logout).not.toHaveBeenCalled();
  });

  it('keeps the account signed in when the close button is used during enrollment', async () => {
    const closed = vi.fn();
    fixture.componentInstance.closeRequested.subscribe(closed);

    click('#auth-modal-entry-google-btn');
    await flush();
    click('#auth-modal-close-button');
    await flush();

    expect(authService.logout).not.toHaveBeenCalled();
    expect(closed).toHaveBeenCalledOnce();
  });

  it('signs out and closes when the close button is used during a TOTP challenge', async () => {
    googleIdentity.signIn.mockResolvedValueOnce({
      kind: 'totp-assertion-required',
      assertion: challengeSession,
    });
    const closed = vi.fn();
    fixture.componentInstance.closeRequested.subscribe(closed);

    click('#auth-modal-entry-google-btn');
    await flush();
    click('#auth-modal-close-button');
    await flush();

    expect(authService.logout).toHaveBeenCalledOnce();
    expect(closed).toHaveBeenCalledOnce();
  });

  it('keeps Tab and Shift+Tab inside the dialog', async () => {
    const width = vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(120);
    const height = vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockReturnValue(40);
    fixture.destroy();
    fixture = TestBed.createComponent(AuthModalComponent);
    fixture.detectChanges();
    await flush();

    const overlay = element().querySelector('#auth-modal-overlay');
    const startAnchor = overlay?.previousElementSibling;
    const endAnchor = overlay?.nextElementSibling;
    expect(startAnchor?.classList.contains('cdk-focus-trap-anchor')).toBe(true);
    expect(endAnchor?.classList.contains('cdk-focus-trap-anchor')).toBe(true);

    (endAnchor as HTMLElement).focus();
    expect(document.activeElement?.id).toBe('auth-modal-close-button');

    (startAnchor as HTMLElement).focus();
    expect(document.activeElement?.id).toBe('auth-modal-entry-google-btn');

    width.mockRestore();
    height.mockRestore();
  });

  it('hides background content from assistive tech and restores it on close', async () => {
    const outside = document.createElement('button');
    outside.id = 'auth-modal-spec-outside-control';
    const alreadyHidden = document.createElement('button');
    alreadyHidden.id = 'auth-modal-spec-already-inert';
    alreadyHidden.setAttribute('inert', '');
    document.body.append(outside, alreadyHidden);
    fixture.destroy();
    fixture = TestBed.createComponent(AuthModalComponent);
    fixture.detectChanges();
    await flush();

    const dialog = element().querySelector('#auth-modal-overlay');
    expect(dialog?.hasAttribute('inert')).toBe(false);
    expect(dialog?.getAttribute('aria-hidden')).not.toBe('true');
    expect(outside.hasAttribute('inert')).toBe(true);
    expect(alreadyHidden.getAttribute('data-auth-modal-background-inert')).toBeNull();

    fixture.destroy();

    expect(outside.hasAttribute('inert')).toBe(false);
    expect(alreadyHidden.hasAttribute('inert')).toBe(true);
    outside.remove();
    alreadyHidden.remove();
  });

  it('restores focus to the opener when the dialog closes', async () => {
    const opener = document.createElement('button');
    opener.id = 'auth-modal-spec-opener';
    document.body.appendChild(opener);
    fixture.destroy();
    opener.focus();
    fixture = TestBed.createComponent(AuthModalComponent);
    fixture.detectChanges();
    await flush();

    expect(document.activeElement?.id).toBe('auth-modal-entry-google-btn');

    fixture.destroy();

    expect(document.activeElement).toBe(opener);
    opener.remove();
  });

  it('signs out when Google created a denied account record', async () => {
    firebase.ensureSelfUserRecord.mockResolvedValueOnce({ created: false, status: 'denied' });

    click('#auth-modal-entry-google-btn');
    await flush();

    expect(authService.logout).toHaveBeenCalledOnce();
    expect(element().querySelector('#auth-modal-entry')).not.toBeNull();
    expect(element().querySelector('#auth-modal-post-google')).toBeNull();
    expect(element().querySelector('#auth-modal-entry-error')?.textContent).toContain(
      ACCOUNT_NOT_ACTIVE_MESSAGE,
    );
    expect(totpMfa.beginEnrollment).not.toHaveBeenCalled();
  });
});
