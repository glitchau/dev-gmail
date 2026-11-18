import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { NoRuleTab } from "./analysis-norule";
import { RulesPage } from "./rules";

function json(body: unknown, status = 200) {
  return Promise.resolve(
    new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }),
  );
}

const row = (key: string, count: number) => ({
  key,
  name: "",
  domain: key.split("@")[1],
  count,
  bytes: count * 1000,
  unread_share: 0.5,
  last_received: "2026-11-01T00:00:00Z",
});

function rule(id: number, name: string, senders: string[], actions: string[], extra = {}) {
  return {
    id,
    name,
    enabled: true,
    definition: {
      conditions: { senders, ai_category: null },
      actions,
      label_name: "",
      archive_mode: "bin",
    },
    query: `from:(${senders.join(" OR ")})`,
    approved: true,
    approved_at: "2026-11-01T00:00:00Z",
    pending_count: null,
    created_at: "2026-11-01T00:00:00Z",
    updated_at: "2026-11-01T00:00:00Z",
    last_run_at: null,
    last_run_status: null,
    stats: { runs: 0, acted: 0, bytes: 0 },
    next_run_at: null,
    run_queued: false,
    ...extra,
  };
}

const RULES = [
  rule(1, "Old newsletters", ["@news.example"], ["trash"]),
  rule(2, "Keep (do nothing)", ["mum@example.com"], ["keep"]),
  rule(3, "Receipts", ["billing@shop.example"], ["archive"], { approved: false }),
];

function Where() {
  const location = useLocation();
  return <p data-testid="where">{location.pathname + location.search}</p>;
}

function renderAt(element: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/analysis"]}>
        <Routes>
          <Route path="/analysis" element={element} />
          <Route path="/rules/new" element={<Where />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("Senders without a rule", () => {
  afterEach(() => vi.restoreAllMocks());

  it("shows the coverage, and groups picked senders into Keep or another rule", async () => {
    const posted: { url: string; body: unknown }[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      if (init?.method === "POST") posted.push({ url, body: JSON.parse(String(init.body)) });
      if (url.includes("/analysis/senders/without-rule"))
        return json({
          senders: 10,
          covered: 7,
          total: 3,
          rows: [row("a@x.example", 9), row("b@y.example", 5), row("c@z.example", 2)],
        });
      if (url.endsWith("/rules/keep")) return json(RULES[1]);
      if (url.endsWith("/rules/1/senders")) return json({ ...RULES[0], approved: false });
      if (url.endsWith("/rules")) return json(RULES);
      return json({});
    });
    renderAt(<NoRuleTab />);

    expect(await screen.findByText(/of 10 senders have a rule/)).toBeInTheDocument();
    expect(screen.getByText("3 to go.")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("checkbox", { name: "Pick a@x.example" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Pick b@y.example" }));
    const bar = screen.getByRole("region", { name: "Picked senders" });
    expect(within(bar).getByText("2 picked:")).toBeInTheDocument();
    await userEvent.click(within(bar).getByRole("button", { name: /Keep \(do nothing\)/ }));
    expect(posted.at(-1)).toEqual({
      url: "/api/rules/keep",
      body: { senders: ["a@x.example", "b@y.example"] },
    });
    expect(await screen.findByText(/2 kept as they are/)).toBeInTheDocument();

    // Add one to an existing rule: it then needs approving again.
    await userEvent.click(screen.getByRole("checkbox", { name: "Pick c@z.example" }));
    await userEvent.selectOptions(screen.getByLabelText("Add them to a rule"), "1");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(posted.at(-1)).toEqual({
      url: "/api/rules/1/senders",
      body: { senders: ["c@z.example"] },
    });
    expect(await screen.findByText(/preview and approve it again/)).toBeInTheDocument();
  });

  it("starts one new rule for the picked senders", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.includes("/analysis/senders/without-rule"))
        return json({
          senders: 2,
          covered: 0,
          total: 2,
          rows: [row("a@x.example", 3), row("b@y.example", 1)],
        });
      return json([]);
    });
    renderAt(<NoRuleTab />);
    await userEvent.click(await screen.findByRole("checkbox", { name: "Pick every sender shown" }));
    await userEvent.click(screen.getByRole("button", { name: /New rule for them/ }));
    expect(screen.getByTestId("where").textContent).toBe(
      "/rules/new?sender=a%40x.example&sender=b%40y.example",
    );
  });
});

describe("Rules table", () => {
  afterEach(() => vi.restoreAllMocks());

  it("searches names, senders and actions, and filters by state", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) =>
      json(String(input).endsWith("/rules") ? RULES : []),
    );
    renderAt(<RulesPage />);
    expect(await screen.findByText("3 rules")).toBeInTheDocument();
    const search = screen.getByRole("textbox", { name: "Search rules" });

    await userEvent.type(search, "mum@");
    expect(screen.getByText("1 of 3 rules")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Keep (do nothing)" })).toBeInTheDocument();
    expect(screen.getByText("Never runs: their mail is left as it is.")).toBeInTheDocument();

    await userEvent.clear(search);
    await userEvent.type(search, "archive");
    expect(screen.getByRole("link", { name: "Receipts" })).toBeInTheDocument();

    await userEvent.clear(search);
    await userEvent.selectOptions(screen.getByLabelText("State"), "keep");
    expect(screen.getByText("1 of 3 rules")).toBeInTheDocument();
  });
});
