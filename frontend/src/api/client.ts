import type {
  AnalyticalBoundsSummary,
  ExportFormat,
  HealthResponse,
  JobRecordResponse,
  ScenarioConfig,
  ScenarioListResponse,
  ScenarioSummary,
  ScenarioValidationResult,
  SubmitSimulationResponse,
  SubmitSweepResponse,
  SweepRequest,
} from "./types";

const API_BASE = "/api/v1";

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });
  if (!resp.ok) {
    const detail = await resp.text().catch(() => resp.statusText);
    throw new Error(`HTTP ${resp.status}: ${detail || resp.statusText}`);
  }
  return (await resp.json()) as T;
}

async function requestText(url: string, init?: RequestInit): Promise<string> {
  const resp = await fetch(url, init);
  if (!resp.ok) {
    const detail = await resp.text().catch(() => resp.statusText);
    throw new Error(`HTTP ${resp.status}: ${detail || resp.statusText}`);
  }
  return await resp.text();
}

export const apiClient = {
  getHealth(): Promise<HealthResponse> {
    return requestJson<HealthResponse>(`${API_BASE}/health`);
  },

  listScenarios(): Promise<ScenarioListResponse> {
    return requestJson<ScenarioListResponse>(`${API_BASE}/scenarios`);
  },

  getScenario(scenarioId: string): Promise<ScenarioConfig> {
    return requestJson<ScenarioConfig>(`${API_BASE}/scenarios/${encodeURIComponent(scenarioId)}`);
  },

  getScenarioYaml(scenarioId: string): Promise<string> {
    return requestText(
      `${API_BASE}/scenarios/${encodeURIComponent(scenarioId)}?format=yaml`
    );
  },

  validateScenarioRaw(rawText: string): Promise<ScenarioValidationResult> {
    return requestJson<ScenarioValidationResult>(`${API_BASE}/scenarios/validate`, {
      method: "POST",
      body: JSON.stringify({ raw: rawText }),
    });
  },

  createCustomScenario(
    config: ScenarioConfig,
    overwrite = false
  ): Promise<ScenarioSummary> {
    const qs = overwrite ? "?overwrite=true" : "";
    return requestJson<ScenarioSummary>(`${API_BASE}/scenarios/custom${qs}`, {
      method: "POST",
      body: JSON.stringify(config),
    });
  },

  updateCustomScenario(
    scenarioId: string,
    config: ScenarioConfig
  ): Promise<ScenarioSummary> {
    return requestJson<ScenarioSummary>(
      `${API_BASE}/scenarios/custom/${encodeURIComponent(scenarioId)}`,
      {
        method: "PUT",
        body: JSON.stringify(config),
      }
    );
  },

  deleteCustomScenario(
    scenarioId: string
  ): Promise<{ id: string; deleted: boolean }> {
    return requestJson<{ id: string; deleted: boolean }>(
      `${API_BASE}/scenarios/custom/${encodeURIComponent(scenarioId)}`,
      {
        method: "DELETE",
      }
    );
  },

  computeBounds(config: ScenarioConfig): Promise<AnalyticalBoundsSummary> {
    return requestJson<AnalyticalBoundsSummary>(`${API_BASE}/analytics/bounds`, {
      method: "POST",
      body: JSON.stringify(config),
    });
  },

  runSimulation(config: ScenarioConfig): Promise<SubmitSimulationResponse> {
    return requestJson<SubmitSimulationResponse>(`${API_BASE}/simulations/run`, {
      method: "POST",
      body: JSON.stringify(config),
    });
  },

  runSweep(req: SweepRequest): Promise<SubmitSweepResponse> {
    return requestJson<SubmitSweepResponse>(`${API_BASE}/sweeps/run`, {
      method: "POST",
      body: JSON.stringify(req),
    });
  },

  getJob(jobId: string): Promise<JobRecordResponse> {
    return requestJson<JobRecordResponse>(`${API_BASE}/jobs/${encodeURIComponent(jobId)}`);
  },

  cancelJob(jobId: string): Promise<{ job_id: string; status: string }> {
    return requestJson<{ job_id: string; status: string }>(
      `${API_BASE}/jobs/${encodeURIComponent(jobId)}`,
      { method: "DELETE" }
    );
  },

  fetchJobExportText(jobId: string, format: ExportFormat): Promise<string> {
    return requestText(
      `${API_BASE}/jobs/${encodeURIComponent(jobId)}/export?format=${encodeURIComponent(format)}`
    );
  },
};

export function triggerTextDownload(
  content: string,
  filename: string,
  mimeType: string
): void {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
