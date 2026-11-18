import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { SentTab } from "./analysis-sent";

function json(body: unknown, status = 200) {
  return Promise.resolve(
    new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }),
  );
}

const summary = {
  messages: 3,
  bytes: 3_003_000,
  with_attachments: 1,
  recipients: 3,
  oldest: "2022-10-10T00:00:00Z",
  newest: "2023-11-14T00:00:00Z",
  by_year: [
    { key: "2022", count: 1, bytes: 1_000 },
    { key: "2023", count: 2, bytes: 3_002_000 },
  ],
  recipients_missing: 2,
};

function renderTab() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <SentTab />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("SentTab", () => {
  afterEach(() => vi.restoreAllMocks());

  it("shows who you write to, opens them in Mail, and bins them after a preview", async () => {
    const posted: { url: string; body: unknown }[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      if (init?.method === "POST") posted.push({ url, body: JSON.parse(String(init.body)) });
      if (url.includes("/analysis/sent/recipients"))
        return json([
          {
            key: "mum@example.com",
            count: 2,
            bytes: 3_000,
            first_sent: "2022-10-10T00:00:00Z",
            last_sent: "2023-11-14T00:00:00Z",
          },
        ]);
      if (url.includes("/analysis/sent")) return json(summary);
      if (url.includes("/analysis/largest"))
        return json([
          {
            gmail_id: "s3",
            from_name: "Me",
            from_email: "owner@gmail.com",
            subject: "The report",
            received_at: "2023-11-14T00:00:00Z",
            size_bytes: 3_000_000,
            has_attachments: true,
            recipients: ["boss@work.example", "hr@work.example"],
          },
        ]);
      if (url.includes("/mail/actions/preview"))
        return json({ count: 2, bytes: 3_000, starred_kept: 0 });
      if (url.endsWith("/mail/labels")) return json([]);
      return json({});
    });
    renderTab();

    expect(await screen.findByText("mum@example.com")).toBeInTheDocument();
    expect(screen.getByText(/2 sent emails were synced before recipients/)).toBeInTheDocument();
    expect(screen.getByText("boss@work.example +1")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /The report/ })).toHaveAttribute("href", "/mail/s3");
    expect(
      screen.getByRole("link", { name: "Open emails sent to mum@example.com in Mail" }),
    ).toHaveAttribute("href", "/mail?sent=true&to=mum%40example.com");

    await userEvent.click(
      screen.getByRole("button", { name: "Move emails sent to mum@example.com to the Bin" }),
    );
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Everything you sent to mum@example.com")).toBeInTheDocument();
    expect(posted.find((p) => p.url.includes("/mail/actions/preview"))?.body).toEqual({
      filter: { sent: true, to: "mum@example.com" },
    });
    expect(posted.some((p) => p.url.endsWith("/mail/actions"))).toBe(false); // not yet confirmed
  });
});
