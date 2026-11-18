import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AiCategoriesCard } from "@/components/ai-categories";
import { SavedViews } from "@/components/saved-views";
import { ShortcutsHelp, useShortcuts } from "@/lib/shortcuts";

import { AnalysisPage } from "./analysis";

function json(body: unknown, status = 200) {
  return Promise.resolve(
    new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }),
  );
}

function wrap(ui: React.ReactNode, path = "/") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

const status = {
  categories: [
    { key: "job-advert", name: "Job advert", hint: "Job alerts" },
    { key: "bill", name: "Bill", hint: "" },
  ],
  version: "v1",
  worker_connected: true,
  worker_last_seen: new Date().toISOString(),
  worker_model: "qwen2.5:7b",
  classified: 40,
  remaining: 60,
  messages: 100,
  pause: {
    paused: null,
    resumes_at: null,
    paused_until: null,
    paused_indefinitely: false,
    hours_enabled: false,
    hours_start: "22:00",
    hours_end: "07:00",
    hours_tz: "UTC",
  },
};

function Shell() {
  const shortcuts = useShortcuts();
  const location = useLocation();
  return (
    <>
      <p>at {location.pathname}</p>
      <input aria-label="Search" data-shortcut="search" />
      <ShortcutsHelp open={shortcuts.help} onClose={shortcuts.closeHelp} />
    </>
  );
}

describe("Phase 5", () => {
  afterEach(() => vi.restoreAllMocks());

  it("moves between pages and to the search box from the keyboard", async () => {
    wrap(
      <Routes>
        <Route path="*" element={<Shell />} />
      </Routes>,
    );
    await userEvent.keyboard("ga");
    expect(screen.getByText("at /analysis")).toBeInTheDocument();
    await userEvent.keyboard("ge");
    expect(screen.getByText("at /archive")).toBeInTheDocument();

    await userEvent.keyboard("/");
    const box = screen.getByLabelText("Search");
    expect(box).toHaveFocus();
    await userEvent.keyboard("gs"); // typing: not a shortcut
    expect(screen.getByText("at /archive")).toBeInTheDocument();
    expect(box).toHaveValue("gs");

    box.blur();
    await userEvent.keyboard("?");
    expect(screen.getByRole("dialog", { name: "Keyboard shortcuts" })).toBeInTheDocument();
  });

  it("shows the worker key once and saves the edited list", async () => {
    const sent: { url: string; method: string; body: unknown }[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      if (method !== "GET")
        sent.push({ url, method, body: init?.body ? JSON.parse(String(init.body)) : null });
      if (url.endsWith("/categories/token")) return json({ token: "mtw_secret" });
      return json(status);
    });
    wrap(<AiCategoriesCard />);
    expect(await screen.findByText("Worker running")).toBeInTheDocument();
    expect(screen.getByText(/60 still to do/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /make a new worker key/i }));
    const dialog = await screen.findByRole("dialog", { name: "The worker key" });
    expect(within(dialog).getByText("mtw_secret")).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Done" }));

    await userEvent.click(screen.getByRole("button", { name: "Remove Bill" }));
    expect(screen.getByText(/categorises every email again/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /save the list/i }));
    expect(sent.find((s) => s.method === "PUT")?.body).toEqual({
      categories: [{ key: "job-advert", name: "Job advert", hint: "Job alerts" }],
    });
  });

  it("opens and saves views", async () => {
    const posted: unknown[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation((_input, init) => {
      if (init?.method === "POST") {
        posted.push(JSON.parse(String(init.body)));
        return json({ id: 2, kind: "search", name: "Big", params: { query: "larger:10M" } }, 201);
      }
      return json([{ id: 1, kind: "search", name: "Old jobs", params: { query: "from:seek" } }]);
    });
    const opened: Record<string, string>[] = [];
    wrap(
      <SavedViews kind="search" current={{ query: "larger:10M" }} onOpen={(p) => opened.push(p)} />,
    );
    await userEvent.click(await screen.findByRole("button", { name: "Old jobs" }));
    expect(opened).toEqual([{ query: "from:seek" }]);
    await userEvent.click(screen.getByRole("button", { name: /save this view/i }));
    await userEvent.type(screen.getByLabelText("Name for this view"), "Big{Enter}");
    expect(posted).toEqual([{ kind: "search", name: "Big", params: { query: "larger:10M" } }]);
  });

  it("unsubscribes in one click, closing the tab it opened", async () => {
    const tab = { opener: {}, close: vi.fn(), location: { href: "" } };
    vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
    const posted: unknown[] = [];
    const seek = {
      key: "news@shop.example",
      name: "Shop",
      count: 9,
      bytes: 90_000,
      unread: 9,
      unread_share: 1,
      last_received: "2026-11-16T00:00:00Z",
      last_read: null,
      unsubscribe_url: "https://shop.example/unsub",
      unsubscribe_status: null,
      unsubscribed_at: null,
      sent_since: 0,
    };
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      if (url.endsWith("/actions/unsubscribe")) {
        posted.push(JSON.parse(String(init?.body)));
        return json({ method: "one_click", status: "done", url: null, detail: "" });
      }
      if (url.endsWith("/gmail/status"))
        return json({
          configured: true,
          connected: true,
          email: "o@gmail.com",
          connected_at: null,
          messages: 9,
          sync_interval_hours: 24,
          sync: { state: "idle", last_sync_at: "2026-11-17T00:00:00Z" },
        });
      if (url.includes("/analysis/senders") || url.includes("/analysis/unsubscribe"))
        return json([seek]);
      return json({
        messages: 9,
        bytes: 0,
        unread: 0,
        with_attachments: 0,
        by_category: [],
        by_year: [],
      });
    });
    wrap(<AnalysisPage />);
    // Not on the Senders tab (D-042): only on the Unsubscribe tab.
    expect(await screen.findByText("news@shop.example")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Unsubscribe from news@shop.example" }),
    ).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: "Unsubscribe" }));
    await userEvent.click(
      await screen.findByRole("button", { name: "Unsubscribe from news@shop.example" }),
    );
    expect(posted).toEqual([{ from_email: "news@shop.example" }]);
    await vi.waitFor(() => expect(tab.close).toHaveBeenCalled());
    expect(tab.opener).toBeNull();
    expect(tab.location.href).toBe("");
  });
});
