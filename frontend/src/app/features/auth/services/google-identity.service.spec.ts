import { TestBed } from '@angular/core/testing';
import { BackendSessionService } from '@core/services/backend-session.service';
import {
  GIS_SIGN_IN_CANCELLED_MESSAGE,
  GoogleIdentityService,
  isAbandonedGisPrompt,
  settleOnce,
} from './google-identity.service';

describe('GoogleIdentityService', () => {
  it('fails when Google client ID is not configured', async () => {
    TestBed.configureTestingModule({
      providers: [
        { provide: BackendSessionService, useValue: { signInWithGoogleIdToken: vi.fn() } },
      ],
    });

    await expect(TestBed.inject(GoogleIdentityService).signIn()).rejects.toThrow(
      'Google sign-in is not configured',
    );
  });

  it('exchanges Google ID token for TOTP challenge when user already has MFA enrolled', async () => {
    (window as { __dmtTestGoogleIdToken?: string }).__dmtTestGoogleIdToken = undefined;
    const signInWithGoogleIdToken = vi.fn().mockResolvedValue({
      status: 'mfa_required',
      challengeToken: 'chal-1',
      challengeExpiresAt: 9999999,
      factorHint: { factorId: 'f-1', displayName: 'Authenticator app' },
      user: {
        uid: 'u-1',
        email: 'ada@example.com',
        displayName: 'Ada',
        status: 'active',
        role: 'user',
        tier: 2,
        allowedSirapIds: [],
        administeredSirapIds: [],
        mfaEnrolledAt: '2026-12-01T00:00:00Z',
      },
    });

    TestBed.configureTestingModule({
      providers: [{ provide: BackendSessionService, useValue: { signInWithGoogleIdToken } }],
    });

    const service = TestBed.inject(GoogleIdentityService);
    const gisSpy = vi.spyOn(service as unknown as { signInWithGis: () => Promise<unknown> }, 'signInWithGis')
      .mockResolvedValue({
        idToken: 'google-jwt',
        name: 'Ada',
        email: 'ada@example.com',
        avatarInitials: 'AD',
        isStub: false,
      });

    await expect(service.signIn()).resolves.toEqual({
      kind: 'totp-assertion-required',
      assertion: {
        challengeToken: 'chal-1',
        factorId: 'f-1',
        email: 'ada@example.com',
        hintDisplayName: 'Authenticator app',
      },
    });
    expect(signInWithGoogleIdToken).toHaveBeenCalledWith('google-jwt');
    gisSpy.mockRestore();
  });

  it('detects abandoned GIS prompts and settles promises once', () => {
    expect(GIS_SIGN_IN_CANCELLED_MESSAGE).toContain('Google sign-in');
    expect(isAbandonedGisPrompt({ isNotDisplayed: () => true })).toBe(true);
    expect(isAbandonedGisPrompt({ isSkippedMoment: () => true })).toBe(true);
    expect(
      isAbandonedGisPrompt({
        isDismissedMoment: () => true,
        getDismissedReason: () => 'credential_returned',
      }),
    ).toBe(false);

    const resolve = vi.fn();
    const reject = vi.fn();
    const settled = settleOnce(resolve, reject);
    settled.resolve('ok');
    settled.reject(new Error('late'));
    expect(resolve).toHaveBeenCalledWith('ok');
    expect(reject).not.toHaveBeenCalled();
  });
});
