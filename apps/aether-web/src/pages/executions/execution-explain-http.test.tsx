/**
 * The page over HTTP: the API wraps its answer in { data, status, ... }, and the
 * page must read the explanation inside it. No hook or client is replaced here.
 */
import { afterAll, beforeAll, expect, it, vi } from "vitest";
import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";
import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { ThemeProvider } from "@aether/ui";
import { ExecutionExplainPage } from "./execution-explain-page";
import fixture from "../../../../../tests/fixtures/runtime/explain-v1.json";

vi.mock("@aether/ui", async () => ({
  ...await vi.importActual<typeof import("@aether/ui")>("@aether/ui"),
  useCapabilities: () => ({ capabilities: { feature_flags: {} }, buildInfo: null, loading: false, error: null, refresh: vi.fn() }),
}));

const server = setupServer(
  http.get("http://localhost:8000/v1/agent/agents/work", () => HttpResponse.json({
    data: { state: "not_found", runs: [], gaps: [], next_before: null },
  })),
  http.get("http://localhost:8000/v1/executions/:actionId/explain", () => HttpResponse.json({
    data: fixture, status: "success", timestamp: "2026-12-02T00:00:00Z", meta: { request_id: "r-1" },
  })),
);
beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterAll(() => server.close());

it("shows the attempts of a real API response", async () => {
  render(
    <ThemeProvider>
      <MemoryRouter initialEntries={["/executions/exec-1?run=run-1"]}>
        <Routes>
          <Route path="/executions/:actionId" element={<ExecutionExplainPage />} />
        </Routes>
      </MemoryRouter>
    </ThemeProvider>,
  );
  expect(await screen.findAllByTestId("explain-attempt")).toHaveLength(fixture.attempts.length);
  expect(screen.queryByRole("alert")).toBeNull();
});
