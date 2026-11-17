/* Mailbox charts (D-031), plain SVG: stacked bars over time, a space treemap, a calendar.
   Colours are the validated tokens in index.css (--chart-*, --seq-*); text uses text tokens. */
import { useMemo, useState, type ReactNode } from "react";

import { slotColor } from "@/lib/chart-colors";
import { cn, formatBytes, formatNumber } from "@/lib/utils";

type Tip = { x: number; y: number; content: ReactNode } | null;

/** A tooltip that follows the pointer inside a relative container. */
function Tooltip({ tip }: { tip: Tip }) {
  if (!tip) return null;
  return (
    <div
      role="tooltip"
      className="pointer-events-none absolute z-10 min-w-36 rounded-lg border bg-card px-3 py-2 text-xs shadow-lg"
      style={{ left: tip.x + 12, top: tip.y + 12 }}
    >
      {tip.content}
    </div>
  );
}

function at(event: React.PointerEvent | React.FocusEvent, box: HTMLElement | null) {
  const host = box?.getBoundingClientRect();
  const target = (event.target as Element).getBoundingClientRect();
  if ("clientX" in event && host)
    return { x: event.clientX - host.left, y: event.clientY - host.top };
  return host ? { x: target.left - host.left, y: target.bottom - host.top } : { x: 0, y: 0 };
}

export function TableToggle({
  table,
  onChange,
}: {
  table: boolean;
  onChange: (t: boolean) => void;
}) {
  return (
    <button
      type="button"
      className="text-xs text-primary underline-offset-4 hover:underline"
      onClick={() => onChange(!table)}
    >
      {table ? "Show as chart" : "Show as table"}
    </button>
  );
}

// --- stacked bars over time -------------------------------------------------------------------

export type Series = { key: string; name: string; slot: number | null };
export type Column = { period: string; label: string; values: Record<string, number> };

export function StackedBars({
  columns,
  series,
  format,
  onPick,
  label = "Mail over time",
}: {
  columns: Column[];
  series: Series[];
  format: (n: number) => string;
  onPick?: (period: string) => void;
  label?: string;
}) {
  const [tip, setTip] = useState<Tip>(null);
  const [box, setBox] = useState<HTMLDivElement | null>(null);
  const height = 220;
  const width = 720;
  const left = 56;
  const bottom = 22;
  const totals = columns.map((c) => series.reduce((s, k) => s + (c.values[k.key] ?? 0), 0));
  const max = Math.max(1, ...totals);
  const ticks = [0, 0.5, 1].map((f) => f * max);
  const step = (width - left) / Math.max(1, columns.length);
  const barW = Math.max(3, Math.min(28, step - 4));
  const y = (v: number) => (height - bottom) * (1 - v / max);
  const labelEvery = Math.ceil(columns.length / 12);

  return (
    <div ref={setBox} className="relative">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="h-auto w-full"
        role="img"
        aria-label={label}
      >
        {ticks.map((t) => (
          <g key={t}>
            <line x1={left} x2={width} y1={y(t)} y2={y(t)} stroke="var(--border)" strokeWidth={1} />
            <text
              x={left - 6}
              y={Math.max(10, y(t) + 4)}
              textAnchor="end"
              className="fill-muted-foreground text-[10px]"
            >
              {format(t)}
            </text>
          </g>
        ))}
        {columns.map((c, i) => {
          let acc = 0;
          const x = left + i * step + (step - barW) / 2;
          const shown = series.filter((s) => (c.values[s.key] ?? 0) > 0);
          return (
            <g key={c.period}>
              {shown.map((s, j) => {
                const v = c.values[s.key] ?? 0;
                const top = y(acc + v);
                const h = y(acc) - top;
                acc += v;
                const isTop = j === shown.length - 1;
                // 2px surface gap between segments; the top segment's data end is rounded.
                return (
                  <path
                    key={s.key}
                    d={roundedTop(x, top, barW, Math.max(0, h - (j > 0 ? 2 : 0)), isTop ? 3 : 0)}
                    fill={slotColor(s.slot)}
                  />
                );
              })}
              {i % labelEvery === 0 && (
                <text
                  x={x + barW / 2}
                  y={height - 6}
                  textAnchor="middle"
                  className="fill-muted-foreground text-[10px]"
                >
                  {c.label}
                </text>
              )}
              {/* The hit area: the whole column, taller and wider than the bar. */}
              <rect
                x={left + i * step}
                y={0}
                width={step}
                height={height - bottom}
                fill="transparent"
                tabIndex={0}
                className={cn(
                  "outline-none focus:fill-[var(--muted)]/40",
                  onPick && "cursor-pointer",
                )}
                aria-label={`${c.label}: ${format(totals[i] ?? 0)}`}
                onPointerMove={(e) =>
                  setTip({
                    ...at(e, box),
                    content: (
                      <ColumnTip c={c} series={series} format={format} total={totals[i] ?? 0} />
                    ),
                  })
                }
                onFocus={(e) =>
                  setTip({
                    ...at(e, box),
                    content: (
                      <ColumnTip c={c} series={series} format={format} total={totals[i] ?? 0} />
                    ),
                  })
                }
                onPointerLeave={() => setTip(null)}
                onBlur={() => setTip(null)}
                onClick={() => onPick?.(c.period)}
                onKeyDown={(e) => e.key === "Enter" && onPick?.(c.period)}
              />
            </g>
          );
        })}
      </svg>
      <Tooltip tip={tip} />
    </div>
  );
}

function ColumnTip({
  c,
  series,
  format,
  total,
}: {
  c: Column;
  series: Series[];
  format: (n: number) => string;
  total: number;
}) {
  return (
    <>
      <p className="mb-1 font-medium">
        {c.label} · <span className="tabular-nums">{format(total)}</span>
      </p>
      {series
        .filter((s) => (c.values[s.key] ?? 0) > 0)
        .reverse()
        .map((s) => (
          <p key={s.key} className="flex items-center gap-2">
            <span className="h-0.5 w-3 rounded" style={{ background: slotColor(s.slot) }} />
            <span className="font-semibold tabular-nums">{format(c.values[s.key] ?? 0)}</span>
            <span className="text-muted-foreground">{s.name}</span>
          </p>
        ))}
    </>
  );
}

function roundedTop(x: number, y: number, w: number, h: number, r: number): string {
  if (h <= 0) return "";
  const rr = Math.min(r, h, w / 2);
  return `M${x},${y + h}V${y + rr}Q${x},${y} ${x + rr},${y}H${x + w - rr}Q${x + w},${y} ${x + w},${y + rr}V${y + h}Z`;
}

export function Legend({ series }: { series: Series[] }) {
  return (
    <ul
      className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground"
      aria-label="Legend"
    >
      {series.map((s) => (
        <li key={s.key} className="flex items-center gap-1.5">
          <span className="size-2.5 rounded-sm" style={{ background: slotColor(s.slot) }} />
          {s.name}
        </li>
      ))}
    </ul>
  );
}

// --- treemap ----------------------------------------------------------------------------------

export type Box = { key: string; name: string; count: number; bytes: number };
type Rect = { box: Box; x: number; y: number; w: number; h: number };

/** Squarified treemap layout (Bruls, Huizing, van Wijk). */
function squarify(boxes: Box[], x: number, y: number, w: number, h: number): Rect[] {
  const total = boxes.reduce((s, b) => s + b.bytes, 0);
  if (!total || !boxes.length) return [];
  const scale = (w * h) / total;
  const items = boxes.map((b) => ({ box: b, area: b.bytes * scale }));
  const out: Rect[] = [];
  let rest = items;
  let rx = x,
    ry = y,
    rw = w,
    rh = h;
  while (rest.length) {
    const side = Math.min(rw, rh);
    let row: typeof items = [];
    let worst = Infinity;
    for (const item of rest) {
      const next = [...row, item];
      const sum = next.reduce((s, i) => s + i.area, 0);
      const ratio = Math.max(
        ...next.map((i) =>
          Math.max((side * side * i.area) / (sum * sum), (sum * sum) / (side * side * i.area)),
        ),
      );
      if (ratio > worst) break;
      worst = ratio;
      row = next;
    }
    const sum = row.reduce((s, i) => s + i.area, 0);
    const thick = sum / side;
    let offset = 0;
    for (const item of row) {
      const len = item.area / thick;
      if (rw >= rh) out.push({ box: item.box, x: rx, y: ry + offset, w: thick, h: len });
      else out.push({ box: item.box, x: rx + offset, y: ry, w: len, h: thick });
      offset += len;
    }
    if (rw >= rh) {
      rx += thick;
      rw -= thick;
    } else {
      ry += thick;
      rh -= thick;
    }
    rest = rest.slice(row.length);
  }
  return out;
}

export function Treemap({ boxes, onPick }: { boxes: Box[]; onPick?: (box: Box) => void }) {
  const [tip, setTip] = useState<Tip>(null);
  const [box, setBox] = useState<HTMLDivElement | null>(null);
  const width = 720;
  const height = 360;
  const rects = useMemo(
    () =>
      squarify(
        boxes.filter((b) => b.bytes > 0),
        0,
        0,
        width,
        height,
      ),
    [boxes],
  );
  const max = Math.max(1, ...boxes.map((b) => b.bytes));
  const step = (b: Box) =>
    b.key === "__rest__" ? 0 : Math.min(5, 1 + Math.floor((b.bytes / max) * 5));
  return (
    <div ref={setBox} className="relative">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="h-auto w-full"
        role="img"
        aria-label="Space by sender"
      >
        {rects.map((r) => {
          const s = step(r.box);
          const fits = r.w > 70 && r.h > 34;
          const tipContent = (
            <>
              <p className="font-semibold tabular-nums">{formatBytes(r.box.bytes)}</p>
              <p className="text-muted-foreground">{r.box.name}</p>
              <p className="text-muted-foreground tabular-nums">
                {formatNumber(r.box.count)} emails
              </p>
            </>
          );
          return (
            <g
              key={r.box.key}
              tabIndex={0}
              role="button"
              aria-label={`${r.box.name}: ${formatBytes(r.box.bytes)}, ${formatNumber(r.box.count)} emails`}
              className={cn(
                "outline-none [&:focus>rect]:opacity-80 [&:hover>rect]:opacity-85",
                onPick && r.box.key !== "__rest__" && "cursor-pointer",
              )}
              onPointerMove={(e) => setTip({ ...at(e, box), content: tipContent })}
              onFocus={(e) => setTip({ ...at(e, box), content: tipContent })}
              onPointerLeave={() => setTip(null)}
              onBlur={() => setTip(null)}
              onClick={() => r.box.key !== "__rest__" && onPick?.(r.box)}
              onKeyDown={(e) => e.key === "Enter" && r.box.key !== "__rest__" && onPick?.(r.box)}
            >
              {/* 1px inset each side: the 2px surface gap between boxes. */}
              <rect
                x={r.x + 1}
                y={r.y + 1}
                width={Math.max(0, r.w - 2)}
                height={Math.max(0, r.h - 2)}
                rx={4}
                fill={s === 0 ? "var(--chart-rest)" : `var(--seq-${s})`}
              />
              {fits && (
                <text
                  x={r.x + 8}
                  y={r.y + 18}
                  className={cn("text-[11px]", s >= 3 || s === 0 ? "fill-white" : "fill-[#0b0b0b]")}
                >
                  <tspan className="font-medium">{clip(r.box.name, r.w)}</tspan>
                  <tspan x={r.x + 8} dy={14} className="opacity-80">
                    {formatBytes(r.box.bytes)}
                  </tspan>
                </text>
              )}
            </g>
          );
        })}
      </svg>
      <Tooltip tip={tip} />
    </div>
  );
}

function clip(text: string, width: number): string {
  const room = Math.floor((width - 14) / 6.2);
  return text.length > room ? `${text.slice(0, Math.max(1, room - 1))}…` : text;
}

// --- calendar ---------------------------------------------------------------------------------

export type Day = { day: string; count: number; bytes: number };

export function CalendarHeat({
  year,
  days,
  onPick,
}: {
  year: number;
  days: Day[];
  onPick?: (day: string) => void;
}) {
  const [tip, setTip] = useState<Tip>(null);
  const [box, setBox] = useState<HTMLDivElement | null>(null);
  const byDay = new Map(days.map((d) => [d.day, d]));
  const counts = days.map((d) => d.count).sort((a, b) => a - b);
  // Five steps by quantile, so one huge day doesn't wash out the rest.
  const cut = [0.2, 0.4, 0.6, 0.8].map((q) => counts[Math.floor(q * (counts.length - 1))] ?? 0);
  const stepOf = (n: number) => (n === 0 ? 0 : 1 + cut.filter((c) => n > c).length);
  const start = new Date(year, 0, 1);
  const offset = start.getDay();
  const cells: { date: string; week: number; dow: number; d?: Day }[] = [];
  for (let i = 0; ; i++) {
    const date = new Date(year, 0, 1 + i);
    if (date.getFullYear() !== year) break;
    const iso = `${year}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
    cells.push({
      date: iso,
      week: Math.floor((i + offset) / 7),
      dow: date.getDay(),
      d: byDay.get(iso),
    });
  }
  const size = 11;
  const gap = 2;
  const left = 26;
  const top = 16;
  const months = Array.from({ length: 12 }, (_, m) => {
    const first = new Date(year, m, 1);
    const dayOfYear = Math.round((first.getTime() - start.getTime()) / 86_400_000);
    return { m, week: Math.floor((dayOfYear + offset) / 7) };
  });
  const width = left + 54 * (size + gap);
  return (
    <div ref={setBox} className="relative overflow-x-auto">
      <svg
        viewBox={`0 0 ${width} ${top + 7 * (size + gap)}`}
        className="h-auto w-full min-w-[40rem]"
        role="img"
        aria-label={`Mail per day in ${year}`}
      >
        {months.map(({ m, week }) => (
          <text
            key={m}
            x={left + week * (size + gap)}
            y={10}
            className="fill-muted-foreground text-[9px]"
          >
            {new Date(year, m, 1).toLocaleString("en-AU", { month: "short" })}
          </text>
        ))}
        {["Mon", "Wed", "Fri"].map((d, i) => (
          <text
            key={d}
            x={0}
            y={top + (1 + 2 * i) * (size + gap) + 9}
            className="fill-muted-foreground text-[9px]"
          >
            {d}
          </text>
        ))}
        {cells.map((c) => {
          const n = c.d?.count ?? 0;
          const s = stepOf(n);
          const label = `${new Date(c.date).toLocaleDateString("en-AU", { weekday: "short", day: "numeric", month: "short" })}: ${formatNumber(n)} emails${c.d ? `, ${formatBytes(c.d.bytes)}` : ""}`;
          const content = (
            <>
              <p className="font-semibold tabular-nums">{formatNumber(n)} emails</p>
              <p className="text-muted-foreground">{label.split(":")[0]}</p>
            </>
          );
          return (
            <rect
              key={c.date}
              x={left + c.week * (size + gap)}
              y={top + c.dow * (size + gap)}
              width={size}
              height={size}
              rx={2}
              fill={s === 0 ? "var(--muted)" : `var(--seq-${s})`}
              tabIndex={n ? 0 : -1}
              aria-label={label}
              className={cn(
                "outline-none focus:stroke-[var(--foreground)]",
                n > 0 && onPick && "cursor-pointer",
              )}
              onPointerMove={(e) => setTip({ ...at(e, box), content })}
              onFocus={(e) => setTip({ ...at(e, box), content })}
              onPointerLeave={() => setTip(null)}
              onBlur={() => setTip(null)}
              onClick={() => n > 0 && onPick?.(c.date)}
              onKeyDown={(e) => e.key === "Enter" && n > 0 && onPick?.(c.date)}
            />
          );
        })}
      </svg>
      <div
        className="mt-2 flex items-center gap-1 text-[10px] text-muted-foreground"
        aria-hidden="true"
      >
        Less
        {[0, 1, 2, 3, 4, 5].map((s) => (
          <span
            key={s}
            className="size-2.5 rounded-sm"
            style={{ background: s === 0 ? "var(--muted)" : `var(--seq-${s})` }}
          />
        ))}
        More
      </div>
      <Tooltip tip={tip} />
    </div>
  );
}
