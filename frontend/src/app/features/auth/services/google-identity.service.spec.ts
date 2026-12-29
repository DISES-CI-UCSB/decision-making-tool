import { TestBed } from '@angular/core/testing';
import { BackendSessionService } from '@core/services/backend-session.service';
import { environment } from '../../../../environments/environment';
import {
  GIS_BUTTON_RENDER_TIMEOUT_MS,
  GIS_BUTTON_UNAVAILABLE_MESSAGE,
  GIS_SIGN_IN_CANCELLED_MESSAGE,
  GoogleIdentityService,
  settleOnce,
} from './google-identity.service';

describe('GoogleIdentityService', () => {
  const buttonOptions = { locale: 'es', width: 320 };

  function stubGoogle(overrides?: { renderButton?: (el: HTMLElement) => void }) {
    let callback: ((r: { credential: string }) => void) | undefined;
    const initialize = vi.fn((config: { callback: (r: { credential: string }) => void }) => {
      callback = config.callback;
    });
    const renderButton = vi.fn(
      overrides?.renderButton ??
        ((el: HTMLElement) => {
          el.appendChild(document.createElement('iframe'));
        }),
    );
    (window as unknown as { google: unknown }).google = { accounts: { id: { initialize, renderButton } } };
    document.head.appendChild(Object.assign(document.createElement('script'), { id: 'google-accounts-id' }));
    return { initialize, renderButton, fire: (credential: string) => callback?.({ credential }) };
  }

  // The committed environments leave googleClientId empty; each deployment supplies its own.
  const testEnvironment = environment as { googleClientId: string };
  const committedClientId = testEnvironment.googleClientId;

  beforeEach(() => {
    testEnvironment.googleClientId = 'test-client-id';
  });

  afterEach(() => {
    testEnvironment.googleClientId = committedClientId;
    delete (window as { google?: unknown }).google;
    document.getElementById('google-accounts-id')?.remove();
    vi.useRealTimers();
  });

  it('renders the Google button with the configured client id and locale', async () => {
    TestBed.configureTestingModule({
      providers: [
        { provide: BackendSessionService, useValue: { signInWithGoogleIdToken: vi.fn() } },
      ],
    });
    const gis = stubGoogle();
    const host = document.createElement('div');
    const onCredential = vi.fn();

    await TestBed.inject(GoogleIdentityService).renderButton(host, buttonOptions, onCredential);

    expect(gis.initialize.mock.calls[0][0]).toMatchObject({ client_id: 'test-client-id' });
    expect(gis.renderButton).toHaveBeenCalledWith(
      host,
      expect.objectContaining({ type: 'standard', text: 'continue_with', locale: 'es', width: 320 }),
    );
    gis.fire('jwt-1');
    expect(onCredential).toHaveBeenCalledWith('jwt-1');
  });

  it('rejects instead of hanging when the button never renders', async () => {
    vi.useFakeTimers();
    TestBed.configureTestingModule({
      providers: [
        { provide: BackendSessionService, useValue: { signInWithGoogleIdToken: vi.fn() } },
      ],
    });
    stubGoogle({ renderButton: () => undefined });
    const result = TestBed.inject(GoogleIdentityService).renderButton(
      document.createElement('div'),
      buttonOptions,
      vi.fn(),
    );
    const assertion = expect(result).rejects.toThrow(GIS_BUTTON_UNAVAILABLE_MESSAGE);
    await vi.advanceTimersByTimeAsync(GIS_BUTTON_RENDER_TIMEOUT_MS + 1);
    await assertion;
  });

  it('rejects when the Google script fails to load', async () => {
    TestBed.configureTestingModule({
      providers: [
        { provide: BackendSessionService, useValue: { signInWithGoogleIdToken: vi.fn() } },
      ],
    });
    const append = vi.spyOn(document.head, 'appendChild').mockImplementation((node) => {
      queueMicrotask(() => (node as HTMLScriptElement).onerror?.(new Event('error')));
      return node;
    });
    await expect(
      TestBed.inject(GoogleIdentityService).renderButton(
        document.createElement('div'),
        buttonOptions,
        vi.fn(),
      ),
    ).rejects.toThrow('Failed to load Google Identity Services.');
    append.mockRestore();
  });

  it('refuses to sign in without a credential', async () => {
    TestBed.configureTestingModule({
      providers: [
        { provide: BackendSessionService, useValue: { signInWithGoogleIdToken: vi.fn() } },
      ],
    });
    await expect(TestBed.inject(GoogleIdentityService).signIn()).rejects.toThrow(
      GIS_SIGN_IN_CANCELLED_MESSAGE,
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
    const payload = btoa(JSON.stringify({ name: 'Ada', email: 'ada@example.com' }));
    const credential = `h.${payload}.s`;

    await expect(service.signIn(credential)).resolves.toEqual({
      kind: 'totp-assertion-required',
      assertion: {
        challengeToken: 'chal-1',
        factorId: 'f-1',
        email: 'ada@example.com',
        hintDisplayName: 'Authenticator app',
      },
    });
    expect(signInWithGoogleIdToken).toHaveBeenCalledWith(credential);
  });

  it('settles promises once', () => {

    const resolve = vi.fn();
    const reject = vi.fn();
    const settled = settleOnce(resolve, reject);
    settled.resolve('ok');
    settled.reject(new Error('late'));
    expect(resolve).toHaveBeenCalledWith('ok');
    expect(reject).not.toHaveBeenCalled();
  });
});
