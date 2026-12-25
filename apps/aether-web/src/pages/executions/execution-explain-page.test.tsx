/**
 * Workstream E: one action's runtime story. Attempts render in retry order
 * with their grades, a partial cost total says so, gaps render, and an
 * unavailable read shows a reason rather than an empty page.
 */
import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { ThemeProvider } from "@aether/ui";
import { ExecutionExplainPage } from "./execution-explain-page";

vi.mock("@aether/ui", async () => ({
  ...await vi.importActual<typeof import("@aether/ui")>("@aether/ui"),
  useCapabilities: () => ({ capabilities: { feature_flags: {} }, buildInfo: null, loading: false, error: null, refresh: vi.fn() }),
}));

const state = vi.hoisted(() => ({
  result: { data: undefined as unknown, isLoading: false, error: null as unknown },
  calls: [] as Array<[string | undefined, string | undefined]>,
}));

// The list of the whole run reads its own answer and has its own test (pages/agent-work).
vi.mock("@aether-app/features/agent-work", () => ({ AgentRunsSection: () => null }));
vi.mock("@aether-app/features/executions", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@aether-app/features/executions")>();
  return {
    ...actual,
    useExecutionExplain: (actionId?: string, run?: string) => {
      state.calls.push([actionId, run]);
      return state.result;
    },
  };
});

const T14 = {
  state: "partial",
  reason: "source_unavailable",
  action: { action_id: "exec-1", workflow_run_id: "run-1", status: "completed", grade: "observed" },
  agent: {
    agent_id: "agent-1",
    instances: [],
    creator: { id: "user-2", grade: "declared" },
    owner: { id: "org-1", grade: "declared" },
    operator: { id: "user-7", grade: "observed" },
    parent: { id: null, grade: "unavailable" },
  },
  request_origin: { principal_id: "user-7", installation: null, grade: "observed" },
  attempts: [
    {
      invocation_id: "inv-local", requested_model: "fast", provider: "apple", model: "on-device",
      model_version: null, compute_site: "device", routing_reason: null, status: "timeout",
      cost: null, currency: null, client_report: "unmatched", executing_installation: null,
      grades: { compute_site: "declared", model: "declared", model_version: "unavailable", status: "declared", cost: "unavailable" },
    },
    {
      invocation_id: "inv-cloud", requested_model: "fast", provider: "openai", model: "gpt-x",
      model_version: "2026-11-01", compute_site: "cloud", routing_reason: "local_timeout", status: "success",
      cost: "0.012", currency: "USD", client_report: "none", executing_installation: null,
      grades: { compute_site: "observed", model: "observed", model_version: "observed", status: "observed", cost: "observed" },
    },
  ],
  cost_total: null,
  total_state: "partial",
  known_cost_by_currency: { USD: "0.012" },
  grant: { delegation_id: null, state: "unavailable", grade: "unavailable" },
  outcome: { outcome_ids: [], grade: "unavailable" },
  gaps: [{ code: "source_unavailable", source: "delegation" }],
  snapshot: { read_at: "2026-12-02T00:00:00+00:00", sources: {} },
};

function renderAt(path: string) {
  return render(
    <ThemeProvider>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/executions/:actionId" element={<ExecutionExplainPage />} />
        </Routes>
      </MemoryRouter>
    </ThemeProvider>,
  );
}

describe("ExecutionExplainPage", () => {
  it("reads the action and run from the URL", () => {
    state.result = { data: T14, isLoading: false, error: null };
    state.calls = [];
    renderAt("/executions/exec-1?run=run-1");
    expect(state.calls.at(-1)).toEqual(["exec-1", "run-1"]);
  });

  it("renders attempts in order with their grades", () => {
    state.result = { data: T14, isLoading: false, error: null };
    renderAt("/executions/exec-1?run=run-1");
    const rows = screen.getAllByTestId("explain-attempt");
    expect(rows).toHaveLength(2);
    expect(within(rows[0]!).getByText("inv-local")).toBeTruthy();
    expect(within(rows[0]!).getByText("device")).toBeTruthy();
    expect(within(rows[0]!).getAllByText("declared").length).toBeGreaterThan(0);
    expect(within(rows[1]!).getByText("inv-cloud")).toBeTruthy();
    expect(within(rows[1]!).getByText(/0\.012 USD/)).toBeTruthy();
  });

  it("shows the provider's own answer, a loaded file and a model nobody named", () => {
    const base = T14.attempts[1]!;
    const data = { ...T14, attempts: [
      { ...base, wire_protocol: "openai_chat_completions", provider_response_id: "chatcmpl-7", finish_reason: "length" },
      { ...base, invocation_id: "inv-file", artifact_digest: "sha256:a1", artifact_format: "gguf", quantization: "q4_k_m",
        model_file: { state: "matched", external_id: "Qwen/Qwen3-8B-GGUF", revision: "b968826", file: "q4.gguf" } },
      { ...base, invocation_id: "inv-silent", model: null, grades: { ...base.grades, model: "unavailable" } },
    ] };
    state.result = { data, isLoading: false, error: null };
    renderAt("/executions/exec-1?run=run-1");
    const [answered, local, silent] = screen.getAllByTestId("explain-attempt");
    expect(answered).toHaveTextContent("chatcmpl-7");
    expect(answered).toHaveTextContent("openai_chat_completions");
    expect(answered).toHaveTextContent("length");
    expect(local).toHaveTextContent("Qwen/Qwen3-8B-GGUF at revision b968826 lists this exact file (q4.gguf)");
    expect(local).toHaveTextContent("gguf, q4_k_m");
    // 64 characters without a space would push a phone page sideways.
    expect(within(local!).getByText("sha256:a1")).toHaveClass("break-all");
    // The provider alone must not read as a model that answered.
    expect(silent).not.toHaveTextContent("openai");
  });

  it("shows who asked, from which device, where each call ran and what it retried", () => {
    const device = { installation_id: "inst-a", platform: "ios", state: "registered" };
    const data = {
      ...T14,
      request_origin: { principal_id: "user-7", installation: { ...device, grade: "observed" }, grade: "observed" },
      attempts: [
        { ...T14.attempts[0]!, executing_installation: { ...device, grade: "declared" } },
        { ...T14.attempts[1]!, retry_of_invocation_id: "inv-local", grades: { ...T14.attempts[1]!.grades, retry_of_invocation_id: "observed" } },
      ],
    };
    state.result = { data, isLoading: false, error: null };
    renderAt("/executions/exec-1?run=run-1");
    const origin = screen.getByTestId("explain-origin").textContent;
    expect(origin).toMatch(/Requested by\s*user-7\s*observed/);
    expect(origin).toMatch(/Requested from\s*inst-a \(ios, registered\)\s*observed/);
    const rows = screen.getAllByTestId("explain-attempt");
    expect(rows[0]!.textContent).toMatch(/Ran on device\s*inst-a \(ios, registered\)\s*declared/);
    expect(rows[1]!.textContent).toMatch(/Retry of\s*inv-local\s*observed/);
  });

  it.each([
    [{ state: "listed", listed_model: "openai/gpt-oss-120b", revision: null }, /lists it as openai\/gpt-oss-120b\. The revision it served is not known/],
    [{ state: "matched", listed_model: null, revision: "abc", license: null }, /revision abc, licence unknown/],
  ])("says what the model listing said that day (%#)", (model_record, said) => {
    state.result = { data: { ...T14, attempts: [{ ...T14.attempts[1]!, model_record }] }, isLoading: false, error: null };
    renderAt("/executions/exec-1?run=run-1");
    expect(screen.getByTestId("explain-attempt").textContent).toMatch(said);
  });

  it.each([{ state: "unknown" }, { state: "unavailable" }, null])("says nothing about a model no listing names (%#)", (model_record) => {
    state.result = { data: { ...T14, attempts: [{ ...T14.attempts[1]!, model_record }] }, isLoading: false, error: null };
    renderAt("/executions/exec-1?run=run-1");
    expect(screen.getByTestId("explain-attempt").textContent).not.toMatch(/Model listing/);
  });

  it("keeps a conflicting client report beside the server's values, not in place of them", () => {
    const data = {
      ...T14,
      attempts: [{
        ...T14.attempts[1]!,
        client_report: "matched",
        client_reported: { model: "gpt-y", status: "success", estimated_cost: "0.5", currency: "USD", grade: "declared" },
      }],
    };
    state.result = { data, isLoading: false, error: null };
    renderAt("/executions/exec-1?run=run-1");
    const row = screen.getByTestId("explain-attempt").textContent;
    expect(row).toMatch(/openai \/ gpt-x\s*observed/);
    expect(row).toMatch(/Client reported\s*model: gpt-y · status: success · estimated cost: 0\.5 · currency: USD\s*declared/);
  });

  it("says a partial total is partial instead of showing a number", () => {
    state.result = { data: T14, isLoading: false, error: null };
    renderAt("/executions/exec-1?run=run-1");
    expect(screen.getByTestId("explain-total").textContent).toMatch(/partial/i);
    expect(screen.getByTestId("explain-total").textContent).toMatch(/0\.012 USD known/);
  });

  it("renders gaps", () => {
    state.result = { data: T14, isLoading: false, error: null };
    renderAt("/executions/exec-1?run=run-1");
    expect(screen.getByTestId("explain-gaps").textContent).toMatch(/source_unavailable/);
    expect(screen.getByTestId("explain-gaps").textContent).toMatch(/delegation/);
  });

  it("shows a reason when the read is unavailable, not an empty page", () => {
    state.result = { data: undefined, isLoading: false, error: new Error("503") };
    renderAt("/executions/exec-1?run=run-1");
    expect(screen.getByRole("alert").textContent).toMatch(/could not be read/i);
  });

  it("says no model calls were recorded when an action has none", () => {
    const empty = { ...T14, state: "complete", reason: null, attempts: [], total_state: "no_attempts", known_cost_by_currency: {}, gaps: [] };
    state.result = { data: empty, isLoading: false, error: null };
    renderAt("/executions/exec-1?run=run-1");
    expect(screen.queryAllByTestId("explain-attempt")).toHaveLength(0);
    expect(screen.getByText("No model calls are recorded for this action.")).toBeTruthy();
    expect(screen.getByTestId("explain-total").textContent).toMatch(/No model calls recorded\./);
  });

  it("shows a loading state while the read is in flight", () => {
    state.result = { data: undefined, isLoading: true, error: null };
    renderAt("/executions/exec-1?run=run-1");
    expect(screen.queryAllByTestId("explain-attempt")).toHaveLength(0);
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByRole("status")).toBeTruthy();
  });

  it("asks for a run when none is given", () => {
    state.result = { data: undefined, isLoading: false, error: null };
    renderAt("/executions/exec-1");
    expect(screen.getByRole("alert").textContent).toMatch(/run/i);
  });
});
