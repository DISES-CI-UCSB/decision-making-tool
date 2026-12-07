import { Injectable, inject } from '@angular/core';
import {
  currentSirapIds,
  normalizeGrantScopes,
  readAppRole,
  readSirapAccessRegionIds,
  roleAfterAccessChange,
  roleToUserTier,
  scopesMatchRole,
  type AppRole,
  type SirapRegionId,
  UserTier,
} from '@core/models';
import {
  BackendApiError,
  BackendSessionService,
  type BackendUserRecord,
} from '@core/services/backend-session.service';

export interface UserAccessGrant {
  role: AppRole;
  tier: UserTier.DecisionMaker | UserTier.Manager;
  isAdmin: boolean;
  administeredSirapIds: SirapRegionId[];
  allowedSirapIds: SirapRegionId[];
}

export interface AdminManagedUserRecord extends UserAccessGrant {
  uid: string;
  email: string;
  displayName: string;
  status: 'active';
  updatedAt: Date | null;
}

export function parseAdminManagedUserRecord(
  uid: string,
  data: Record<string, unknown>,
): AdminManagedUserRecord {
  const allowedSirapIds = readSirapAccessRegionIds(data['allowedSirapIds']);
  const administeredSirapIds = readSirapAccessRegionIds(data['administeredSirapIds']);
  const role = readAppRole(
    data['role'],
    allowedSirapIds,
    administeredSirapIds,
    data['isAdmin'] === true || data['isSuperAdmin'] === true,
  );
  return {
    uid,
    email: readDocumentString(data, 'email'),
    displayName: readDocumentString(data, 'displayName') || readDocumentString(data, 'email'),
    status: 'active',
    role,
    tier: roleToUserTier(role),
    isAdmin: role === 'super-admin',
    administeredSirapIds,
    allowedSirapIds,
    updatedAt: readDocumentDate(data, 'updatedAt'),
  };
}

export function hasSirapGrantOverlap(
  allowedSirapIds: readonly SirapRegionId[],
  administeredSirapIds: readonly SirapRegionId[],
): boolean {
  return allowedSirapIds.some((sirapId) => administeredSirapIds.includes(sirapId));
}

export function nextRegionalReadGrant(
  canonicalAllowedSirapIds: readonly string[],
  requestedAllowedSirapIds: readonly string[],
  actorAdministeredSirapIds: readonly string[],
  currentRole: AppRole,
  targetAdministeredSirapIds: readonly string[],
): { allowedSirapIds: SirapRegionId[]; role: AppRole } {
  const actorScope = new Set(currentSirapIds(actorAdministeredSirapIds));
  const canonical = currentSirapIds(canonicalAllowedSirapIds);
  const requested = currentSirapIds(requestedAllowedSirapIds);
  const allowedSirapIds = [
    ...canonical.filter((sirapId) => !actorScope.has(sirapId)),
    ...requested.filter((sirapId) => actorScope.has(sirapId)),
  ];
  const uniqueAllowed = [...new Set(allowedSirapIds)];
  return {
    allowedSirapIds: uniqueAllowed,
    role: roleAfterAccessChange(currentRole, uniqueAllowed, targetAdministeredSirapIds),
  };
}

export class AuthenticatorResetError extends Error {
  constructor(
    readonly httpStatus: number,
    readonly reason: string | null,
  ) {
    super(`Authenticator reset failed with HTTP ${httpStatus}${reason ? ` (${reason})` : ''}.`);
  }
}

@Injectable({ providedIn: 'root' })
export class AdminAccessRequestsService {
  private readonly backendSession = inject(BackendSessionService);

  async resetAuthenticator(uid: string): Promise<void> {
    if (!this.backendSession.currentUser) {
      throw new AuthenticatorResetError(401, null);
    }
    try {
      await this.backendSession.authenticatedJson<{ uid: string }>(
        `/admin/users/${encodeURIComponent(uid)}/reset-authenticator`,
        { method: 'POST' },
      );
    } catch (error) {
      if (error instanceof BackendApiError) {
        throw new AuthenticatorResetError(error.httpStatus, error.code);
      }
      throw new AuthenticatorResetError(503, null);
    }
  }

  async listActiveUsers(): Promise<AdminManagedUserRecord[]> {
    const response = await this.backendSession.authenticatedJson<{
      users: (BackendUserRecord & Record<string, unknown>)[];
    }>('/admin/users', { method: 'GET' });
    return (response.users ?? [])
      .map((user) => parseAdminManagedUserRecord(user.uid, user))
      .sort((a, b) => this.userDisplayLabel(a).localeCompare(this.userDisplayLabel(b)));
  }

  async updateRegionalUserAccess(
    uid: string,
    nextAllowedSirapIds: readonly SirapRegionId[],
  ): Promise<void> {
    await this.backendSession.authenticatedJson<{ user: BackendUserRecord }>(
      `/admin/users/${encodeURIComponent(uid)}/regional-access`,
      {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          allowedSirapIds: currentSirapIds(nextAllowedSirapIds),
        }),
      },
    );
  }

  async updateUserAccess(uid: string, grant: UserAccessGrant): Promise<void> {
    const normalized = this.normalizedGrant(grant);
    await this.backendSession.authenticatedJson<{ user: BackendUserRecord }>(
      `/admin/users/${encodeURIComponent(uid)}/access`,
      {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          role: normalized.role,
          allowedSirapIds: normalized.allowedSirapIds,
          administeredSirapIds: normalized.administeredSirapIds,
        }),
      },
    );
  }

  private normalizedGrant(grant: UserAccessGrant): {
    role: AppRole;
    allowedSirapIds: SirapRegionId[];
    administeredSirapIds: SirapRegionId[];
  } {
    const normalized = normalizeGrantScopes(
      grant.role,
      grant.allowedSirapIds,
      grant.administeredSirapIds,
    );
    if (normalized.role === 'sirap-user' && normalized.allowedSirapIds.length === 0) {
      throw new Error('A SIRAP user needs at least one SIRAP.');
    }
    if (normalized.role === 'sirap-admin' && normalized.administeredSirapIds.length === 0) {
      throw new Error('A SIRAP administrator needs at least one administered SIRAP.');
    }
    if (
      !scopesMatchRole(normalized.role, normalized.allowedSirapIds, normalized.administeredSirapIds)
    ) {
      throw new Error('That role does not match the selected SIRAP access.');
    }
    return normalized;
  }

  private userDisplayLabel(user: AdminManagedUserRecord): string {
    return user.displayName || user.email || user.uid;
  }
}

function readDocumentString(data: Record<string, unknown>, key: string): string {
  return typeof data[key] === 'string' ? data[key] : '';
}

function readDocumentDate(data: Record<string, unknown>, key: string): Date | null {
  const value = data[key];
  if (typeof value === 'number') {
    return new Date(value);
  }
  if (typeof value === 'string') {
    const parsed = Date.parse(value);
    return Number.isFinite(parsed) ? new Date(parsed) : null;
  }
  return value && typeof value === 'object' && 'toDate' in value
    ? (value as { toDate: () => Date }).toDate()
    : null;
}
