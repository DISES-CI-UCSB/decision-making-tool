import { Injectable, inject } from '@angular/core';
import {
  isSirapAccessRegionId,
  readSirapAccessRegionIds,
  type SirapAccessRequestStatus,
  type SirapRegionId,
} from '@core/models';
import {
  BackendSessionService,
  type BackendUserRecord,
} from '@core/services/backend-session.service';

export interface SirapAccessRequestRecord {
  id: string;
  uid: string;
  email: string;
  displayName: string;
  sirapId: SirapRegionId;
  status: SirapAccessRequestStatus;
  reason: string | null;
  requestedAt: Date | null;
  decidedAt: Date | null;
  decidedBy: string | null;
}

export interface CurrentSirapAdministrator {
  uid: string;
  isSuperAdmin: boolean;
  allowedSirapIds: SirapRegionId[];
  administeredSirapIds: SirapRegionId[];
}

export function shouldDenyRequestHistoryOnRevoke(
  requestData: Record<string, unknown> | null | undefined,
): boolean {
  return requestData?.['status'] === 'approved';
}

export function repairedAllowedSirapIds(
  currentAllowedSirapIds: unknown,
  sirapId: SirapRegionId,
  decision: 'approved' | 'denied',
): SirapRegionId[] {
  const current = readSirapAccessRegionIds(currentAllowedSirapIds);
  if (decision === 'denied' || !isSirapAccessRegionId(sirapId)) {
    return current.filter((id) => id !== sirapId);
  }
  return current.includes(sirapId) ? current : [...current, sirapId];
}

interface ApiSirapRequest {
  id: string;
  uid: string;
  email: string;
  displayName: string;
  sirapId: string;
  status: SirapAccessRequestStatus;
  reason: string | null;
  requestedAt: string | null;
  decidedAt: string | null;
  decidedBy: string | null;
}

@Injectable({ providedIn: 'root' })
export class SirapAccessService {
  private readonly backendSession = inject(BackendSessionService);

  async listOwnRequests(): Promise<SirapAccessRequestRecord[]> {
    const response = await this.backendSession.authenticatedJson<{ requests: ApiSirapRequest[] }>(
      '/sirap-access-requests/me',
      { method: 'GET' },
    );
    return this.parseRequests(response.requests ?? []);
  }

  async submitOwnRequests(sirapIds: readonly SirapRegionId[], reason?: string): Promise<void> {
    if (!this.backendSession.currentUser) {
      throw new Error('Sign in before requesting SIRAP access.');
    }
    const uniqueIds = [...new Set(sirapIds)].filter(isSirapAccessRegionId);
    if (uniqueIds.length === 0) {
      throw new Error('Select at least one SIRAP.');
    }
    await this.backendSession.authenticatedJson<{ requests: ApiSirapRequest[] }>(
      '/sirap-access-requests',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          sirapIds: uniqueIds,
          reason: reason?.trim() || null,
        }),
      },
    );
  }

  async getCurrentAdministrator(): Promise<CurrentSirapAdministrator> {
    const me = await this.backendSession.fetchMe();
    if (!me) {
      throw new Error('Sign in first.');
    }
    const user = me.user;
    const allowedSirapIds =
      user.status === 'active' ? readSirapAccessRegionIds(user.allowedSirapIds) : [];
    const administeredSirapIds =
      user.status === 'active' ? readSirapAccessRegionIds(user.administeredSirapIds) : [];
    const isSuperAdmin = user.status === 'active' && user.role === 'super-admin';
    if (!isSuperAdmin && administeredSirapIds.length === 0) {
      throw new Error('You do not administer any SIRAPs.');
    }
    return { uid: user.uid, isSuperAdmin, allowedSirapIds, administeredSirapIds };
  }

  async listRequestsForAdministrator(): Promise<SirapAccessRequestRecord[]> {
    const response = await this.backendSession.authenticatedJson<{ requests: ApiSirapRequest[] }>(
      '/admin/sirap-access-requests',
      { method: 'GET' },
    );
    return this.parseRequests(response.requests ?? []).sort(
      (a, b) => (b.requestedAt?.getTime() ?? 0) - (a.requestedAt?.getTime() ?? 0),
    );
  }

  async decideRequest(
    request: SirapAccessRequestRecord,
    decision: 'approved' | 'denied',
  ): Promise<void> {
    await this.backendSession.authenticatedJson<{ request: ApiSirapRequest }>(
      `/admin/sirap-access-requests/${encodeURIComponent(request.uid)}/${encodeURIComponent(request.sirapId)}/decision`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ decision }),
      },
    );
  }

  async revokeUserAccess(uid: string, sirapId: SirapRegionId): Promise<void> {
    await this.backendSession.authenticatedJson<{ user: BackendUserRecord }>(
      `/admin/users/${encodeURIComponent(uid)}/sirap-access/${encodeURIComponent(sirapId)}/revoke`,
      { method: 'POST' },
    );
  }

  private parseRequests(entries: readonly ApiSirapRequest[]): SirapAccessRequestRecord[] {
    return entries
      .map((entry) => this.parseRequest(entry))
      .filter((request): request is SirapAccessRequestRecord => request !== null);
  }

  private parseRequest(entry: ApiSirapRequest): SirapAccessRequestRecord | null {
    if (!isSirapAccessRegionId(entry.sirapId)) {
      return null;
    }
    const status =
      entry.status === 'approved' || entry.status === 'denied' ? entry.status : 'pending';
    return {
      id: entry.id || `${entry.uid}_${entry.sirapId}`,
      uid: entry.uid,
      email: entry.email,
      displayName: entry.displayName || entry.email,
      sirapId: entry.sirapId,
      status,
      reason: entry.reason || null,
      requestedAt: entry.requestedAt ? new Date(entry.requestedAt) : null,
      decidedAt: entry.decidedAt ? new Date(entry.decidedAt) : null,
      decidedBy: entry.decidedBy || null,
    };
  }
}
