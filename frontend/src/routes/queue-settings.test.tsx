import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AiPauseControls } from "@/components/ai-pause";
import { GmailConnectionCard } from "@/components/gmail-connection";
import { JobList, JobsIndicator } from "@/components/job-list";
import type { AiPause, Rule } from "@/lib/api";
import { nextMorning, pauseText } from "@/lib/categories";
import type { JobItem } from "@/lib/jobs";
import { nextRunText } from "@/lib/rules";
import { formatInterval, formatWhen } from "@/lib/utils";

function json(body: unknown, status = 200) {
  return Promise.resolve(
    new Response(status === 204 ? null : JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    }),
  );
}

function wrap(node: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>{node}</MemoryRouter>
    </QueryClientProvider>,
  );
}

const waiting = (queue_id: number, place: number, title: string): JobItem => ({
  kind: "action",
  id: 100 + queue_id,
  title,
  detail: "sender a@shop.example",
  status: "queued",
  total: null,
  done: 0,
  skipped: 0,
  failed: 0,
  bytes: 0,
  error: null,
  started_at: "2026-11-18T10:00:00Z",
  finished_at: null,
  can_stop: false,
  stop_requested: false,
  frees_space: false,
  queue_id,
  place,
  ahead: place,
});

const pause: AiPause = {
  paused: null,
  resumes_at: null,
  paused_until: null,
  paused_indefinitely: false,
  hours_enabled: false,
  hours_start: "22:00",
  hours_end: "07:00",
  hours_tz: "UTC",
};

describe("Queue, sync frequency, AI pause and next rule run", () => {
  afterEach(() => vi.restoreAllMocks());

  it("lists the queue in order and moves, cancels and pauses it", async () => {
    const posted: { url: string; body: unknown }[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      if (init?.method === "POST") {
        posted.push({ url, body: init.body ? JSON.parse(String(init.body)) : null });
        return json(null, 204);
      }
      return json({
        running: false,
        queue_paused: false,
        queued: 2,
        jobs: [waiting(1, 1, "Move to Bin"), waiting(2, 2, "Sync")],
      });
    });
    wrap(
      <>
        <JobsIndicator />
        <JobList />
      </>,
    );
    expect(await screen.findByRole("link", { name: /2 queued/ })).toBeInTheDocument();
    expect(screen.getByText("Queued · #1")).toBeInTheDocument();
    expect(screen.getByText("2 waiting in the queue, one runs at a time.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Move “Move to Bin” up" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Move “Sync” down" })).toBeDisabled();

    await userEvent.click(screen.getByRole("button", { name: "Move “Sync” to the front" }));
    await userEvent.click(screen.getAllByRole("button", { name: "Cancel" })[0]!);
    await userEvent.click(screen.getByRole("button", { name: "Pause the queue" }));
    expect(posted).toEqual([
      { url: "/api/queue/2/move", body: { to: "top" } },
      { url: "/api/queue/1/cancel", body: {} },
      { url: "/api/queue/pause", body: {} },
    ]);
  });

  it("pauses the AI categories for an hour, until 7:00 or until resumed, and sets hours", async () => {
    const posted: { url: string; body: unknown }[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      posted.push({ url: String(input), body: init?.body ? JSON.parse(String(init.body)) : null });
      return json({ pause });
    });
    wrap(<AiPauseControls pause={pause} />);
    expect(screen.getByText("Running.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Pause until I resume" }));
    await userEvent.click(screen.getByRole("button", { name: "Pause 1 hour" }));
    fireEvent.change(screen.getByLabelText("From"), { target: { value: "21:30" } });
    await userEvent.click(screen.getByRole("button", { name: "Save hours" }));
    expect(posted[0]).toEqual({ url: "/api/categories/pause", body: { indefinitely: true } });
    const hour = Date.parse((posted[1]!.body as { until: string }).until) - Date.now();
    expect(hour).toBeGreaterThan(3_500_000);
    expect(posted[2]!.url).toBe("/api/categories/hours");
    expect(posted[2]!.body).toMatchObject({ enabled: true, start: "21:30", end: "07:00" });
  });

  it("says why the AI categories are paused", () => {
    expect(pauseText({ ...pause, paused: "paused", paused_indefinitely: true })).toBe(
      "Paused until you resume.",
    );
    const at = new Date();
    at.setHours(at.getHours() + 1);
    expect(pauseText({ ...pause, paused: "until", resumes_at: at.toISOString() })).toMatch(
      /^Paused until (today|tomorrow) at /,
    );
    expect(pauseText({ ...pause, hours_enabled: true })).toBe(
      "Running: inside its hours (22:00 to 07:00).",
    );
    const morning = new Date(nextMorning(new Date(2026, 10, 18, 9, 0)));
    expect([morning.getDate(), morning.getHours()]).toEqual([19, 7]);
  });

  it("says when a rule next runs", () => {
    const now = new Date(2026, 10, 18, 10, 0);
    const base = {
      approved: true,
      enabled: true,
      run_queued: false,
      next_run_at: new Date(2026, 10, 18, 16, 5).toISOString(),
      definition: { actions: ["trash"] },
    } as Rule;
    expect(nextRunText(base, now)).toMatch(/^Next run: today at 0?4:05 pm, after the sync\.$/i);
    expect(nextRunText({ ...base, next_run_at: null }, now)).toMatch(/Automatic runs are off/);
    expect(nextRunText({ ...base, enabled: false }, now)).toMatch(/^Paused/);
    expect(nextRunText({ ...base, run_queued: true }, now)).toMatch(/queue/);
    expect(nextRunText({ ...base, approved: false }, now)).toBeNull();
    const keep = { ...base, definition: { actions: ["keep"] } } as Rule;
    expect(nextRunText(keep, now)).toMatch(/^Never runs/);
    expect(formatWhen(new Date(2026, 10, 19, 6, 30).toISOString(), now)).toMatch(/^tomorrow at /);
    expect([formatInterval(0), formatInterval(1), formatInterval(6), formatInterval(24)]).toEqual([
      "off",
      "every hour",
      "every 6 hours",
      "every day",
    ]);
  });

  it("changes the sync frequency and queues Sync now", async () => {
    const sent: { url: string; method: string; body: unknown }[] = [];
    let status = {
      configured: true,
      connected: true,
      email: "o@gmail.com",
      connected_at: null,
      messages: 3,
      sync_interval_hours: 24,
      sync_interval_choices: [0, 1, 3, 6, 12, 24],
      next_sync_at: new Date(Date.now() + 3_600_000).toISOString(),
      sync_queued: false,
      sync: { state: "idle", last_sync_at: "2026-11-18T00:00:00Z" },
    };
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      if (method !== "GET") sent.push({ url, method, body: JSON.parse(String(init!.body)) });
      if (url.endsWith("/gmail/schedule")) {
        status = { ...status, sync_interval_hours: 6 };
        return json(status);
      }
      if (url.endsWith("/gmail/sync")) {
        status = { ...status, sync_queued: true };
        return json({ started: true, queued: true, ahead: 1 }, 202);
      }
      return json(status);
    });
    wrap(<GmailConnectionCard />);
    const select = await screen.findByRole("combobox");
    expect(
      screen.getByText(/Next sync (today|tomorrow) at .*, then the rules\./),
    ).toBeInTheDocument();
    await userEvent.selectOptions(select, "6");
    await userEvent.click(screen.getByRole("button", { name: /Sync now/ }));
    expect(sent).toEqual([
      { url: "/api/gmail/schedule", method: "PUT", body: { sync_interval_hours: 6 } },
      { url: "/api/gmail/sync", method: "POST", body: { full: false, run_rules: false } },
    ]);
    expect(await screen.findByText("Queued: 1 task ahead of it.")).toBeInTheDocument();
  });

  it("offers to run the rules once Sync now is done, and has Sync and run rules", async () => {
    const sent: unknown[] = [];
    let status = {
      configured: true,
      connected: true,
      email: "o@gmail.com",
      connected_at: null,
      messages: 3,
      sync_interval_hours: 24,
      sync_interval_choices: [0, 24],
      next_sync_at: null,
      sync_queued: false,
      rules_to_run: 2,
      sync: { state: "idle", last_sync_at: "2026-11-18T00:00:00Z" },
    };
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      if (String(input).endsWith("/gmail/sync")) {
        sent.push(JSON.parse(String(init!.body)));
        status = { ...status, sync: { state: "idle", last_sync_at: "2026-11-19T00:00:00Z" } };
        return json({ started: true, queued: false, ahead: null }, 202);
      }
      return json(status);
    });
    wrap(<GmailConnectionCard />);
    await userEvent.click(await screen.findByRole("button", { name: "Sync now" }));
    expect(await screen.findByText(/Run your 2 approved rules now\?/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Run the rules/ }));
    await userEvent.click(screen.getByRole("button", { name: /Sync and run rules/ }));
    expect(sent).toEqual([
      { full: false, run_rules: false },
      { full: false, run_rules: true },
      { full: false, run_rules: true },
    ]);
    expect(screen.queryByText(/approved rules now\?/)).not.toBeInTheDocument();
  });

  it("offers Reconnect Gmail when Google refused the stored sign-in", async () => {
    const sent: string[] = [];
    const assign = vi.fn();
    vi.spyOn(window, "location", "get").mockReturnValue({ ...window.location, assign });
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      if ((init?.method ?? "GET") !== "GET") sent.push(url);
      if (url.endsWith("/gmail/oauth/start")) return json({ url: "https://accounts.example/" });
      return json({
        configured: true,
        connected: true,
        email: "o@gmail.com",
        connected_at: null,
        messages: 3,
        sync_interval_hours: 24,
        sync_interval_choices: [0, 24],
        next_sync_at: null,
        sync_queued: false,
        sync: {
          state: "error",
          last_sync_at: "2026-11-18T00:00:00Z",
          error: "Google refused (400 invalid_grant).",
        },
      });
    });
    wrap(<GmailConnectionCard />);
    expect(
      await screen.findByText(/Google has ended this app's access to Gmail/),
    ).toBeInTheDocument();
    expect(screen.queryByText(/carries on where it stopped/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Reconnect Gmail/ }));
    expect(sent).toEqual(["/api/gmail/oauth/start"]);
    expect(assign).toHaveBeenCalledWith("https://accounts.example/");
  });
});
