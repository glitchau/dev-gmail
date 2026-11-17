import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { StackedBars, Treemap } from "@/components/charts";

import { MailPage } from "./mail";
import { MailMessagePage } from "./mail-message";
import { RulesPage } from "./rules";

function json(body: unknown, status = 200) {
  return Promise.resolve(
    new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }),
  );
}

const connected = {
  configured: true,
  connected: true,
  email: "o@gmail.com",
  connected_at: null,
  messages: 3,
  sync_interval_hours: 24,
  sync: { state: "idle", last_sync_at: "2026-11-17T00:00:00Z" },
};

const row = (id: string, extra: object = {}) => ({
  gmail_id: id,
  thread_id: `t${id}`,
  from_name: "Shop",
  from_email: "billing@shop.example",
  subject: `Invoice ${id}`,
  received_at: "2026-11-01T00:00:00Z",
  size_bytes: 10_000,
  is_unread: false,
  is_starred: false,
  has_attachments: false,
  category: "updates",
  ai_category: null,
  archived: false,
  thread_count: 1,
  ...extra,
});

function Where() {
  const location = useLocation();
  return (
    <p>
      at {location.pathname}
      {location.search} {JSON.stringify(location.state)}
    </p>
  );
}

function renderAt(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/mail" element={<MailPage />} />
          <Route path="/mail/:id" element={<MailMessagePage />} />
          <Route path="/rules" element={<RulesPage />} />
          <Route path="*" element={<Where />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("Phase 6", () => {
  afterEach(() => vi.restoreAllMocks());

  it("filters from the address, and acts on all matching after a preview", async () => {
    const posted: { url: string; body: unknown }[] = [];
    const asked: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      asked.push(url);
      if (init?.method === "POST") posted.push({ url, body: JSON.parse(String(init.body)) });
      if (url.endsWith("/gmail/status")) return json(connected);
      if (url.includes("/categories")) return json({ categories: [] });
      if (url.includes("/mail/labels")) return json([]);
      if (url.includes("/mail/actions/preview"))
        return json({ count: 120, bytes: 1_200_000, starred_kept: 2 });
      if (url.startsWith("/api/mail?"))
        return json({
          total: 120,
          page: 1,
          page_size: 50,
          threads: false,
          items: [row("a"), row("b")],
        });
      return json({});
    });
    renderAt("/mail?domain=shop.example");
    expect(await screen.findByText("Invoice a")).toBeInTheDocument();
    expect(asked.some((u) => u.includes("domain=shop.example"))).toBe(true);
    expect(screen.getByText("Domain: shop.example")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("checkbox", { name: "Select this page" }));
    await userEvent.click(screen.getByRole("button", { name: /select all 120 matching/i }));
    const bar = screen.getByRole("toolbar", { name: "Act on the selected" });
    await userEvent.click(within(bar).getByRole("button", { name: /^archive$/i }));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText(/2 starred are left alone/)).toBeInTheDocument();
    expect(posted[0]).toEqual({
      url: "/api/mail/actions/preview",
      body: { filter: { domain: "shop.example" } },
    });
  });

  it("reads an email in a sandboxed frame, with images only on request, and makes a rule from an idea", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.includes("/categories")) return json({ categories: [] });
      if (url.endsWith("/similar"))
        return json([
          {
            title: "From billing@shop.example",
            count: 3,
            bytes: 30_000,
            conditions: { senders: ["billing@shop.example"] },
            mail_filter: { sender: "billing@shop.example" },
            actions: ["trash"],
            reason: "",
          },
        ]);
      return json({
        gmail_id: "m1",
        thread_id: "t1",
        from_name: "Shop",
        from_email: "billing@shop.example",
        to_addrs: "o@gmail.com",
        cc_addrs: "",
        subject: "Invoice March",
        received_at: "2026-11-01T00:00:00Z",
        size_bytes: 9_000,
        label_ids: ["INBOX"],
        label_names: ["Inbox"],
        is_unread: false,
        is_starred: false,
        ai_category: null,
        ai_confidence: null,
        archived_id: null,
        has_html: true,
        text: "Hello",
        text_cut: false,
        attachments: [],
        thread: ["m1"],
      });
    });
    renderAt("/mail/m1");
    const frame = await screen.findByTitle("Email content");
    expect(frame).toHaveAttribute("src", "/api/mail/m1/html");
    expect(frame.getAttribute("sandbox")).toBe("allow-popups allow-popups-to-escape-sandbox");
    await userEvent.click(screen.getByRole("button", { name: /show images/i }));
    expect(screen.getByTitle("Email content")).toHaveAttribute(
      "src",
      "/api/mail/m1/html?images=true",
    );

    await userEvent.click(await screen.findByRole("button", { name: /make a rule/i }));
    expect(screen.getByText(/at \/rules\/new/)).toHaveTextContent(
      '{"draft":{"name":"From billing@shop.example","conditions":{"senders":["billing@shop.example"]},"actions":["trash"]}}',
    );
  });

  it("suggests rules on the Rules page", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/rules/suggestions"))
        return json([
          {
            title: "Bin mail from deals@spam.example older than 30 days",
            count: 25,
            bytes: 250_000,
            conditions: { senders: ["deals@spam.example"], older_than_days: 30 },
            mail_filter: { sender: "deals@spam.example" },
            actions: ["trash"],
            reason: "25 emails, 100% never opened",
          },
        ]);
      return json([]);
    });
    renderAt("/rules");
    expect(await screen.findByText(/100% never opened/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "See the emails" })).toHaveAttribute(
      "href",
      "/mail?sender=deals%40spam.example",
    );
  });

  it("shows every series of a column on hover, and the treemap lays boxes out by size", () => {
    const picked: string[] = [];
    const { container } = render(
      <StackedBars
        columns={[
          { period: "2026-10-01", label: "Oct 26", values: { a: 3, b: 1 } },
          { period: "2026-11-01", label: "Nov 26", values: { a: 2 } },
        ]}
        series={[
          { key: "a", name: "Updates", slot: 0 },
          { key: "b", name: "Social", slot: 1 },
        ]}
        format={String}
        onPick={(p) => picked.push(p)}
      />,
    );
    const column = screen.getByLabelText("Oct 26: 4");
    fireEvent.focus(column);
    const tip = screen.getByRole("tooltip");
    expect(tip).toHaveTextContent("Oct 26 · 4");
    expect(tip).toHaveTextContent("Social");
    fireEvent.click(column);
    expect(picked).toEqual(["2026-10-01"]);
    expect(container.querySelectorAll("path").length).toBe(3);

    render(
      <Treemap
        boxes={[
          { key: "big.example", name: "big.example", count: 9, bytes: 900 },
          { key: "small.example", name: "small.example", count: 1, bytes: 100 },
        ]}
      />,
    );
    const big = screen.getByRole("button", { name: /big\.example/ }).querySelector("rect")!;
    const small = screen.getByRole("button", { name: /small\.example/ }).querySelector("rect")!;
    const area = (r: Element) => Number(r.getAttribute("width")) * Number(r.getAttribute("height"));
    expect(area(big)).toBeGreaterThan(area(small) * 5);
  });
});
