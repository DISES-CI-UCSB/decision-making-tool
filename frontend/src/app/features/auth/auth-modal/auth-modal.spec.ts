import { signal } from '@angular/core';
import { type ComponentFixture, TestBed } from '@angular/core/testing';
import {
  provideTranslateLoader,
  provideTranslateService,
  TranslateNoOpLoader,
} from '@ngx-translate/core';
import { AuthService } from '@core/services/auth.service';
import {
  BackendApiError,
  BackendSessionService,
  type BackendUserRecord,
} from '@core/services/backend-session.service';
import { AuthModalComponent } from './auth-modal';
import { GoogleIdentityService } from '../services/google-identity.service';
import {
  AUTH_ERROR_INVALID_OTP,
  TOTP_ENROLLMENT_UNCONFIRMED_CODE,
  TOTP_ENROLLMENT_UNCONFIRMED_MESSAGE,
  TOTP_RETRY_MESSAGE,
  TotpMfaError,
  TotpMfaService,
  totpMessageKey,
} from '../services/totp-mfa.service';

describe('AuthModalComponent', () => {
  const user: BackendUserRecord = {
    uid: 'google-user',
    email: 'google@example.com',
    displayName: 'Google User',
    status: 'active',
    role: 'user',
    tier: 2,
    allowedSirapIds: [],
    administeredSirapIds: [],
    mfaEnrolledAt: null,
  };
  const profile = {
    uid: 'google-user',
    idToken: 'token',
    name: 'Google User',
    email: 'google@example.com',
    avatarInitials: 'GU',
    isStub: false,
  };
  const enrollment = {
    factorId: 'factor-1',
    qrCodeDataUrl: 'data:image/png;base64,qr',
    secretKey: 'MFASECRETKEY',
    qrCodeUrl: 'otpauth://totp/Eco%20Plan%20Tool',
    accountName: 'google@example.com',
    issuer: 'Eco Plan Tool',
    enrollmentCompletionDeadline: '2099-01-01T00:00:00Z',
    codeLength: 6,
    codeIntervalSeconds: 30,
  };
  const challengeSession = {
    challengeToken: 'chal-1',
    factorId: 'factor-1',
    email: 'google@example.com',
    hintDisplayName: 'Authenticator app',
  };

  let authService: {
    refreshCurrentUserTier: ReturnType<typeof vi.fn>;
    logout: ReturnType<typeof vi.fn>;
    mfaEnrollmentRequired$: ReturnType<typeof signal<boolean>>;
  };
  let backendSession: {
    currentUser: BackendUserRecord | null;
    totpVerified$: ReturnType<typeof signal<boolean>>;
  };
  let googleIdentity: {
    signIn: ReturnType<typeof vi.fn>;
    renderButton: ReturnType<typeof vi.fn>;
    profileFromBackendUser: ReturnType<typeof vi.fn>;
  };
  let totpMfa: {
    userHasEnrolledTotp: ReturnType<typeof vi.fn>;
    openEnrollmentFor: ReturnType<typeof vi.fn>;
    forgetOpenEnrollment: ReturnType<typeof vi.fn>;
    rememberOpenEnrollment: ReturnType<typeof vi.fn>;
    markEnrollmentInProgress: ReturnType<typeof vi.fn>;
    clearEnrollmentInProgress: ReturnType<typeof vi.fn>;
    isEnrollmentHeld: ReturnType<typeof vi.fn>;
    markEnrollmentUnconfirmed: ReturnType<typeof vi.fn>;
    enrollmentNeedsRecovery: ReturnType<typeof vi.fn>;
    beginEnrollment: ReturnType<typeof vi.fn>;
    completeEnrollment: ReturnType<typeof vi.fn>;
    completeChallenge: ReturnType<typeof vi.fn>;
  };
  let fixture: ComponentFixture<AuthModalComponent>;

  beforeEach(async () => {
    authService = {
      refreshCurrentUserTier: vi.fn().mockResolvedValue(undefined),
      logout: vi.fn().mockResolvedValue(undefined),
      mfaEnrollmentRequired$: signal(false),
    };
    backendSession = {
      currentUser: { ...user },
      totpVerified$: signal(false),
    };
    googleIdentity = {
      signIn: vi.fn().mockResolvedValue({
        kind: 'completed',
        profile,
        authenticatorSetupRecorded: false,
      }),
      renderButton: vi.fn().mockResolvedValue(undefined),
      profileFromBackendUser: vi.fn().mockReturnValue(profile),
    };
    let unconfirmedUid: string | null = null;
    totpMfa = {
      userHasEnrolledTotp: vi.fn().mockResolvedValue(false),
      openEnrollmentFor: vi.fn().mockReturnValue(null),
      forgetOpenEnrollment: vi.fn(),
      rememberOpenEnrollment: vi.fn(),
      markEnrollmentInProgress: vi.fn(),
      clearEnrollmentInProgress: vi.fn(),
      isEnrollmentHeld: vi.fn(() => false),
      markEnrollmentUnconfirmed: vi.fn((uid: string) => {
        unconfirmedUid = uid;
      }),
      enrollmentNeedsRecovery: vi.fn((uid: string) => unconfirmedUid === uid),
      beginEnrollment: vi.fn().mockResolvedValue(enrollment),
      completeEnrollment: vi.fn().mockResolvedValue(user),
      completeChallenge: vi.fn().mockResolvedValue(user),
    };

    await TestBed.configureTestingModule({
      imports: [AuthModalComponent],
      providers: [
        { provide: AuthService, useValue: authService },
        { provide: BackendSessionService, useValue: backendSession },
        { provide: GoogleIdentityService, useValue: googleIdentity },
        { provide: TotpMfaService, useValue: totpMfa },
        provideTranslateService({
          lang: 'en',
          fallbackLang: 'en',
          loader: provideTranslateLoader(TranslateNoOpLoader),
        }),
      ],
    }).compileComponents();

    fixture = TestBed.createComponent(AuthModalComponent);
    fixture.detectChanges();
  });

  it('renders Google\'s button in the dialog and signs in with its credential', async () => {
    await fixture.whenStable();
    fixture.detectChanges();
    const host = fixture.nativeElement.querySelector('#auth-modal-entry-google-button-container');
    expect(host).not.toBeNull();
    expect(googleIdentity.renderButton).toHaveBeenCalledOnce();
    expect(googleIdentity.renderButton.mock.calls[0][0]).toBe(host);
    expect(googleIdentity.renderButton.mock.calls[0][1]).toMatchObject({ locale: 'en' });

    const onCredential = googleIdentity.renderButton.mock.calls[0][2] as (c: string) => void;
    onCredential('jwt-from-button');
    await fixture.whenStable();
    expect(googleIdentity.signIn).toHaveBeenCalledWith('jwt-from-button');
    expect((fixture.componentInstance as unknown as { state: () => string }).state()).toBe(
      'mfaEnroll',
    );
  });

  it('shows the error state, not a spinner, when the Google button cannot load', async () => {
    googleIdentity.renderButton.mockRejectedValue(new Error('timeout'));
    fixture = TestBed.createComponent(AuthModalComponent);
    fixture.detectChanges();
    const el = fixture.nativeElement as HTMLElement;
    await vi.waitFor(() => {
      fixture.detectChanges();
      expect(el.querySelector('#auth-modal-entry-error')).not.toBeNull();
    });
    expect(el.querySelector('#auth-modal-entry-error')?.textContent).toContain(
      'auth.modal.errors.googleButtonUnavailable',
    );
    expect(el.querySelector('#auth-modal-entry-google-spinner')).toBeNull();
  });

  it('starts TOTP enrollment after first Google sign-in and closes once verified', async () => {
    const comp = fixture.componentInstance as unknown as {
      chooseGoogleFromEntry: () => Promise<void>;
      updateTotpCode: (v: string) => void;
      submitTotpEnrollment: () => Promise<void>;
      state: () => string;
    };
    const closed = vi.fn();
    fixture.componentInstance.closeRequested.subscribe(closed);

    await comp.chooseGoogleFromEntry();
    expect(comp.state()).toBe('mfaEnroll');
    expect(totpMfa.beginEnrollment).toHaveBeenCalled();

    comp.updateTotpCode('123456');
    await comp.submitTotpEnrollment();

    expect(totpMfa.completeEnrollment).toHaveBeenCalledWith('google-user', enrollment, '123456');
    expect(authService.refreshCurrentUserTier).toHaveBeenCalledOnce();
    expect(closed).toHaveBeenCalledOnce();
  });

  it('shows scanner removal notice when authenticator setup was previously recorded', async () => {
    googleIdentity.signIn.mockResolvedValue({
      kind: 'completed',
      profile,
      authenticatorSetupRecorded: true,
    });
    const comp = fixture.componentInstance as unknown as {
      chooseGoogleFromEntry: () => Promise<void>;
      setUpAgainAfterScannerNotice: () => Promise<void>;
      state: () => string;
    };

    await comp.chooseGoogleFromEntry();
    expect(comp.state()).toBe('scannerRemovalNotice');

    await comp.setUpAgainAfterScannerNotice();
    expect(comp.state()).toBe('mfaEnroll');
  });

  it('prompts for TOTP challenge when user already has an authenticator', async () => {
    googleIdentity.signIn.mockResolvedValue({
      kind: 'totp-assertion-required',
      assertion: challengeSession,
    });
    const comp = fixture.componentInstance as unknown as {
      chooseGoogleFromEntry: () => Promise<void>;
      updateTotpCode: (v: string) => void;
      submitTotpChallenge: () => Promise<void>;
      state: () => string;
      totpError: () => string | null;
    };

    await comp.chooseGoogleFromEntry();
    expect(comp.state()).toBe('mfaChallenge');

    totpMfa.completeChallenge.mockRejectedValueOnce(
      new TotpMfaError('retry', AUTH_ERROR_INVALID_OTP, TOTP_RETRY_MESSAGE),
    );
    comp.updateTotpCode('000000');
    await comp.submitTotpChallenge();
    expect(comp.totpError()).toBe(totpMessageKey(TOTP_RETRY_MESSAGE));

    comp.updateTotpCode('654321');
    await comp.submitTotpChallenge();
    expect(totpMfa.completeChallenge).toHaveBeenCalledWith(challengeSession, '654321');
  });

  it('logs out denied accounts on Google sign-in', async () => {
    backendSession.currentUser = { ...user, status: 'denied' };
    const comp = fixture.componentInstance as unknown as {
      chooseGoogleFromEntry: () => Promise<void>;
      loginError: () => string | null;
      state: () => string;
    };

    await comp.chooseGoogleFromEntry();
    expect(authService.logout).toHaveBeenCalledOnce();
    expect(comp.loginError()).toBe('auth.modal.errors.accountNotActive');
    expect(comp.state()).toBe('entry');
  });

  it.each(['auth_not_configured', 'database_not_configured', 'database_unavailable'])(
    'says sign-in is not available yet when the backend answers %s',
    async (code) => {
      googleIdentity.signIn.mockRejectedValueOnce(new BackendApiError(503, code, 'Not set up.'));
      const comp = fixture.componentInstance as unknown as {
        chooseGoogleFromEntry: () => Promise<void>;
        loginError: () => string | null;
        loginSupportCode: () => string | null;
      };

      await comp.chooseGoogleFromEntry();
      expect(comp.loginError()).toBe('auth.modal.errors.signInNotAvailable');
      expect(comp.loginSupportCode()).toBeNull();
    },
  );

  it('holds enrollment for recovery when confirmation remains unconfirmed', async () => {
    const comp = fixture.componentInstance as unknown as {
      chooseGoogleFromEntry: () => Promise<void>;
      updateTotpCode: (v: string) => void;
      submitTotpEnrollment: () => Promise<void>;
      totpErrorKind: () => string | null;
      totpError: () => string | null;
    };

    await comp.chooseGoogleFromEntry();
    authService.mfaEnrollmentRequired$.set(true);
    comp.updateTotpCode('123456');
    await comp.submitTotpEnrollment();

    expect(comp.totpErrorKind()).toBe('recover');
    expect(comp.totpError()).toBe(totpMessageKey(TOTP_ENROLLMENT_UNCONFIRMED_MESSAGE));
    expect(totpMfa.markEnrollmentUnconfirmed).toHaveBeenCalledWith('google-user');
    expect(TOTP_ENROLLMENT_UNCONFIRMED_CODE).toBeTruthy();
  });
});
