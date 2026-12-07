import { Injectable, OnDestroy, inject, signal } from '@angular/core';
import { AppStateService } from '@core/services/app-state.service';
import {
  BackendSessionService,
  type BackendUserRecord,
  type StoredBackendSession,
} from '@core/services/backend-session.service';
import { SavedSolutionScenariosService } from '@core/services/saved-solution-scenarios.service';
import {
  readAppRole,
  readSirapAccessRegionIds,
  roleToUserTier,
  type SirapRegionId,
  UserTier,
} from '@core/models';
import { environment } from '../../../environments/environment';

interface UserAccess {
  tier: UserTier;
  isAdmin: boolean;
  isSuperAdmin: boolean;
  allowedSirapIds: SirapRegionId[];
  administeredSirapIds: SirapRegionId[];
}

@Injectable({
  providedIn: 'root',
})
export class AuthService implements OnDestroy {
  private readonly appState = inject(AppStateService);
  private readonly backendSession = inject(BackendSessionService);
  private readonly savedSolutionScenarios = inject(SavedSolutionScenariosService);
  readonly mfaEnrollmentRequired$ = signal(false);
  readonly authReady$ = signal(false);
  private sessionUnsubscribe: (() => void) | null = null;
  private explicitlyLoggedOut = false;
  private syncedUid: string | null = null;
  private readonly focusListener = () => {
    if (this.backendSession.currentUser) {
      void this.refreshCurrentUserTier();
    }
  };

  constructor() {
    this.appState.userTier$.set(this.getFallbackTier());
    this.sessionUnsubscribe = this.backendSession.subscribeToSession((session) => {
      this.applySession(session);
      this.authReady$.set(true);
    });
    if (typeof window !== 'undefined') {
      window.addEventListener('focus', this.focusListener);
    }
    if (this.backendSession.currentSession) {
      void this.refreshCurrentUserTier().catch(() => undefined);
    }
  }

  ngOnDestroy(): void {
    this.sessionUnsubscribe?.();
    if (typeof window !== 'undefined') {
      window.removeEventListener('focus', this.focusListener);
    }
    this.savedSolutionScenarios.stopSync();
  }

  async logout(): Promise<void> {
    this.explicitlyLoggedOut = true;
    this.mfaEnrollmentRequired$.set(false);
    this.syncedUid = null;
    this.savedSolutionScenarios.stopSync();
    await this.backendSession.signOut();
    this.applySignedOutTier();
  }

  getCurrentTier(): UserTier {
    return this.appState.userTier$();
  }

  isAuthenticated(): boolean {
    return this.getCurrentTier() >= UserTier.DecisionMaker;
  }

  hasFirebaseIdentity(): boolean {
    return this.appState.userIsSignedIn$();
  }

  async refreshCurrentUserTier(): Promise<UserTier> {
    if (!this.backendSession.currentSession) {
      this.appState.userIsSignedIn$.set(false);
      return this.applySignedOutTier();
    }

    this.explicitlyLoggedOut = false;
    const me = await this.backendSession.fetchMe();
    if (!me) {
      this.appState.userIsSignedIn$.set(false);
      return this.applySignedOutTier();
    }
    return this.applySession({
      ...(this.backendSession.currentSession as StoredBackendSession),
      totpVerified: me.totpVerified,
      user: me.user,
    });
  }

  private applySession(session: StoredBackendSession | null): UserTier {
    this.appState.userIsSignedIn$.set(session !== null);
    if (!session) {
      this.syncedUid = null;
      this.savedSolutionScenarios.stopSync();
      return this.applySignedOutTier();
    }

    this.explicitlyLoggedOut = false;
    const access = this.readAccess(session.user);
    if (access.tier < UserTier.DecisionMaker) {
      this.mfaEnrollmentRequired$.set(false);
      this.applyAccess(access);
      this.savedSolutionScenarios.stopSync();
      return access.tier;
    }

    if (!session.totpVerified) {
      this.mfaEnrollmentRequired$.set(true);
      this.applyAccess({
        tier: UserTier.Public,
        isAdmin: false,
        isSuperAdmin: false,
        allowedSirapIds: [],
        administeredSirapIds: [],
      });
      this.savedSolutionScenarios.stopSync();
      return UserTier.Public;
    }

    this.mfaEnrollmentRequired$.set(false);
    this.applyAccess(access);
    if (this.syncedUid !== session.user.uid) {
      this.syncedUid = session.user.uid;
      this.savedSolutionScenarios.startSyncForUser(session.user.uid);
    }
    return access.tier;
  }

  private applySignedOutTier(): UserTier {
    this.mfaEnrollmentRequired$.set(false);
    const fallbackTier = this.getFallbackTier();
    this.appState.userIsSignedIn$.set(false);
    this.appState.userTier$.set(fallbackTier);
    this.appState.userIsAdmin$.set(false);
    this.clearSirapAccess();
    return fallbackTier;
  }

  private applyAccess(access: UserAccess): void {
    this.appState.userTier$.set(access.tier);
    this.appState.userIsAdmin$.set(access.isAdmin);
    this.appState.userIsSuperAdmin$.set(access.isSuperAdmin);
    this.appState.allowedSirapIds$.set(access.allowedSirapIds);
    this.appState.administeredSirapIds$.set(access.administeredSirapIds);
  }

  private readAccess(user: BackendUserRecord | null): UserAccess {
    if (!user || user.status !== 'active') {
      return {
        tier: UserTier.Public,
        isAdmin: false,
        isSuperAdmin: false,
        allowedSirapIds: [],
        administeredSirapIds: [],
      };
    }

    const allowedSirapIds = readSirapAccessRegionIds(user.allowedSirapIds);
    const administeredSirapIds = readSirapAccessRegionIds(user.administeredSirapIds);
    const role = readAppRole(user.role, allowedSirapIds, administeredSirapIds, false);
    const isSuperAdmin = role === 'super-admin';
    return {
      tier: roleToUserTier(role),
      isAdmin: isSuperAdmin || role === 'sirap-admin',
      isSuperAdmin,
      allowedSirapIds,
      administeredSirapIds,
    };
  }

  private getFallbackTier(): UserTier {
    return environment.bypassLoginForDevelopment && !this.explicitlyLoggedOut
      ? UserTier.DecisionMaker
      : UserTier.Public;
  }

  private clearSirapAccess(): void {
    this.appState.userIsSuperAdmin$.set(false);
    this.appState.allowedSirapIds$.set([]);
    this.appState.administeredSirapIds$.set([]);
  }
}
