import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AnalysisPage } from "./analysis";

function json(body: unknown, status = 200) {
  return Promise.resolve(
    new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }),
  );
}

const connected = {
  configured: true,
  connected: true,
  email: "owner@gmail.com",
  connected_at: "2026-11-17T01:00:00Z",
  messages: 4,
  sync_interval_hours: 24,
  sync: {
    state: "idle",
    kind: "full",
    done: 4,
    total: 4,
    error: null,
    started_at: null,
    last_sync_at: "2026-11-17T01:05:00Z",
    last_full_sync_at: "2026-11-17T01:05:00Z",
  },
};

const seek = {
  key: "jobs@seek.com.au",
  name: "Seek",
  count: 4,
  bytes: 40_000,
  unread: 3,
  unread_share: 0.75,
  last_received: "2026-11-16T00:00:00Z",
  last_read: "2026-11-10T00:00:00Z",
  unsubscribe_url: "https://seek.com.au/unsub",
};

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <AnalysisPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("AnalysisPage", () => {
  afterEach(() => vi.restoreAllMocks());

  it("asks to connect Gmail first", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(() =>
      json({ ...connected, connected: false, sync: null }),
    );
    renderPage();
    expect(await screen.findByText("Connect Gmail to see this")).toBeInTheDocument();
  });

  it("bins a sender only after the preview is confirmed, with the previewed count", async () => {
    const posted: { url: string; body: unknown }[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      if (init?.method === "POST") posted.push({ url, body: JSON.parse(String(init.body)) });
      if (url.endsWith("/gmail/status")) return json(connected);
      if (url.includes("/analysis/summary"))
        return json({
          messages: 4,
          bytes: 40_000,
          unread: 3,
          with_attachments: 0,
          oldest: null,
          newest: null,
          by_category: [],
          by_year: [],
        });
      if (url.includes("/analysis/senders")) return json([seek]);
      if (url.endsWith("/bin-sender/preview"))
        return json({ count: 3, bytes: 30_000, starred_kept: 1 });
      if (url.endsWith("/bin-sender")) return json({ binned: 3, bytes: 30_000, failed: 0 });
      return json({});
    });
    renderPage();

    await userEvent.click(await screen.findByRole("button", { name: /move all from jobs@seek/i }));
    const dialog = await screen.findByRole("dialog", { name: "Move to the Bin?" });
    expect(await within(dialog).findByText(/starred emails are kept/)).toBeInTheDocument();
    expect(posted.some((p) => p.url.endsWith("/bin-sender"))).toBe(false);

    await userEvent.click(within(dialog).getByRole("button", { name: /move 3 to bin/i }));
    expect(await within(dialog).findByText(/Moved 3 emails/)).toBeInTheDocument();
    expect(posted.find((p) => p.url.endsWith("/bin-sender"))?.body).toEqual({
      from_email: "jobs@seek.com.au",
      expected_count: 3,
    });
  });
});
