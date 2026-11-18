import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Dialog } from "./dialog";

describe("Dialog", () => {
  afterEach(() => vi.restoreAllMocks());

  it("opens as a modal (centred, backdrop), not as a box at the top of the page", () => {
    const showModal = vi.fn(function (this: HTMLDialogElement) {
      this.setAttribute("open", "");
    });
    Object.defineProperty(HTMLDialogElement.prototype, "showModal", {
      value: showModal,
      configurable: true,
    });
    render(
      <Dialog open title="Confirm" onClose={() => {}}>
        <p>Sure?</p>
      </Dialog>,
    );
    expect(showModal).toHaveBeenCalledOnce();
    expect(screen.getByRole("dialog", { name: "Confirm" })).toBeInTheDocument();
    delete (HTMLDialogElement.prototype as Partial<HTMLDialogElement>).showModal;
  });
});
