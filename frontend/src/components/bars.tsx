import { cn } from "@/lib/utils";

/** One magnitude bar on a shared scale: primary colour, rounded data end, value beside it. */
export function Bar({
  value,
  max,
  label,
  className,
}: {
  value: number;
  max: number;
  label: string;
  className?: string;
}) {
  const width = max > 0 ? Math.max((value / max) * 100, value > 0 ? 1.5 : 0) : 0;
  return (
    <div
      className={cn("h-2 w-full rounded-r bg-muted", className)}
      role="img"
      aria-label={label}
      title={label}
    >
      <div className="h-full rounded-r-[4px] bg-primary" style={{ width: `${width}%` }} />
    </div>
  );
}

export type BarRow = { key: string; label: string; value: number; detail: string };

/** A ranked list of bars: name on the left, bar, exact value on the right (a table and a chart). */
export function BarList({
  rows,
  caption,
  labelClassName = "w-28",
}: {
  rows: BarRow[];
  caption: string;
  labelClassName?: string;
}) {
  const max = Math.max(0, ...rows.map((r) => r.value));
  return (
    <table className="w-full text-sm">
      <caption className="sr-only">{caption}</caption>
      <tbody>
        {rows.map((row) => (
          <tr key={row.key} className="group hover:bg-muted/50">
            <th
              scope="row"
              className={cn(
                "py-1.5 pr-3 text-left font-normal text-muted-foreground",
                labelClassName,
              )}
            >
              {row.label}
            </th>
            <td className="py-1.5">
              <Bar value={row.value} max={max} label={`${row.label}: ${row.detail}`} />
            </td>
            <td className="w-40 py-1.5 pl-3 text-right tabular-nums">{row.detail}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
