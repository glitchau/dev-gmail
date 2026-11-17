import {
  Archive,
  Eraser,
  HardDrive,
  LoaderCircle,
  MailCheck,
  MailX,
  Paperclip,
  Tag,
  Trash2,
  Trophy,
  Workflow,
  type LucideIcon,
} from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { BarList } from "@/components/bars";
import { Legend, StackedBars, TableToggle, type Column, type Series } from "@/components/charts";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui";
import { useStats, type Stats } from "@/lib/jobs";
import { formatBytes, formatDate, formatNumber, formatPercent } from "@/lib/utils";

function Tile({
  icon: Icon,
  label,
  value,
  hint,
}: {
  icon: LucideIcon;
  label: string;
  value: string;
  hint: string;
}) {
  return (
    <Card className="p-5">
      <div className="flex items-center justify-between">
        <span className="text-sm text-muted-foreground">{label}</span>
        <span className="grid size-8 place-items-center rounded-lg bg-accent text-accent-foreground">
          <Icon className="size-4" />
        </span>
      </div>
      <p className="mt-3 text-2xl font-semibold tracking-tight tabular-nums">{value}</p>
      <p className="mt-1 text-xs text-muted-foreground">{hint}</p>
    </Card>
  );
}

const MONTH = new Intl.DateTimeFormat("en-AU", { month: "short", timeZone: "UTC" });
const monthLabel = (key: string) => MONTH.format(new Date(`${key}-01T00:00:00Z`));

function MonthsChart({ months }: { months: Stats["months"] }) {
  const [measure, setMeasure] = useState<"emails" | "space">("emails");
  const [table, setTable] = useState(false);
  const series: Series[] =
    measure === "emails"
      ? [
          { key: "binned", name: "Moved to Bin", slot: 0 },
          { key: "archived", name: "Archived", slot: 1 },
        ]
      : [{ key: "freed", name: "Space freed in Gmail", slot: 0 }];
  const columns: Column[] = months.map((m) => ({
    period: m.month,
    label: monthLabel(m.month),
    values: (measure === "emails"
      ? { binned: m.binned, archived: m.archived }
      : { freed: m.freed_bytes }) as Record<string, number>,
  }));
  const format = measure === "emails" ? formatNumber : formatBytes;
  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <CardTitle>The last 12 months</CardTitle>
            <CardDescription>What was cleared each month.</CardDescription>
          </div>
          <div className="inline-flex rounded-lg border p-1" role="radiogroup" aria-label="Show">
            {(["emails", "space"] as const).map((m) => (
              <button
                key={m}
                type="button"
                role="radio"
                aria-checked={measure === m}
                onClick={() => setMeasure(m)}
                className={
                  measure === m
                    ? "rounded-md bg-accent px-3 py-1 text-sm text-accent-foreground"
                    : "rounded-md px-3 py-1 text-sm text-muted-foreground hover:text-foreground"
                }
              >
                {m === "emails" ? "Emails" : "Space"}
              </button>
            ))}
          </div>
        </div>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <Legend series={series} />
        {table ? (
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-muted-foreground">
                <th className="py-1 font-normal">Month</th>
                <th className="py-1 text-right font-normal">Moved to Bin</th>
                <th className="py-1 text-right font-normal">Archived</th>
                <th className="py-1 text-right font-normal">Space freed</th>
              </tr>
            </thead>
            <tbody className="tabular-nums">
              {months.map((m) => (
                <tr key={m.month} className="border-t">
                  <td className="py-1">{m.month}</td>
                  <td className="py-1 text-right">{formatNumber(m.binned)}</td>
                  <td className="py-1 text-right">{formatNumber(m.archived)}</td>
                  <td className="py-1 text-right">{formatBytes(m.freed_bytes)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <StackedBars
            columns={columns}
            series={series}
            format={format}
            label="Cleared per month"
          />
        )}
        <TableToggle table={table} onChange={setTable} />
      </CardContent>
    </Card>
  );
}

export function StatsPage() {
  const stats = useStats();
  if (stats.isPending)
    return (
      <LoaderCircle className="size-6 animate-spin text-muted-foreground" aria-label="Loading" />
    );
  if (stats.isError) return <p className="text-sm text-danger">Couldn't load the stats.</p>;
  const s = stats.data;
  const nothingYet = s.since === null;
  const by = s.binned_by;
  const binnedRows = [
    { key: "rules", label: "By rules", amount: by.rules },
    { key: "one_off", label: "One-off", amount: by.one_off },
    { key: "archived", label: "Archived first", amount: by.archived },
  ].map((r) => ({
    key: r.key,
    label: r.label,
    value: r.amount.bytes,
    detail: `${formatNumber(r.amount.emails)} · ${formatBytes(r.amount.bytes)}`,
  }));
  const average = s.freed.emails ? s.freed.bytes / s.freed.emails : 0;

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h2 className="text-2xl font-semibold tracking-tight">Stats</h2>
        <p className="text-sm text-muted-foreground">
          {nothingYet
            ? "Nothing tidied yet: bin, archive or run a rule and it shows up here."
            : `What the app has cleared from your mailbox since ${formatDate(s.since)}.`}
        </p>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Tile
          icon={HardDrive}
          label="Space freed in Gmail"
          value={formatBytes(s.freed.bytes)}
          hint={
            s.in_bin_bytes > 0
              ? `${formatBytes(s.in_bin_bytes)} of it is still in the Bin (Gmail empties it after 30 days)`
              : "Binned, or archived and then binned"
          }
        />
        <Tile
          icon={Trash2}
          label="Moved to the Bin"
          value={formatNumber(s.freed.emails)}
          hint={`${formatNumber(s.binned.emails)} directly, ${formatNumber(by.archived.emails)} after archiving`}
        />
        <Tile
          icon={Archive}
          label="Archived on your server"
          value={formatNumber(s.archive.emails)}
          hint={`${formatBytes(s.archive.bytes)}${s.archive.restored ? `, ${formatNumber(s.archive.restored)} put back` : ""}`}
        />
        <Tile
          icon={Eraser}
          label="Mailbox cleared"
          value={formatPercent(s.cleared_share)}
          hint={`${formatBytes(s.mailbox.bytes)} left in ${formatNumber(s.mailbox.emails)} emails`}
        />
      </div>

      <MonthsChart months={s.months} />

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Where the Bin space came from</CardTitle>
            <CardDescription>Emails and space, by how they were binned.</CardDescription>
          </CardHeader>
          <CardContent>
            <BarList rows={binnedRows} caption="Space moved to the Bin, by how" />
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Hardest-working rules</CardTitle>
            <CardDescription>
              {formatNumber(s.rules.runs)} runs, {formatNumber(s.rules.automatic_runs)} of them
              automatic.
            </CardDescription>
          </CardHeader>
          <CardContent>
            {s.rules.top.length === 0 ? (
              <p className="text-sm text-muted-foreground">
                No rule has run yet.{" "}
                <Link to="/rules" className="text-primary hover:underline">
                  Make one
                </Link>
                .
              </p>
            ) : (
              <BarList
                caption="Rules by space handled"
                labelClassName="w-40 sm:w-48"
                rows={s.rules.top.map((r) => ({
                  key: String(r.id),
                  label: r.name,
                  value: r.bytes || r.emails,
                  detail: `${formatNumber(r.emails)} · ${formatBytes(r.bytes)}`,
                }))}
              />
            )}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>More numbers</CardTitle>
        </CardHeader>
        <CardContent>
          <dl className="grid gap-x-6 gap-y-4 text-sm sm:grid-cols-2 lg:grid-cols-3">
            <Fact icon={Trophy} label="Biggest single clear-out">
              {s.biggest
                ? `${s.biggest.what}: ${formatNumber(s.biggest.emails)} emails, ${formatBytes(s.biggest.bytes)} (${formatDate(s.biggest.at)})`
                : "—"}
            </Fact>
            <Fact icon={HardDrive} label="Average email cleared">
              {average ? formatBytes(average) : "—"}
            </Fact>
            <Fact icon={Paperclip} label="Attachments kept in the archive">
              {formatNumber(s.archive.attachments)} ({formatBytes(s.archive.attachment_bytes)})
            </Fact>
            <Fact icon={Workflow} label="Archived by rules">
              {formatNumber(s.archive.by_rules)} of {formatNumber(s.archive.emails)}
            </Fact>
            <Fact icon={MailCheck} label="Marked read">
              {formatNumber(s.tidied.marked_read)}
            </Fact>
            <Fact icon={MailX} label="Taken out of the Inbox">
              {formatNumber(s.tidied.out_of_inbox)}
            </Fact>
            <Fact icon={Tag} label="Labelled">
              {formatNumber(s.tidied.labelled)}
            </Fact>
            <Fact icon={MailX} label="Senders unsubscribed from">
              {formatNumber(s.unsubscribed)}
            </Fact>
          </dl>
        </CardContent>
      </Card>
    </div>
  );
}

function Fact({
  icon: Icon,
  label,
  children,
}: {
  icon: LucideIcon;
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex gap-3">
      <Icon className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
      <div>
        <dt className="text-muted-foreground">{label}</dt>
        <dd className="font-medium tabular-nums">{children}</dd>
      </div>
    </div>
  );
}
