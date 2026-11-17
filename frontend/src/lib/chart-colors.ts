/** Categorical slots in fixed order (D-031): the validated --chart-1..7 tokens; past them, and
 * for "everything else", the neutral --chart-rest. */
export const SLOTS = 7;

export const slotColor = (slot: number | null): string =>
  slot === null || slot >= SLOTS ? "var(--chart-rest)" : `var(--chart-${slot + 1})`;
