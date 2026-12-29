import { TestBed } from '@angular/core/testing';
import { BackendApiError, BackendSessionService } from '@core/services/backend-session.service';
import { QrCodeService } from './qr-code.service';
import {
  AUTH_ERROR_CODE_EXPIRED,
  AUTH_ERROR_INVALID_OTP,
  AUTH_ERROR_USER_TOKEN_EXPIRED,
  TOTP_ENROLLMENT_EXPIRED_CODE,
  TOTP_ENROLLMENT_REPLACE_REQUIRED_MESSAGE,
  TOTP_ENROLLMENT_UNCONFIRMED_CODE,
  TOTP_ENROLLMENT_UNCONFIRMED_MESSAGE,
  TOTP_FORMAT_MESSAGE,
  TOTP_INVALID_FORMAT_CODE,
  TOTP_ISSUER,
  TOTP_RESTART_MESSAGE,
  TOTP_RETRY_MESSAGE,
  TOTP_USER_TOKEN_EXPIRED_MESSAGE,
  TotpMfaError,
  TotpMfaService,
  buildTotpOtpauthUri,
  classifyTotpErrorCode,
  isSixDigitTotpCode,
  normalizeTotpCode,
  requireOpenEnrollmentDeadline,
  requireSixDigitTotpCode,
  reuseOpenEnrollment,
  toTotpMfaError,
  TOTP_TOO_MANY_CODES_MESSAGE,
  totpAccountLabel,
  totpMessageKey,
  totpSupportCode,
} from './totp-mfa.service';

describe('TOTP MFA guards', () => {
  it('normalizes spaced six-digit codes and rejects other input', () => {
    expect(normalizeTotpCode(' 12 34 56 ')).toBe('123456');
    expect(isSixDigitTotpCode('12 34 56')).toBe(true);
    expect(isSixDigitTotpCode('12345')).toBe(false);
    expect(requireSixDigitTotpCode('98 7654')).toBe('987654');
    expect(() => requireSixDigitTotpCode('abc')).toThrow(TotpMfaError);
    try {
      requireSixDigitTotpCode('12');
    } catch (error) {
      expect(error).toMatchObject({
        kind: 'retry',
        code: TOTP_INVALID_FORMAT_CODE,
        message: TOTP_FORMAT_MESSAGE,
      });
    }
  });

  it('builds Duo-compatible otpauth URIs', () => {
    expect(totpAccountLabel('ada@example.com')).toBe('Eco Plan Tool (ada@example.com)');
    const uri = buildTotpOtpauthUri({
      issuer: TOTP_ISSUER,
      accountName: 'ada@example.com',
      secretKey: 'JBSWY3DPEHPK3PXP',
      algorithm: 'SHA1',
      digits: 6,
      periodSeconds: 30,
    });
    expect(uri).toContain('otpauth://totp/Eco%20Plan%20Tool%20(ada%40example.com)');
    expect(uri).toContain('secret=JBSWY3DPEHPK3PXP');
  });

  it('classifies retry, recover, and restart TOTP error codes', () => {
    expect(classifyTotpErrorCode(AUTH_ERROR_INVALID_OTP)).toBe('retry');
    expect(classifyTotpErrorCode(AUTH_ERROR_CODE_EXPIRED)).toBe('retry');
    expect(classifyTotpErrorCode(TOTP_ENROLLMENT_EXPIRED_CODE)).toBe('recover');
    expect(classifyTotpErrorCode(TOTP_ENROLLMENT_UNCONFIRMED_CODE)).toBe('recover');
    expect(classifyTotpErrorCode(AUTH_ERROR_USER_TOKEN_EXPIRED)).toBe('restart');
    expect(totpSupportCode('auth/invalid-verification-code')).toBe('auth/invalid-verification-code');
    expect(totpSupportCode('bad secret')).toBeNull();
    expect(toTotpMfaError(new BackendApiError(400, AUTH_ERROR_INVALID_OTP, TOTP_RETRY_MESSAGE)).kind).toBe('retry');
    const locked = toTotpMfaError(
      new BackendApiError(429, 'auth/too-many-requests', TOTP_TOO_MANY_CODES_MESSAGE),
    );
    expect(locked.kind).toBe('retry');
    expect(totpMessageKey(locked.message)).toBe('auth.modal.totpErrors.tooManyCodes');
    expect(TOTP_USER_TOKEN_EXPIRED_MESSAGE).toBeTruthy();
    expect(TOTP_RESTART_MESSAGE).toBeTruthy();
    expect(TOTP_ENROLLMENT_UNCONFIRMED_MESSAGE).toBeTruthy();
  });

  it('rejects expired enrollment deadlines and caches per-uid open enrollment', () => {
    expect(() =>
      requireOpenEnrollmentDeadline('2026-12-01T00:00:00Z', Date.parse('2026-12-01T00:00:01Z')),
    ).toThrowError(TOTP_ENROLLMENT_REPLACE_REQUIRED_MESSAGE);
    const cached = { uid: 'u-1', session: { factorId: 'f-1' } };
    expect(reuseOpenEnrollment(cached, 'u-1')).toEqual({ factorId: 'f-1' });
    expect(reuseOpenEnrollment(cached, 'u-2')).toBeNull();
  });
});

describe('TotpMfaService backend integration', () => {
  const backendSession = {
    startTotpEnrollment: vi.fn(),
    confirmTotpEnrollment: vi.fn(),
    verifyTotpChallenge: vi.fn(),
    fetchMe: vi.fn(),
  };
  const qrCode = {
    toDataUrl: vi.fn(() => 'data:image/png;base64,fakeqr'),
  };

  beforeEach(() => {
    vi.clearAllMocks();
    TestBed.configureTestingModule({
      providers: [
        { provide: BackendSessionService, useValue: backendSession },
        { provide: QrCodeService, useValue: qrCode },
      ],
    });
  });

  it('starts and reuses open enrollment, then clears cache upon confirmation', async () => {
    backendSession.startTotpEnrollment.mockResolvedValue({
      factorId: 'factor-1',
      qrCodeUrl: 'otpauth://totp/Eco%20Plan%20Tool?secret=ABCD',
      secretKey: 'ABCD',
      accountName: 'user@example.com',
      issuer: TOTP_ISSUER,
      enrollmentCompletionDeadline: '2099-01-01T00:00:00Z',
      codeLength: 6,
      codeIntervalSeconds: 30,
    });
    backendSession.confirmTotpEnrollment.mockResolvedValue({
      status: 'authenticated',
      accessToken: 'jwt',
      expiresAt: 9999999999,
      refreshToken: 'ref',
      user: { uid: 'u-1', email: 'user@example.com', displayName: 'User' },
    });

    const service = TestBed.inject(TotpMfaService);
    const user = { uid: 'u-1', email: 'user@example.com', displayName: 'User' };
    const session1 = await service.beginEnrollment(user, 'user@example.com');
    const session2 = await service.beginEnrollment(user, 'user@example.com');
    expect(session1).toBe(session2);
    expect(backendSession.startTotpEnrollment).toHaveBeenCalledOnce();
    expect(session1.qrCodeDataUrl).toBe('data:image/png;base64,fakeqr');

    await service.completeEnrollment('u-1', session1, '123456');
    expect(backendSession.confirmTotpEnrollment).toHaveBeenCalledWith('factor-1', '123456');
    expect(service.openEnrollmentFor('u-1')).toBeNull();
  });

  it('verifies TOTP challenge against backend', async () => {
    backendSession.verifyTotpChallenge.mockResolvedValue({
      status: 'authenticated',
      accessToken: 'jwt',
      expiresAt: 9999999999,
      refreshToken: 'ref',
      user: { uid: 'u-1', email: 'user@example.com', displayName: 'User' },
    });

    const service = TestBed.inject(TotpMfaService);
    await service.completeChallenge(
      { challengeToken: 'chal-1', factorId: 'factor-1', email: 'user@example.com' },
      '654321',
    );
    expect(backendSession.verifyTotpChallenge).toHaveBeenCalledWith('chal-1', '654321');
  });
});
