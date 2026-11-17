import { describe, expect, it } from "vitest";

import { formatBytes, formatNumber } from "./utils";

describe("formatBytes", () => {
  it.each([
    [0, "0 B"],
    [512, "512 B"],
    [1536, "1.5 KB"],
    [10 * 1024 * 1024, "10 MB"],
    [9.8 * 1024 ** 3, "9.8 GB"],
  ])("%d -> %s", (bytes, expected) => {
    expect(formatBytes(bytes)).toBe(expected);
  });
});

it("formats numbers the Australian way", () => {
  expect(formatNumber(48210)).toBe("48,210");
});
