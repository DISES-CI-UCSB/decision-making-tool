import { Injectable, computed, signal } from '@angular/core';
import type { AppRole, SirapRegionId } from '@core/models';
import { environment } from '../../../environments/environment';

export interface BackendUserRecord {
  uid: string;
  email: string;
  displayName: string;
  status: 'active' | 'denied';
  role: AppRole;
  tier: number;
  allowedSirapIds: SirapRegionId[];
  administeredSirapIds: SirapRegionId[];
  mfaEnrolledAt: string | null;
  createdAt?: string | null;
  updatedAt?: string | null;
}

export interface StoredBackendSession {
  accessToken: string;
  expiresAt: number;
  refreshToken: string;
  totpVerified: boolean;
  user: BackendUserRecord;
}

export interface GoogleSignInMfaRequiredResponse {
  status: 'mfa_required';
  challengeToken: string;
  challengeExpiresAt: number;
  factorHint: {
    factorId: string;
    displayName: string;
  };
  user: BackendUserRecord;
}

export interface GoogleSignInEnrollmentRequiredResponse {
  status: 'mfa_enrollment_required';
  accessToken: string;
  expiresAt: number;
  refreshToken: string;
  authenticatorSetupRecorded: boolean;
  user: BackendUserRecord;
}

export type GoogleSignInApiResponse =
  | GoogleSignInMfaRequiredResponse
  | GoogleSignInEnrollmentRequiredResponse;

export interface TotpEnrollmentStartApiResponse {
  factorId: string;
  qrCodeUrl: string;
  secretKey: string;
  accountName: string;
  issuer: string;
  enrollmentCompletionDeadline: string;
  codeLength: number;
  codeIntervalSeconds: number;
}

export interface AuthenticatedSessionApiResponse {
  status: 'authenticated' | 'mfa_enrollment_required';
  accessToken: string;
  expiresAt: number;
  refreshToken: string;
  user: BackendUserRecord;
}

export interface MeApiResponse {
  user: BackendUserRecord;
  totpVerified: boolean;
  hasActiveTotpFactor: boolean;
  authenticatorSetupRecorded: boolean;
}

export class BackendApiError extends Error {
  constructor(
    readonly httpStatus: number,
    readonly code: string,
    message: string,
  ) {
    super(message);
    this.name = 'BackendApiError';
  }
}

const SESSION_STORAGE_KEY = 'dmt.auth.session.v1';
const TOKEN_REFRESH_LEAD_SECONDS = 30;

@Injectable({ providedIn: 'root' })
export class BackendSessionService {
  private readonly apiBaseUrl = environment.metricsApiBaseUrl.replace(/\/$/, '');
  private readonly sessionSignal = signal<StoredBackendSession | null>(this.loadStoredSession());
  private readonly sessionListeners = new Set<(session: StoredBackendSession | null) => void>();
  private refreshFlight: Promise<StoredBackendSession | null> | null = null;

  readonly session$ = this.sessionSignal.asReadonly();
  readonly currentUser$ = computed(() => this.sessionSignal()?.user ?? null);
  readonly totpVerified$ = computed(() => this.sessionSignal()?.totpVerified ?? false);

  get currentUser(): BackendUserRecord | null {
    return this.sessionSignal()?.user ?? null;
  }

  get currentSession(): StoredBackendSession | null {
    return this.sessionSignal();
  }

  get baseUrl(): string {
    return this.apiBaseUrl;
  }

  subscribeToSession(listener: (session: StoredBackendSession | null) => void): () => void {
    this.sessionListeners.add(listener);
    listener(this.sessionSignal());
    return () => {
      this.sessionListeners.delete(listener);
    };
  }

  async signInWithGoogleIdToken(idToken: string): Promise<GoogleSignInApiResponse> {
    const payload = await this.requestJson<GoogleSignInApiResponse>('/auth/google', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id_token: idToken }),
    });
    if (payload.status === 'mfa_enrollment_required') {
      this.setSession({
        accessToken: payload.accessToken,
        expiresAt: payload.expiresAt,
        refreshToken: payload.refreshToken,
        totpVerified: false,
        user: payload.user,
      });
    }
    return payload;
  }

  async startTotpEnrollment(replace = false): Promise<TotpEnrollmentStartApiResponse> {
    return this.authenticatedJson<TotpEnrollmentStartApiResponse>('/auth/totp/enroll/start', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ replace }),
    });
  }

  async confirmTotpEnrollment(
    factorId: string | null,
    code: string,
  ): Promise<AuthenticatedSessionApiResponse> {
    const payload = await this.authenticatedJson<AuthenticatedSessionApiResponse>(
      '/auth/totp/enroll/confirm',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ factor_id: factorId, code }),
      },
    );
    this.applyAuthenticatedPayload(payload);
    return payload;
  }

  async verifyTotpChallenge(
    challengeToken: string,
    code: string,
  ): Promise<AuthenticatedSessionApiResponse> {
    const payload = await this.requestJson<AuthenticatedSessionApiResponse>('/auth/totp/verify', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ challenge_token: challengeToken, code }),
    });
    this.applyAuthenticatedPayload(payload);
    return payload;
  }

  async fetchMe(): Promise<MeApiResponse | null> {
    const token = await this.getAccessToken();
    if (!token) {
      return null;
    }
    try {
      const me = await this.authenticatedJson<MeApiResponse>('/users/me', { method: 'GET' });
      const current = this.sessionSignal();
      if (current && current.user.uid === me.user.uid) {
        this.setSession({
          ...current,
          totpVerified: me.totpVerified,
          user: me.user,
        });
      }
      return me;
    } catch (error) {
      if (error instanceof BackendApiError && error.httpStatus === 401) {
        this.clearSession();
        return null;
      }
      throw error;
    }
  }

  async signOut(): Promise<void> {
    const current = this.sessionSignal();
    this.clearSession();
    if (!current?.accessToken) {
      return;
    }
    try {
      await fetch(`${this.apiBaseUrl}/auth/logout`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${current.accessToken}` },
      });
    } catch {
      // Local session is already cleared.
    }
  }

  async getAccessToken(forceRefresh = false): Promise<string | null> {
    const current = this.sessionSignal();
    if (!current) {
      return null;
    }
    const nowSeconds = Math.floor(Date.now() / 1000);
    if (!forceRefresh && current.expiresAt - nowSeconds > TOKEN_REFRESH_LEAD_SECONDS) {
      return current.accessToken;
    }
    const refreshed = await this.refreshSession(current.refreshToken);
    return refreshed?.accessToken ?? null;
  }

  async authenticatedFetch(pathOrUrl: string, init: RequestInit = {}): Promise<Response> {
    const url = pathOrUrl.startsWith('http') ? pathOrUrl : `${this.apiBaseUrl}${pathOrUrl}`;
    const token = await this.getAccessToken();
    if (!token) {
      throw new BackendApiError(401, 'needs_sign_in', 'Sign in first.');
    }
    const headers = new Headers(init.headers);
    headers.set('Authorization', `Bearer ${token}`);
    let response = await fetch(url, { ...init, headers });
    if (response.status === 401) {
      const refreshedToken = await this.getAccessToken(true);
      if (refreshedToken && refreshedToken !== token) {
        const retryHeaders = new Headers(init.headers);
        retryHeaders.set('Authorization', `Bearer ${refreshedToken}`);
        response = await fetch(url, { ...init, headers: retryHeaders });
      }
      if (response.status === 401) {
        this.clearSession();
      }
    }
    return response;
  }

  async authenticatedJson<T>(pathOrUrl: string, init: RequestInit = {}): Promise<T> {
    const response = await this.authenticatedFetch(pathOrUrl, init);
    return this.unwrapJsonResponse<T>(response);
  }

  private async refreshSession(refreshToken: string): Promise<StoredBackendSession | null> {
    if (!refreshToken) {
      this.clearSession();
      return null;
    }
    if (this.refreshFlight) {
      return this.refreshFlight;
    }
    this.refreshFlight = (async () => {
      try {
        const payload = await this.requestJson<AuthenticatedSessionApiResponse>('/auth/refresh', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ refresh_token: refreshToken }),
        });
        return this.applyAuthenticatedPayload(payload);
      } catch (error) {
        if (error instanceof BackendApiError && (error.httpStatus === 401 || error.httpStatus === 403)) {
          this.clearSession();
        }
        return null;
      } finally {
        this.refreshFlight = null;
      }
    })();
    return this.refreshFlight;
  }

  private applyAuthenticatedPayload(
    payload: AuthenticatedSessionApiResponse,
  ): StoredBackendSession {
    const session: StoredBackendSession = {
      accessToken: payload.accessToken,
      expiresAt: payload.expiresAt,
      refreshToken: payload.refreshToken,
      totpVerified: payload.status === 'authenticated',
      user: payload.user,
    };
    this.setSession(session);
    return session;
  }

  private async requestJson<T>(path: string, init: RequestInit): Promise<T> {
    const response = await fetch(`${this.apiBaseUrl}${path}`, init);
    return this.unwrapJsonResponse<T>(response);
  }

  private async unwrapJsonResponse<T>(response: Response): Promise<T> {
    const text = await response.text();
    let parsed: unknown = null;
    if (text.trim()) {
      try {
        parsed = JSON.parse(text);
      } catch {
        parsed = null;
      }
    }
    if (!response.ok) {
      const detail =
        parsed && typeof parsed === 'object' && 'detail' in parsed
          ? (parsed as { detail?: { status?: unknown; message?: unknown } }).detail
          : null;
      const code =
        typeof detail?.status === 'string' ? detail.status : `http_${response.status}`;
      const message =
        typeof detail?.message === 'string'
          ? detail.message
          : text.trim() || `Request failed with HTTP ${response.status}.`;
      throw new BackendApiError(response.status, code, message);
    }
    return parsed as T;
  }

  private setSession(session: StoredBackendSession | null): void {
    this.sessionSignal.set(session);
    this.saveStoredSession(session);
    for (const listener of this.sessionListeners) {
      listener(session);
    }
  }

  clearSession(): void {
    this.setSession(null);
  }

  private loadStoredSession(): StoredBackendSession | null {
    try {
      const raw = globalThis.localStorage?.getItem(SESSION_STORAGE_KEY);
      if (!raw) {
        return null;
      }
      const parsed = JSON.parse(raw) as Partial<StoredBackendSession> | null;
      if (
        !parsed ||
        typeof parsed.accessToken !== 'string' ||
        typeof parsed.refreshToken !== 'string' ||
        typeof parsed.expiresAt !== 'number' ||
        !parsed.user ||
        typeof parsed.user.uid !== 'string'
      ) {
        return null;
      }
      return {
        accessToken: parsed.accessToken,
        expiresAt: parsed.expiresAt,
        refreshToken: parsed.refreshToken,
        totpVerified: Boolean(parsed.totpVerified),
        user: parsed.user,
      };
    } catch {
      return null;
    }
  }

  private saveStoredSession(session: StoredBackendSession | null): void {
    try {
      if (!globalThis.localStorage) {
        return;
      }
      if (!session) {
        globalThis.localStorage.removeItem(SESSION_STORAGE_KEY);
      } else {
        globalThis.localStorage.setItem(SESSION_STORAGE_KEY, JSON.stringify(session));
      }
    } catch {
      // Ignore storage quota / private mode failures.
    }
  }
}
