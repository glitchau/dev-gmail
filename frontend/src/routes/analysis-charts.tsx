import { useQuery } from "@tanstack/react-query";
import { LoaderCircle } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router";

import {
  CalendarHeat,
  Legend,
  StackedBars,
  TableToggle,
  Treemap,
  type Box,
  type Column,
  type Day,
  type Series,
} from "@/components/charts";
import { selectClass } from "@/components/condition-fields";
import { SLOTS } from "@/lib/chart-colors";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui";
import { api } from "@/lib/api";
import { useCategories } from "@/lib/categories";
import { mailLink } from "@/lib/mail";
import { cn, formatBytes, formatNumber } from "@/lib/utils";

const TZ = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
const GMAIL_ORDER = ["primary", "social", "promotions", "updates", "forums"];

type SeriesOut = {
  keys: string[];
  names: Record<string, string>;
  points: { period: string; key: string; count: number; bytes: number }[];
};
type CalendarOut = { year: number; years: number[]; days: Day[] };

function Toggle<T extends string>({
  value,
  options,
  onChange,
  label,
}: {
  value: T;
  options: { v: T; label: string }[];
  onChange: (v: T) => void;
  label: string;
}) {
  return (
    <div className="inline-flex rounded-lg border p-0.5" role="radiogroup" aria-label={label}>
      {options.map((o) => (
        <button
          key={o.v}
          type="button"
          role="radio"
          aria-checked={value === o.v}
          onClick={() => onChange(o.v)}
          className={cn(
            "rounded-md px-2.5 py-0.5 text-xs transition",
            value === o.v
              ? "bg-accent text-accent-foreground"
              : "text-muted-foreground hover:text-foreground",
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

function periodEnd(period: string, by: "week" | "month"): string {
  const [y = 1970, m = 1, d = 1] = period.split("-").map(Number);
  const start = new Date(y, m - 1, d);
  const end = by === "month" ? new Date(y, m, 1) : new Date(y, m - 1, d + 7);
  return JSON.stringify([start.toISOString(), end.toISOString()]);
}

function OverTime() {
  const navigate = useNavigate();
  const categories = useCategories();
  const [group, setGroup] = useState<"category" | "ai">("category");
  const [by, setBy] = useState<"month" | "week">("month");
  const [measure, setMeasure] = useState<"count" | "bytes">("count");
  const [table, setTable] = useState(false);
  const data = useQuery({
    queryKey: ["timeline", group, by],
    queryFn: () =>
      api.get<SeriesOut>(
        `/analysis/timeline?${new URLSearchParams({ group, by, months: by === "week" ? "6" : "24", tz: TZ })}`,
      ),
  });
  if (!data.data) return <LoaderCircle className="size-5 animate-spin text-muted-foreground" />;
  // Colour follows the entity, in a fixed order: Gmail's categories, or the AI list's order.
  const order =
    group === "category"
      ? GMAIL_ORDER
      : [...(categories.data?.categories.map((c) => c.key) ?? []), "other", "__none__"];
  const present = new Set(data.data.points.map((p) => p.key));
  const series: Series[] = order
    .filter((k) => present.has(k))
    .map((k) => ({
      key: k,
      name: data.data.names[k] ?? k,
      slot:
        k === "__none__" || k === "other"
          ? null
          : order.indexOf(k) < SLOTS
            ? order.indexOf(k)
            : null,
    }));
  const periods = [...new Set(data.data.points.map((p) => p.period))].sort();
  const columns: Column[] = periods.map((period) => {
    const values: Record<string, number> = {};
    for (const p of data.data.points)
      if (p.period === period) values[p.key] = measure === "count" ? p.count : p.bytes;
    const [y = 1970, m = 1, d = 1] = period.split("-").map(Number);
    const date = new Date(y, m - 1, d);
    return {
      period,
      label:
        by === "month"
          ? date.toLocaleString("en-AU", { month: "short", year: "2-digit" })
          : date.toLocaleDateString("en-AU", { day: "numeric", month: "short" }),
      values,
    };
  });
  const format = measure === "count" ? (n: number) => formatNumber(Math.round(n)) : formatBytes;

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle>Mail over time</CardTitle>
          <div className="flex flex-wrap items-center gap-2">
            <Toggle
              label="Split by"
              value={group}
              onChange={setGroup}
              options={[
                { v: "category", label: "Gmail category" },
                { v: "ai", label: "AI category" },
              ]}
            />
            <Toggle
              label="Per"
              value={by}
              onChange={setBy}
              options={[
                { v: "month", label: "Month" },
                { v: "week", label: "Week" },
              ]}
            />
            <Toggle
              label="Measure"
              value={measure}
              onChange={setMeasure}
              options={[
                { v: "count", label: "Emails" },
                { v: "bytes", label: "Space" },
              ]}
            />
          </div>
        </div>
        <CardDescription>
          {by === "month" ? "The last 2 years" : "The last 6 months"}. Click a {by} to see its mail.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <Legend series={[...series].reverse()} />
        {table ? (
          <div className="max-h-80 overflow-auto">
            <table className="w-full text-xs">
              <thead className="sticky top-0 bg-card text-left text-muted-foreground">
                <tr>
                  <th className="py-1 pr-3 font-medium">{by === "month" ? "Month" : "Week of"}</th>
                  {series.map((s) => (
                    <th key={s.key} className="py-1 pr-3 text-right font-medium">
                      {s.name}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {columns.map((c) => (
                  <tr key={c.period} className="border-t">
                    <td className="py-1 pr-3">{c.label}</td>
                    {series.map((s) => (
                      <td key={s.key} className="py-1 pr-3 text-right tabular-nums">
                        {format(c.values[s.key] ?? 0)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <StackedBars
            columns={columns}
            series={series}
            format={format}
            onPick={(period) => {
              const [after, before] = JSON.parse(periodEnd(period, by)) as [string, string];
              navigate(mailLink({ after, before }));
            }}
          />
        )}
        <TableToggle table={table} onChange={setTable} />
      </CardContent>
    </Card>
  );
}

function SpaceMap() {
  const navigate = useNavigate();
  const [by, setBy] = useState<"domain" | "sender" | "ai" | "category">("domain");
  const [table, setTable] = useState(false);
  const data = useQuery({
    queryKey: ["treemap", by],
    queryFn: () => api.get<Box[]>(`/analysis/treemap?by=${by}&limit=40`),
  });
  const pick = (b: Box) => {
    const filter: Record<string, string> = { [by === "category" ? "category" : by]: b.key };
    if (b.key !== "__none__") navigate(mailLink(filter));
  };
  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle>Where the space goes</CardTitle>
          <Toggle
            label="Boxes are"
            value={by}
            onChange={setBy}
            options={[
              { v: "domain", label: "Domains" },
              { v: "sender", label: "Senders" },
              { v: "ai", label: "AI categories" },
              { v: "category", label: "Gmail categories" },
            ]}
          />
        </div>
        <CardDescription>
          Each box&apos;s size is the space its mail takes. Click one to see it.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {!data.data ? (
          <LoaderCircle className="size-5 animate-spin text-muted-foreground" />
        ) : table ? (
          <table className="w-full text-xs">
            <thead className="text-left text-muted-foreground">
              <tr>
                <th className="py-1 font-medium">Name</th>
                <th className="py-1 text-right font-medium">Emails</th>
                <th className="py-1 text-right font-medium">Space</th>
              </tr>
            </thead>
            <tbody>
              {data.data.map((b) => (
                <tr key={b.key} className="border-t">
                  <td className="py-1">{b.name}</td>
                  <td className="py-1 text-right tabular-nums">{formatNumber(b.count)}</td>
                  <td className="py-1 text-right tabular-nums">{formatBytes(b.bytes)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <Treemap boxes={data.data} onPick={pick} />
        )}
        <TableToggle table={table} onChange={setTable} />
      </CardContent>
    </Card>
  );
}

function Calendar() {
  const navigate = useNavigate();
  const [year, setYear] = useState<number | null>(null);
  const data = useQuery({
    queryKey: ["calendar", year],
    queryFn: () =>
      api.get<CalendarOut>(
        `/analysis/calendar?${new URLSearchParams({ tz: TZ, ...(year ? { year: String(year) } : {}) })}`,
      ),
    placeholderData: (previous) => previous,
  });
  const total = data.data?.days.reduce((s, d) => s + d.count, 0) ?? 0;
  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle>Mail per day</CardTitle>
          {data.data && data.data.years.length > 0 && (
            <select
              aria-label="Year"
              className={`${selectClass} h-8 w-auto`}
              value={data.data.year}
              onChange={(e) => setYear(Number(e.target.value))}
            >
              {[...data.data.years].reverse().map((y) => (
                <option key={y} value={y}>
                  {y}
                </option>
              ))}
            </select>
          )}
        </div>
        <CardDescription>
          {data.data ? `${formatNumber(total)} emails in ${data.data.year}. ` : ""}Click a day to
          see it.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {!data.data ? (
          <LoaderCircle className="size-5 animate-spin text-muted-foreground" />
        ) : (
          <CalendarHeat
            year={data.data.year}
            days={data.data.days}
            onPick={(day) => {
              const [y = 1970, m = 1, d = 1] = day.split("-").map(Number);
              navigate(
                mailLink({
                  after: new Date(y, m - 1, d).toISOString(),
                  before: new Date(y, m - 1, d + 1).toISOString(),
                }),
              );
            }}
          />
        )}
      </CardContent>
    </Card>
  );
}

export function ChartsTab() {
  return (
    <div className="flex flex-col gap-4">
      <OverTime />
      <SpaceMap />
      <Calendar />
    </div>
  );
}
