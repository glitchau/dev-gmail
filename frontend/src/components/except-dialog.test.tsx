import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ExceptDialog } from "./except-dialog";

function json(body: unknown) {
  return Promise.resolve(
    new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } }),
  );
}

const breakdown = {
  sender: "news@shop.example",
  count: 6,
  bytes: 15_000,
  starred: 1,
  oldest: "2021-09-05T00:00:00Z",
  newest: "2023-11-14T00:00:00Z",
  categories: [
    { key: "promotions", name: "Promotions", count: 4, bytes: 6_000 },
    { key: "primary", name: "Primary", count: 1, bytes: 5_000 },
    { key: "updates", name: "Updates", count: 1, bytes: 4_000 },
  ],
  ai: [{ key: "receipt", name: "Receipt", count: 2, bytes: 9_000 }],
  unclassified: 3,
};

describe("ExceptDialog", () => {
  afterEach(() => vi.restoreAllMocks());

  it("counts what is left after the ticked keeps, then hands them on", async () => {
    const previews: unknown[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      if (url.includes("/analysis/sender-breakdown")) return json(breakdown);
      if (url.includes("/mail/actions/preview")) {
        previews.push(JSON.parse(String(init?.body)));
        return json({ count: 3, bytes: 6_000, starred_kept: 1 });
      }
      return json({});
    });
    const onContinue = vi.fn();
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ExceptDialog sender="news@shop.example" onClose={() => {}} onContinue={onContinue} />
      </QueryClientProvider>,
    );

    expect(await screen.findByText("Tick something to keep.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Continue…" })).toBeDisabled();

    await userEvent.click(screen.getByRole("checkbox", { name: /Primary/ }));
    await userEvent.click(screen.getByRole("checkbox", { name: /Receipt/ }));
    // Keeping an AI category also keeps what isn't sorted yet, unless unticked.
    expect(screen.getByRole("checkbox", { name: /not categorised yet/ })).toBeChecked();
    expect(await screen.findByText(/to bin or archive; keeping 3/)).toBeInTheDocument();
    expect(previews.at(-1)).toEqual({
      sender: "news@shop.example",
      keep: { categories: ["primary"], ai: ["receipt"], unclassified: true },
    });

    await userEvent.click(screen.getByRole("button", { name: "Continue…" }));
    expect(onContinue).toHaveBeenCalledWith(
      { categories: ["primary"], ai: ["receipt"], unclassified: true },
      "Primary, Receipt, not categorised yet",
    );
  });
});
