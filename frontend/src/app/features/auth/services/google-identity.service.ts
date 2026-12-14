import { Injectable, inject } from '@angular/core';
import {
  BackendSessionService,
  type BackendUserRecord,
} from '@core/services/backend-session.service';
import { testGoogleIdToken } from '@core/services/test-sign-in-hook';
import { environment } from '../../../../environments/environment';
import { type TotpChallengeSession } from './totp-mfa.service';

const GIS_SCRIPT_SRC = 'https://accounts.google.com/gsi/client';
const GIS_SCRIPT_ID = 'google-accounts-id';

export const GIS_SIGN_IN_CANCELLED_MESSAGE =
  'Google sign-in was cancelled or could not be displayed.';

export interface GoogleProfile {
  uid?: string;
  idToken: string;
  name: string;
  email: string;
  avatarInitials: string;
  isStub: boolean;
}

export interface GoogleSignInCompleted {
  readonly kind: 'completed';
  readonly profile: GoogleProfile;
  readonly authenticatorSetupRecorded?: boolean;
}

export interface GoogleSignInTotpRequired {
  readonly kind: 'totp-assertion-required';
  readonly assertion: TotpChallengeSession;
}

export type GoogleSignInResult = GoogleSignInCompleted | GoogleSignInTotpRequired;

interface GisCredentialResponse {
  credential: string;
}

export interface GoogleButtonOptions {
  /** Language code for the button text, for example `en` or `es`. */
  readonly locale: string;
  /** Button width in pixels; Google accepts 200 to 400. */
  readonly width: number;
}

/** Thrown when the Google button script fails to load or the button does not render in time. */
export const GIS_BUTTON_UNAVAILABLE_MESSAGE = 'Google sign-in button could not be displayed.';
export const GIS_BUTTON_RENDER_TIMEOUT_MS = 10_000;

interface GisButtonConfig {
  type: 'standard';
  theme: 'outline';
  size: 'large';
  text: 'continue_with';
  shape: 'rectangular';
  width: number;
  locale: string;
}

interface GisGlobal {
  accounts: {
    id: {
      initialize(config: {
        client_id: string;
        callback: (response: GisCredentialResponse) => void;
      }): void;
      renderButton(parent: HTMLElement, options: GisButtonConfig): void;
    };
  };
}

export function settleOnce<T>(
  resolve: (value: T) => void,
  reject: (reason: unknown) => void,
): { resolve: (value: T) => void; reject: (reason: unknown) => void } {
  let settled = false;
  return {
    resolve: (value) => {
      if (settled) {
        return;
      }
      settled = true;
      resolve(value);
    },
    reject: (reason) => {
      if (settled) {
        return;
      }
      settled = true;
      reject(reason);
    },
  };
}

interface GisWindow extends Window {
  google?: GisGlobal;
}

@Injectable({ providedIn: 'root' })
export class GoogleIdentityService {
  private readonly backendSession = inject(BackendSessionService);
  private scriptPromise: Promise<void> | null = null;

  /**
   * Finishes sign-in with a Google ID token. The token comes from Google's rendered button
   * (via `renderButton`'s `onCredential`) or, in e2e builds only, from the test sign-in hook.
   */
  async signIn(credential?: string): Promise<GoogleSignInResult> {
    const testIdToken = testGoogleIdToken();
    let googleProfile: GoogleProfile;
    if (testIdToken) {
      googleProfile = this.decodeIdToken(testIdToken) ?? {
        idToken: testIdToken,
        name: 'Test User',
        email: 'test@dmt-test.invalid',
        avatarInitials: 'TU',
        isStub: false,
      };
    } else {
      if (!credential) {
        throw new Error(GIS_SIGN_IN_CANCELLED_MESSAGE);
      }
      const decoded = this.decodeIdToken(credential);
      if (!decoded) {
        throw new Error('Could not decode Google ID token.');
      }
      googleProfile = decoded;
    }

    const response = await this.backendSession.signInWithGoogleIdToken(googleProfile.idToken);
    if (response.status === 'mfa_required') {
      return {
        kind: 'totp-assertion-required',
        assertion: {
          challengeToken: response.challengeToken,
          factorId: response.factorHint.factorId,
          email: response.user.email,
          hintDisplayName: response.factorHint.displayName,
        },
      };
    }

    return {
      kind: 'completed',
      profile: this.profileFromBackendUser(response.user, googleProfile.idToken),
      authenticatorSetupRecorded: response.authenticatorSetupRecorded,
    };
  }

  profileFromBackendUser(user: BackendUserRecord, token = ''): GoogleProfile {
    const name = user.displayName || user.email;
    return {
      uid: user.uid,
      idToken: token,
      name,
      email: user.email,
      avatarInitials: this.toInitials(name),
      isStub: false,
    };
  }

  /**
   * Renders Google's official "Sign in with Google" button into `container`. The button opens
   * Google's popup account chooser, so it works with no Google session in the browser.
   * `onCredential` receives the ID token. The returned promise settles once: it resolves when the
   * button has rendered and rejects if the script fails to load or nothing renders in time.
   */
  async renderButton(
    container: HTMLElement,
    options: GoogleButtonOptions,
    onCredential: (credential: string) => void,
  ): Promise<void> {
    const clientId = environment.googleClientId;
    if (!clientId) {
      throw new Error('Google sign-in is not configured (googleClientId missing).');
    }
    await this.withTimeout(this.loadGisScript());
    const gis = (window as GisWindow).google;
    if (!gis) {
      throw new Error('Google Identity Services did not initialise.');
    }

    return new Promise<void>((resolve, reject) => {
      const finish = settleOnce<void>(resolve, reject);
      const rendered = () => container.querySelector('iframe, [role="button"]') !== null;
      const observer = new MutationObserver(() => {
        if (rendered()) {
          cleanup();
          finish.resolve();
        }
      });
      const timer = setTimeout(() => {
        cleanup();
        finish.reject(new Error(GIS_BUTTON_UNAVAILABLE_MESSAGE));
      }, GIS_BUTTON_RENDER_TIMEOUT_MS);
      const cleanup = () => {
        observer.disconnect();
        clearTimeout(timer);
      };
      try {
        observer.observe(container, { childList: true, subtree: true });
        gis.accounts.id.initialize({
          client_id: clientId,
          callback: (response) => onCredential(response.credential),
        });
        gis.accounts.id.renderButton(container, {
          type: 'standard',
          theme: 'outline',
          size: 'large',
          text: 'continue_with',
          shape: 'rectangular',
          width: options.width,
          locale: options.locale,
        });
        if (rendered()) {
          cleanup();
          finish.resolve();
        }
      } catch (error) {
        cleanup();
        finish.reject(error);
      }
    });
  }

  private withTimeout<T>(work: Promise<T>): Promise<T> {
    return new Promise<T>((resolve, reject) => {
      const finish = settleOnce(resolve, reject);
      const timer = setTimeout(
        () => finish.reject(new Error(GIS_BUTTON_UNAVAILABLE_MESSAGE)),
        GIS_BUTTON_RENDER_TIMEOUT_MS,
      );
      work.then(
        (value) => {
          clearTimeout(timer);
          finish.resolve(value);
        },
        (error: unknown) => {
          clearTimeout(timer);
          finish.reject(error);
        },
      );
    });
  }

  private loadGisScript(): Promise<void> {
    if (this.scriptPromise) {
      return this.scriptPromise;
    }
    if (document.getElementById(GIS_SCRIPT_ID)) {
      this.scriptPromise = Promise.resolve();
      return this.scriptPromise;
    }
    this.scriptPromise = new Promise((resolve, reject) => {
      const script = document.createElement('script');
      script.id = GIS_SCRIPT_ID;
      script.src = GIS_SCRIPT_SRC;
      script.async = true;
      script.defer = true;
      script.onload = () => resolve();
      script.onerror = () => {
        script.remove();
        this.scriptPromise = null;
        reject(new Error('Failed to load Google Identity Services.'));
      };
      document.head.appendChild(script);
    });
    return this.scriptPromise;
  }

  private decodeIdToken(credential: string): GoogleProfile | null {
    try {
      const payloadSegment = credential.split('.')[1];
      const padded = payloadSegment.padEnd(
        payloadSegment.length + ((4 - (payloadSegment.length % 4)) % 4),
        '=',
      );
      const decoded = atob(padded.replace(/-/g, '+').replace(/_/g, '/'));
      const parsed = JSON.parse(decoded) as {
        name?: string;
        email?: string;
        given_name?: string;
        family_name?: string;
      };
      const name = parsed.name ?? `${parsed.given_name ?? ''} ${parsed.family_name ?? ''}`.trim();
      const email = parsed.email ?? '';
      return {
        idToken: credential,
        name: name || email,
        email,
        avatarInitials: this.toInitials(name || email),
        isStub: false,
      };
    } catch {
      return null;
    }
  }

  private toInitials(name: string): string {
    const parts = name.trim().split(/\s+/).filter(Boolean);
    if (parts.length === 0) {
      return '?';
    }
    if (parts.length === 1) {
      return parts[0].slice(0, 2).toUpperCase();
    }
    return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase();
  }
}
