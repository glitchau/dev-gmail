import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { JobList, JobsIndicator } from "@/components/job-list";
import { describe as describeEvent } from "@/lib/activity";
import { formatDuration, progressOf, remainingSeconds, type JobItem } from "@/lib/jobs";

import { StatsPage } from "./stats";

function json(body: unknown, status = 200) {
  return Promise.resolve(
    new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }),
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

const job = (extra: Partial<JobItem> = {}): JobItem => ({
  kind: "action",
  id: 7,
  title: "Move to Bin",
  detail: "sender news@shop.example",
  status: "running",
  total: 1000,
  done: 250,
  skipped: 0,
  failed: 0,
  bytes: 5_000_000,
  error: null,
  started_at: new Date(Date.now() - 60_000).toISOString(),
  finished_at: null,
  can_stop: true,
  stop_requested: false,
  frees_space: true,
  queue_id: null,
  place: null,
  ahead: null,
  ...extra,
});

describe("Background jobs and stats", () => {
  afterEach(() => vi.restoreAllMocks());

  it("shows a running job's progress and stops it", async () => {
    const posted: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      if (init?.method === "POST") {
        posted.push(url);
        return json({ ...job(), stop_requested: true });
      }
      if (url.includes("/jobs"))
        return json({
          running: true,
          jobs: [
            job(),
            job({
              kind: "rule",
              id: 3,
              title: "Rule “Old jobs”",
              detail: "daily run",
              status: "done",
              total: 12,
              done: 12,
              can_stop: false,
              bytes: 0,
            }),
          ],
        });
      return json({}, 404);
    });
    wrap(
      <>
        <JobsIndicator />
        <JobList />
      </>,
    );
    expect(
      await screen.findByRole("link", { name: /Move to Bin running, 25%/ }),
    ).toBeInTheDocument();
    expect(screen.getByText(/250 of 1,000 moved to the Bin/)).toBeInTheDocument();
    expect(screen.getByText(/4\.8 MB freed/)).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: /Move to Bin: 25%/ })).toBeInTheDocument();
    expect(screen.getByText("Rule “Old jobs”")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Stop" })).toHaveLength(1);
    await userEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(posted).toEqual(["/api/mail/jobs/7/stop"]);
    expect(await screen.findByText(/Stopping after this batch/)).toBeInTheDocument();
  });

  it("estimates progress and time left", () => {
    const now = Date.parse("2026-11-18T10:10:00Z");
    const half = job({ started_at: "2026-11-18T10:00:00Z", done: 500 });
    expect(progressOf(half)).toBe(0.5);
    expect(remainingSeconds(half, now)).toBe(600);
    expect(formatDuration(600)).toBe("about 10 min");
    expect(progressOf(job({ total: null }))).toBeNull();
  });

  it("describes one-off actions in the activity log", () => {
    const event = {
      id: 1,
      created_at: "2026-11-18T10:00:00Z",
      actor: "matt",
      action: "mail.action",
      detail: {
        actions: ["trash"],
        scope: "domain shop.example",
        status: "stopped",
        done: 200,
        requested: 900,
        bytes: 2048,
      },
    };
    expect(describeEvent(event).text).toBe(
      "200 emails moved to the Bin (domain shop.example), 2.0 KB, stopped by you after 200 of 900",
    );
  });

  it("shows the stats", async () => {
    const months = Array.from({ length: 12 }, (_, i) => ({
      month: `2026-${String(i + 1).padStart(2, "0")}`,
      binned: i === 10 ? 40 : 0,
      archived: i === 10 ? 3 : 0,
      freed_bytes: i === 10 ? 3_145_728 : 0,
    }));
    vi.spyOn(globalThis, "fetch").mockImplementation(() =>
      json({
        since: "2026-11-01T00:00:00Z",
        binned: { emails: 40, bytes: 2_097_152 },
        binned_by: {
          rules: { emails: 30, bytes: 1_048_576 },
          one_off: { emails: 10, bytes: 1_048_576 },
          archived: { emails: 2, bytes: 1_048_576 },
        },
        freed: { emails: 42, bytes: 3_145_728 },
        in_bin_bytes: 1_048_576,
        archive: {
          emails: 3,
          bytes: 1_572_864,
          attachments: 4,
          attachment_bytes: 1_048_576,
          by_rules: 1,
          restored: 1,
        },
        tidied: { labelled: 5, marked_read: 6, out_of_inbox: 7 },
        rules: {
          runs: 9,
          automatic_runs: 8,
          top: [{ id: 1, name: "Old jobs", runs: 9, emails: 30, bytes: 1_048_576 }],
        },
        unsubscribed: 2,
        biggest: {
          what: "Rule “Old jobs”",
          emails: 30,
          bytes: 1_048_576,
          at: "2026-11-02T00:00:00Z",
        },
        mailbox: { emails: 1000, bytes: 9_437_184 },
        cleared_share: 0.25,
        months,
      }),
    );
    wrap(<StatsPage />);
    expect(await screen.findByText("3.0 MB")).toBeInTheDocument();
    expect(screen.getByText(/1\.0 MB of it is still in the Bin/)).toBeInTheDocument();
    expect(screen.getByText("25%")).toBeInTheDocument();
    expect(screen.getByText("40 directly, 2 after archiving")).toBeInTheDocument();
    expect(screen.getByText("9 runs, 8 of them automatic.")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Cleared per month" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show as table" }));
    expect(screen.getByRole("cell", { name: "2026-11" })).toBeInTheDocument();
  });
});
