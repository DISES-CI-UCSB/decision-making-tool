import { Injectable, inject } from '@angular/core';
import {
  AppStateService,
  MAX_SAVED_SOLUTION_SCENARIOS,
  type SavedSolutionScenario,
  isSavedSolutionScenario,
} from '@core/services/app-state.service';
import { UserTier } from '@core/models';
import { BackendSessionService } from '@core/services/backend-session.service';

export function canPersistSavedScenariosRemotely(tier: UserTier): boolean {
  return tier >= UserTier.DecisionMaker;
}

@Injectable({ providedIn: 'root' })
export class SavedSolutionScenariosService {
  private readonly appState = inject(AppStateService);
  private readonly backendSession = inject(BackendSessionService);
  private syncedUserId: string | null = null;
  private readonly pendingScenarioIds = new Set<string>();
  private readonly pendingRemovalIds = new Set<string>();

  startSyncForUser(uid: string): void {
    if (this.syncedUserId === uid) {
      return;
    }

    this.stopSync(this.syncedUserId !== null && this.syncedUserId !== uid);
    this.syncedUserId = uid;

    this.appState.savedSolutionScenarios$().forEach((scenario) => {
      void this.writeScenario(scenario);
    });

    void this.loadRemoteScenarios(uid);
  }

  stopSync(clearScenarios = true): void {
    this.syncedUserId = null;
    if (clearScenarios) {
      this.pendingScenarioIds.clear();
      this.pendingRemovalIds.clear();
      this.appState.clearSavedSolutionScenarios();
    }
  }

  async saveScenario(input: {
    solutionId: string;
    label: string;
    solutionName: string;
  }): Promise<boolean> {
    const uid = this.backendSession.currentUser?.uid;
    if (!uid) {
      return false;
    }

    const scenario = this.appState.upsertSavedSolutionScenario(input);
    if (!scenario) {
      return false;
    }
    if (!canPersistSavedScenariosRemotely(this.appState.userTier$())) {
      return false;
    }

    return this.writeScenario(scenario);
  }

  async removeScenario(solutionId: string): Promise<boolean> {
    const uid = this.backendSession.currentUser?.uid;
    this.appState.removeSavedSolutionScenario(solutionId);

    if (!canPersistSavedScenariosRemotely(this.appState.userTier$())) {
      return true;
    }

    if (!uid) {
      return true;
    }

    const scenarioId = `saved-scenario-${solutionId}`;
    this.pendingRemovalIds.add(scenarioId);
    try {
      await this.backendSession.authenticatedJson<{ status: string }>(
        `/users/me/saved-scenarios/${encodeURIComponent(scenarioId)}`,
        { method: 'DELETE' },
      );
      this.pendingRemovalIds.delete(scenarioId);
      return true;
    } catch {
      this.pendingRemovalIds.delete(scenarioId);
      return false;
    }
  }

  private async loadRemoteScenarios(uid: string): Promise<void> {
    try {
      const response = await this.backendSession.authenticatedJson<{
        scenarios?: unknown[];
      }>('/users/me/saved-scenarios', { method: 'GET' });
      if (this.syncedUserId !== uid) {
        return;
      }
      const remoteScenarios = (Array.isArray(response.scenarios) ? response.scenarios : [])
        .filter(isSavedSolutionScenario)
        .sort((left, right) => right.updatedAt.localeCompare(left.updatedAt))
        .slice(0, MAX_SAVED_SOLUTION_SCENARIOS);
      const remoteScenarioIds = new Set(remoteScenarios.map((scenario) => scenario.id));
      const pendingScenarios = this.appState
        .savedSolutionScenarios$()
        .filter((scenario) => this.pendingScenarioIds.has(scenario.id));
      const scenarios = [
        ...pendingScenarios,
        ...remoteScenarios.filter((scenario) => !this.pendingRemovalIds.has(scenario.id)),
      ];

      this.pendingScenarioIds.forEach((scenarioId) => {
        if (remoteScenarioIds.has(scenarioId)) {
          this.pendingScenarioIds.delete(scenarioId);
        }
      });
      this.pendingRemovalIds.forEach((scenarioId) => {
        if (!remoteScenarioIds.has(scenarioId)) {
          this.pendingRemovalIds.delete(scenarioId);
        }
      });
      this.appState.setSavedSolutionScenarios(this.uniqueScenariosById(scenarios));
    } catch {
      // Keep in-session labels visible if the backend is temporarily unavailable.
    }
  }

  private uniqueScenariosById(scenarios: SavedSolutionScenario[]): SavedSolutionScenario[] {
    const scenarioById = new Map<string, SavedSolutionScenario>();
    scenarios.forEach((scenario) => {
      if (!scenarioById.has(scenario.id)) {
        scenarioById.set(scenario.id, scenario);
      }
    });
    return Array.from(scenarioById.values()).slice(0, MAX_SAVED_SOLUTION_SCENARIOS);
  }

  private async writeScenario(scenario: SavedSolutionScenario): Promise<boolean> {
    if (!canPersistSavedScenariosRemotely(this.appState.userTier$())) {
      return false;
    }
    this.pendingScenarioIds.add(scenario.id);
    try {
      await this.backendSession.authenticatedJson<SavedSolutionScenario>(
        `/users/me/saved-scenarios/${encodeURIComponent(scenario.id)}`,
        {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(scenario),
        },
      );
      this.pendingScenarioIds.delete(scenario.id);
      return true;
    } catch {
      this.pendingScenarioIds.delete(scenario.id);
      return false;
    }
  }
}
