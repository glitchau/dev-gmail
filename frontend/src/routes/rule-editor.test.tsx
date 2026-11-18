import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { RuleDetail } from "@/lib/api";
import { describe as describeEvent } from "@/lib/activity";
import { emptyDefinition } from "@/lib/rules";

import { RuleEditorPage } from "./rule-editor";

function json(body: unknown, status = 200) {
  return Promise.resolve(
    new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }),
  );
}

function rule(overrides: Partial<RuleDetail> = {}): RuleDetail {
  const definition = emptyDefinition();
  definition.conditions.senders = ["seek.com.au"];
  definition.conditions.older_than_days = 14;
  return {
    id: 7,
    name: "Old job adverts",
    enabled: true,
    definition,
    query: "from:seek.com.au older_than:14d -is:starred -is:important",
    approved: false,
    approved_at: null,
    pending_count: null,
    created_at: "2026-11-17T00:00:00Z",
    updated_at: "2026-11-17T00:00:00Z",
    last_run_at: null,
    last_run_status: null,
    stats: { runs: 0, acted: 0, bytes: 0 },
    next_run_at: null,
    run_queued: false,
    runs: [],
    ...overrides,
  };
}

const preview = {
  id: 41,
  rule_id: 7,
  trigger: "preview",
  status: "preview",
  query: "q",
  started_at: "2026-11-17T00:00:00Z",
  finished_at: "2026-11-17T00:00:01Z",
  matched: 2,
  acted: 0,
  failed: 0,
  skipped: 0,
  bytes: 0,
  error: null,
  current: true,
  cap: 500,
  items: [
    {
      gmail_id: "a",
      from_email: "jobs@seek.com.au",
      subject: "New jobs",
      received_at: "2026-10-01T00:00:00Z",
      size_bytes: 10_000,
      outcome: "sample",
    },
  ],
};

function mockApi(routes: Record<string, (body: unknown) => unknown>) {
  const posted: { path: string; body: unknown }[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
    const path = String(input).replace(/^\/api/, "");
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    if (init?.method && init.method !== "GET") posted.push({ path, body });
    for (const [pattern, handler] of Object.entries(routes)) {
      if (path === pattern || path.startsWith(pattern + "?")) return json(handler(body));
    }
    return json({ query: "from:seek.com.au older_than:14d", error: null });
  });
  return posted;
}

function renderAt(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/rules/new" element={<RuleEditorPage />} />
          <Route path="/rules/:id" element={<RuleEditorPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("RuleEditorPage", () => {
  afterEach(() => vi.restoreAllMocks());

  it("approves exactly the preview that was shown", async () => {
    let current = rule();
    const posted = mockApi({
      "/rules/7": () => current,
      "/rules/7/preview": () => preview,
      "/rules/7/approve": () => {
        current = rule({ approved: true, approved_at: "2026-11-17T00:00:02Z" });
        return current;
      },
    });
    renderAt("/rules/7");

    expect(await screen.findByText("Not approved")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /run now/i })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Preview" }));
    expect(await screen.findByText("New jobs")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /approve this rule/i }));
    expect(posted.find((p) => p.path === "/rules/7/approve")?.body).toEqual({ preview_run_id: 41 });
    expect(await screen.findByRole("button", { name: /run now/i })).toBeInTheDocument();
  });

  it("shows the count while a preview searches Gmail, then the sample", async () => {
    let polls = 0;
    mockApi({
      "/rules/7": () => rule(),
      "/rules/7/preview": () => ({ ...preview, status: "previewing", matched: 0, items: [] }),
      "/rules/runs/41": () => {
        polls += 1;
        return polls < 2 ? { ...preview, status: "previewing", matched: 1500, items: [] } : preview;
      },
    });
    renderAt("/rules/7");

    await userEvent.click(await screen.findByRole("button", { name: "Preview" }));
    expect(await screen.findByText(/Searching Gmail… 0 emails so far/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /approve this rule/i })).not.toBeInTheDocument();
    expect(
      await screen.findByText(/Searching Gmail… 1,500 emails so far/, {}, { timeout: 3000 }),
    ).toBeInTheDocument();
    expect(await screen.findByText("New jobs", {}, { timeout: 3000 })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /approve this rule/i })).toBeInTheDocument();
  }, 10_000);

  it("asks before a run larger than the cap, then sends the confirmed size", async () => {
    const posted = mockApi({
      "/rules/7": () => rule({ approved: true, approved_at: "2026-11-17T00:00:02Z" }),
      "/rules/7/run": (body) =>
        body && (body as { allow_up_to?: number }).allow_up_to
          ? { started: true, over_cap: false, matched: null, cap: 500 }
          : { started: false, over_cap: true, matched: 1234, cap: 500 },
    });
    renderAt("/rules/7");

    await userEvent.click(await screen.findByRole("button", { name: /run now/i }));
    const dialog = await screen.findByRole("dialog", { name: "Run on all of them?" });
    expect(within(dialog).getAllByText(/1,234/).length).toBeGreaterThan(0);
    await userEvent.click(within(dialog).getByRole("button", { name: /run on 1,234/i }));
    expect(posted.filter((p) => p.path === "/rules/7/run").map((p) => p.body)).toEqual([
      {},
      { allow_up_to: 1234 },
    ]);
  });

  it("starts a new rule from a sender in the analysis", async () => {
    mockApi({});
    renderAt("/rules/new?sender=news%40shop.example");
    expect(await screen.findByLabelText("From")).toHaveValue("news@shop.example");
    expect(screen.getByLabelText("Rule name")).toHaveValue("Mail from news@shop.example");
  });
});

describe("activity wording", () => {
  it("describes a scheduled rule run", () => {
    const text = describeEvent({
      id: 1,
      created_at: "2026-11-17T00:00:00Z",
      actor: "rule",
      action: "rule.run",
      detail: {
        rule: "Old jobs",
        trigger: "schedule",
        status: "done",
        acted: 3,
        bytes: 30_720,
        actions: ["trash"],
      },
    }).text;
    expect(text).toBe('"Old jobs" scheduled run: 3 emails moved to the Bin (30 KB)');
  });
});
