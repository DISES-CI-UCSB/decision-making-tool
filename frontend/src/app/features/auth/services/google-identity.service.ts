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

interface GisPromptNotification {
  isNotDisplayed?: () => boolean;
  isSkippedMoment?: () => boolean;
  isDismissedMoment?: () => boolean;
  getDismissedReason?: () => string;
}

interface GisGlobal {
  accounts: {
    id: {
      initialize(config: {
        client_id: string;
        callback: (response: GisCredentialResponse) => void;
      }): void;
      prompt(listener?: (notification: GisPromptNotification) => void): void;
    };
  };
}

export function isAbandonedGisPrompt(notification: unknown): boolean {
  if (notification === null || typeof notification !== 'object') {
    return false;
  }
  const prompt = notification as GisPromptNotification;
  if (prompt.isNotDisplayed?.() === true || prompt.isSkippedMoment?.() === true) {
    return true;
  }
  if (prompt.isDismissedMoment?.() === true) {
    return prompt.getDismissedReason?.() !== 'credential_returned';
  }
  return false;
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

  async signIn(): Promise<GoogleSignInResult> {
    const testIdToken = testGoogleIdToken();
    const googleProfile = testIdToken
      ? this.decodeIdToken(testIdToken) ?? {
          idToken: testIdToken,
          name: 'Test User',
          email: 'test@dmt-test.invalid',
          avatarInitials: 'TU',
          isStub: false,
        }
      : await this.signInWithGis();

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

  private async signInWithGis(): Promise<GoogleProfile> {
    if (!environment.googleClientId) {
      throw new Error('Google sign-in is not configured (googleClientId missing).');
    }
    return this.realSignIn(environment.googleClientId);
  }

  private async realSignIn(clientId: string): Promise<GoogleProfile> {
    await this.loadGisScript();
    const gis = (window as GisWindow).google;
    if (!gis) {
      throw new Error('Google Identity Services did not initialise.');
    }

    return new Promise<GoogleProfile>((resolve, reject) => {
      const finish = settleOnce(resolve, reject);
      try {
        gis.accounts.id.initialize({
          client_id: clientId,
          callback: (response) => {
            const profile = this.decodeIdToken(response.credential);
            if (!profile) {
              finish.reject(new Error('Could not decode Google ID token.'));
              return;
            }
            finish.resolve(profile);
          },
        });
        gis.accounts.id.prompt((notification) => {
          if (isAbandonedGisPrompt(notification)) {
            finish.reject(new Error(GIS_SIGN_IN_CANCELLED_MESSAGE));
          }
        });
      } catch (error) {
        finish.reject(error);
      }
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
      script.onerror = () => reject(new Error('Failed to load Google Identity Services.'));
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
