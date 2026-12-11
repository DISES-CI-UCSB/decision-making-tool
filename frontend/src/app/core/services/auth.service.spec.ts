import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { UserTier } from '@core/models';
import {
  BackendSessionService,
  type BackendUserRecord,
  type StoredBackendSession,
} from './backend-session.service';
import { SavedSolutionScenariosService } from './saved-solution-scenarios.service';
import { AppStateService } from './app-state.service';
import { AuthService } from './auth.service';

function makeUser(overrides: Partial<BackendUserRecord> = {}): BackendUserRecord {
  return {
    uid: 'user-1',
    email: 'user@example.com',
    displayName: 'User One',
    status: 'active',
    role: 'user',
    tier: 2,
    allowedSirapIds: [],
    administeredSirapIds: [],
    mfaEnrolledAt: null,
    ...overrides,
  };
}

class BackendSessionServiceStub {
  private readonly sessionSignal = signal<StoredBackendSession | null>(null);
  private readonly listeners = new Set<(session: StoredBackendSession | null) => void>();

  readonly session$ = this.sessionSignal.asReadonly();
  get currentSession(): StoredBackendSession | null {
    return this.sessionSignal();
  }
  get currentUser(): BackendUserRecord | null {
    return this.sessionSignal()?.user ?? null;
  }

  readonly subscribeToSession = vi.fn(
    (listener: (session: StoredBackendSession | null) => void) => {
      this.listeners.add(listener);
      listener(this.sessionSignal());
      return () => {
        this.listeners.delete(listener);
      };
    },
  );
  readonly signOut = vi.fn(async () => {
    this.emitSession(null);
  });
  readonly fetchMe = vi.fn(async () => {
    const current = this.sessionSignal();
    if (!current) {
      return null;
    }
    return {
      user: current.user,
      totpVerified: current.totpVerified,
      hasActiveTotpFactor: current.totpVerified,
      authenticatorSetupRecorded: current.user.mfaEnrolledAt !== null,
    };
  });

  emitSession(session: StoredBackendSession | null): void {
    this.sessionSignal.set(session);
    for (const listener of this.listeners) {
      listener(session);
    }
  }
}

describe('AuthService', () => {
  let backendSession: BackendSessionServiceStub;
  let scenarios: { startSyncForUser: ReturnType<typeof vi.fn>; stopSync: ReturnType<typeof vi.fn> };

  beforeEach(() => {
    backendSession = new BackendSessionServiceStub();
    scenarios = {
      startSyncForUser: vi.fn(),
      stopSync: vi.fn(),
    };
    TestBed.configureTestingModule({
      providers: [
        { provide: BackendSessionService, useValue: backendSession },
        { provide: SavedSolutionScenariosService, useValue: scenarios },
      ],
    });
  });

  it('defaults to public tier when unauthenticated', () => {
    const authService = TestBed.inject(AuthService);
    const appState = TestBed.inject(AppStateService);

    expect(authService.isAuthenticated()).toBe(false);
    expect(authService.hasFirebaseIdentity()).toBe(false);
    expect(authService.getCurrentTier()).toBe(UserTier.Public);
    expect(appState.userTier$()).toBe(UserTier.Public);
    expect(appState.userIsAdmin$()).toBe(false);
  });

  it('holds unenrolled active account at Public tier until TOTP is verified', () => {
    const authService = TestBed.inject(AuthService);
    const appState = TestBed.inject(AppStateService);

    backendSession.emitSession({
      accessToken: 'pre-token',
      expiresAt: 9999999999,
      refreshToken: 'ref',
      totpVerified: false,
      user: makeUser({ uid: 'u-1', role: 'sirap-user', allowedSirapIds: ['orinoquia'] }),
    });

    expect(authService.mfaEnrollmentRequired$()).toBe(true);
    expect(authService.isAuthenticated()).toBe(false);
    expect(appState.userTier$()).toBe(UserTier.Public);
    expect(appState.allowedSirapIds$()).toEqual([]);
    expect(scenarios.startSyncForUser).not.toHaveBeenCalled();
  });

  it('grants DecisionMaker tier, SIRAP scopes, and starts scenario sync once TOTP is verified', () => {
    const authService = TestBed.inject(AuthService);
    const appState = TestBed.inject(AppStateService);

    backendSession.emitSession({
      accessToken: 'totp-token',
      expiresAt: 9999999999,
      refreshToken: 'ref',
      totpVerified: true,
      user: makeUser({
        uid: 'u-sirap',
        role: 'sirap-admin',
        allowedSirapIds: ['orinoquia'],
        administeredSirapIds: ['orinoquia'],
      }),
    });

    expect(authService.mfaEnrollmentRequired$()).toBe(false);
    expect(authService.isAuthenticated()).toBe(true);
    expect(appState.userTier$()).toBe(UserTier.DecisionMaker);
    expect(appState.userIsAdmin$()).toBe(true);
    expect(appState.userIsSuperAdmin$()).toBe(false);
    expect(appState.allowedSirapIds$()).toEqual(['orinoquia']);
    expect(appState.administeredSirapIds$()).toEqual(['orinoquia']);
    expect(scenarios.startSyncForUser).toHaveBeenCalledWith('u-sirap');
  });

  it('grants Manager tier and super-admin flags for active super-admin with TOTP', () => {
    const authService = TestBed.inject(AuthService);
    const appState = TestBed.inject(AppStateService);

    backendSession.emitSession({
      accessToken: 'super-token',
      expiresAt: 9999999999,
      refreshToken: 'ref',
      totpVerified: true,
      user: makeUser({ uid: 'u-super', role: 'super-admin', tier: 3 }),
    });

    expect(authService.getCurrentTier()).toBe(UserTier.Manager);
    expect(appState.userIsAdmin$()).toBe(true);
    expect(appState.userIsSuperAdmin$()).toBe(true);
  });

  it('keeps denied accounts at Public tier even with a token', () => {
    const authService = TestBed.inject(AuthService);
    const appState = TestBed.inject(AppStateService);

    backendSession.emitSession({
      accessToken: 'denied-token',
      expiresAt: 9999999999,
      refreshToken: 'ref',
      totpVerified: true,
      user: makeUser({ uid: 'u-denied', status: 'denied' }),
    });

    expect(authService.isAuthenticated()).toBe(false);
    expect(appState.userTier$()).toBe(UserTier.Public);
  });

  it('clears tier, SIRAP grants, and scenario sync on logout', async () => {
    const authService = TestBed.inject(AuthService);
    const appState = TestBed.inject(AppStateService);

    backendSession.emitSession({
      accessToken: 'tok',
      expiresAt: 9999999999,
      refreshToken: 'ref',
      totpVerified: true,
      user: makeUser({ uid: 'u-1', role: 'super-admin', tier: 3 }),
    });

    await authService.logout();

    expect(backendSession.signOut).toHaveBeenCalledOnce();
    expect(appState.userTier$()).toBe(UserTier.Public);
    expect(appState.userIsSuperAdmin$()).toBe(false);
    expect(scenarios.stopSync).toHaveBeenCalled();
  });
});
