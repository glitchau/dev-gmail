import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { describe as describeEvent } from "@/lib/activity";
import { filterParams, NO_FILTERS } from "@/lib/archive";

import { ArchivePage } from "./archive";
import { ArchiveMessagePage } from "./archive-message";
import { ArchiveNewPage } from "./archive-new";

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

const found = (id: string, extra: object = {}) => ({
  gmail_id: id,
  from_name: "Shop",
  from_email: "billing@shop.example",
  subject: `Invoice ${id}`,
  received_at: "2023-11-14T10:00:00Z",
  size_bytes: 30_000,
  has_attachments: true,
  is_starred: false,
  archived: false,
  gmail_action: null,
  ...extra,
});

const detail = {
  id: 7,
  gmail_id: "inv1",
  from_name: "Shop",
  from_email: "billing@shop.example",
  subject: "Invoice March",
  received_at: "2023-11-14T10:00:00Z",
  size_bytes: 30_000,
  has_attachments: true,
  label_names: ["Inbox", "Receipts"],
  archived_at: "2026-11-17T02:00:00Z",
  source: "manual",
  gmail_action: "binned",
  restored_at: null,
  to_addrs: "owner@gmail.com",
  cc_addrs: "",
  label_ids: ["INBOX"],
  sha256: "ab",
  path: "2023/11/inv1.eml",
  has_html: true,
  text: "Café invoice",
  text_cut: false,
  attachments: [
    { id: 1, filename: "", content_type: "image/png", size_bytes: 64, inline: true },
    {
      id: 2,
      filename: "Résumé.pdf",
      content_type: "application/pdf",
      size_bytes: 9000,
      inline: false,
    },
  ],
  restored_gmail_id: null,
  restored_how: null,
  job_id: 1,
  rule_run_id: null,
};

function renderAt(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/archive" element={<ArchivePage />} />
          <Route path="/archive/new" element={<ArchiveNewPage />} />
          <Route path="/archive/:id" element={<ArchiveMessagePage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("Archive", () => {
  afterEach(() => vi.restoreAllMocks());

  it("searches, keeps already-archived emails unticked, and archives the ticked ones", async () => {
    const posted: { url: string; body: unknown }[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      if (init?.method === "POST") posted.push({ url, body: JSON.parse(String(init.body)) });
      if (url.endsWith("/gmail/status")) return json(connected);
      if (url.includes("/views")) return json([]);
      if (url.endsWith("/archive/search"))
        return json({
          query: "from:shop.example",
          total: 3,
          more: false,
          cap: 500,
          items: [
            found("a"),
            found("b", { is_starred: true }),
            found("c", { archived: true, gmail_action: "kept" }),
          ],
        });
      if (url.endsWith("/archive/jobs"))
        return json({ id: 5, status: "running", requested: 2, done: 0 }, 202);
      if (url.endsWith("/archive/jobs/5"))
        return json({
          id: 5,
          status: "done",
          mode: "bin",
          label_name: "",
          query: "from:shop.example",
          requested: 2,
          done: 2,
          skipped: 0,
          failed: 0,
          bytes: 60_000,
          failures: [],
          error: null,
          started_at: "2026-11-17T02:00:00Z",
          finished_at: "2026-11-17T02:01:00Z",
        });
      return json({});
    });
    renderAt("/archive/new?q=from%3Ashop.example");

    expect(await screen.findByText("Invoice a")).toBeInTheDocument();
    expect(posted[0]?.body).toEqual({ query: "from:shop.example" });
    expect(screen.getByRole("checkbox", { name: "Select Invoice c" })).not.toBeChecked();
    await userEvent.click(screen.getByRole("checkbox", { name: "Select Invoice b" }));

    await userEvent.click(screen.getByRole("button", { name: /archive 1/i }));
    expect(posted.find((p) => p.url.endsWith("/archive/jobs"))?.body).toEqual({
      ids: ["a"],
      mode: "bin",
      label_name: "",
      query: "from:shop.example",
    });
    expect(await screen.findByText(/2 emails archived/)).toBeInTheDocument();
  });

  it("shows the email in a sandboxed frame and its attachments as downloads", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) =>
      String(input).endsWith("/archive/messages/7") ? json(detail) : json({}),
    );
    renderAt("/archive/7");

    const frame = await screen.findByTitle("Email content");
    expect(frame).toHaveAttribute("src", "/api/archive/messages/7/html");
    expect(frame.getAttribute("sandbox")).toBe("allow-popups allow-popups-to-escape-sandbox");
    const attachments = screen.getByRole("list", { name: "Attachments" });
    expect(within(attachments).getAllByRole("link")).toHaveLength(1); // not the inline image
    expect(within(attachments).getByRole("link")).toHaveAttribute(
      "href",
      "/api/archive/messages/7/attachments/2",
    );
    await userEvent.click(screen.getByRole("tab", { name: "Plain text" }));
    expect(screen.getByText("Café invoice")).toBeInTheDocument();
  });

  it("asks before putting an email back into Gmail", async () => {
    const posted: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      if (init?.method === "POST") {
        posted.push(url);
        return json({ how: "untrash", gmail_id: "inv1" });
      }
      return url.endsWith("/archive/messages/7") ? json(detail) : json({});
    });
    renderAt("/archive/7");
    await userEvent.click(await screen.findByRole("button", { name: /put back into gmail/i }));
    expect(posted).toEqual([]);
    const dialog = screen.getByRole("dialog", { name: "Put back into Gmail?" });
    await userEvent.click(within(dialog).getByRole("button", { name: /put back/i }));
    expect(await within(dialog).findByText(/taken out/)).toBeInTheDocument();
    expect(posted).toEqual(["/api/archive/messages/7/restore"]);
  });

  it("downloads exactly what the filters show", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.includes("/archive/summary"))
        return json({
          messages: 1,
          bytes: 30_000,
          attachments: 1,
          oldest: null,
          newest: null,
          disk_free: 10 ** 10,
          min_free: 2 ** 31,
          running_job: null,
        });
      if (url.includes("/archive/labels")) return json(["Receipts"]);
      if (url.includes("/views")) return json([]);
      if (url.includes("/archive/jobs")) return json([]);
      if (url.includes("/archive/messages"))
        return json({ total: 1, page: 1, page_size: 50, items: [detail] });
      return json({});
    });
    renderAt("/archive");
    await userEvent.type(await screen.findByLabelText("Search sender and subject"), "shop");
    const link = await screen.findByRole("link", { name: /download these as a zip/i });
    expect(link).toHaveAttribute("href", "/api/archive/export?q=shop");
    expect(await screen.findByText("Invoice March")).toBeInTheDocument();
  });

  it("turns dates into this browser's midnights", () => {
    const params = filterParams({ ...NO_FILTERS, from: "2024-03-01", to: "2024-03-31" });
    expect(params.get("after")).toBe(new Date(2024, 2, 1).toISOString());
    expect(params.get("before")).toBe(new Date(2024, 3, 1).toISOString());
  });

  it("describes archive activity", () => {
    const event = {
      id: 1,
      created_at: "2026-11-17T02:00:00Z",
      actor: "matt",
      action: "archive.job",
      detail: { status: "done", mode: "bin", archived: 3, failed: 0, bytes: 3 * 1024 * 1024 },
    };
    expect(describeEvent(event).text).toBe("3 emails archived, then binned (3.0 MB)");
  });
});
