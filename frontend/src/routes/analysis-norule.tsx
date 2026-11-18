import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { LoaderCircle, MailOpen, Search, ShieldCheck, Workflow } from "lucide-react";
import { Link, useNavigate } from "react-router";
import { useState } from "react";

import { Bar } from "@/components/bars";
import { Button, Card, Input } from "@/components/ui";
import { api, ApiError, type Rule } from "@/lib/api";
import { mailLink } from "@/lib/mail";
import { isKeep } from "@/lib/rules";
import { cn, formatBytes, formatDate, formatNumber, formatPercent } from "@/lib/utils";

type Row = {
  key: string;
  name: string;
  domain: string;
  count: number;
  bytes: number;
  unread_share: number;
  last_received: string;
};
type Page = { senders: number; covered: number; total: number; rows: Row[] };
type Sort = "count" | "bytes" | "unread" | "latest";

const SORTS: { id: Sort; label: string }[] = [
  { id: "count", label: "Most emails" },
  { id: "bytes", label: "Most space" },
  { id: "unread", label: "Most unread" },
  { id: "latest", label: "Latest" },
];
const iconLink =
  "inline-flex size-8 items-center justify-center rounded-lg text-muted-foreground hover:bg-muted hover:text-foreground";

function newRuleLink(senders: string[], keep = false): string {
  const params = new URLSearchParams();
  for (const s of senders) params.append("sender", s);
  if (keep) params.set("action", "keep");
  return `/rules/new?${params}`;
}

/**
 * Senders without a rule (D-041): every sender should have one, even one that keeps their mail.
 * Make a rule for one sender, or tick several and group them: a new rule, an existing rule, or
 * Keep (do nothing) in one click.
 */
export function NoRuleTab() {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [sort, setSort] = useState<Sort>("count");
  const [search, setSearch] = useState("");
  const [limit, setLimit] = useState(100);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [target, setTarget] = useState("");
  const [done, setDone] = useState<{ text: string; rule: Rule } | null>(null);

  const page = useQuery({
    queryKey: ["analysis", "no-rule", sort, search, limit],
    queryFn: () =>
      api.get<Page>(
        `/analysis/senders/without-rule?${new URLSearchParams({
          sort,
          q: search,
          limit: String(limit),
        })}`,
      ),
    placeholderData: (previous) => previous,
  });
  const rules = useQuery({ queryKey: ["rules"], queryFn: () => api.get<Rule[]>("/rules") });

  const after = (rule: Rule, text: string) => {
    setDone({ rule, text });
    setPicked(new Set());
    setTarget("");
    void queryClient.invalidateQueries({ queryKey: ["analysis", "no-rule"] });
    void queryClient.invalidateQueries({ queryKey: ["rules"] });
  };
  const keep = useMutation({
    mutationFn: (senders: string[]) => api.post<Rule>("/rules/keep", { senders }),
    onSuccess: (rule, senders) =>
      after(rule, `${formatNumber(senders.length)} kept as they are, in “${rule.name}”.`),
  });
  const addTo = useMutation({
    mutationFn: ({ id, senders }: { id: number; senders: string[] }) =>
      api.post<Rule>(`/rules/${id}/senders`, { senders }),
    onSuccess: (rule, { senders }) =>
      after(
        rule,
        `${formatNumber(senders.length)} added to “${rule.name}”.` +
          (rule.approved ? "" : " It acts on more mail now: preview and approve it again."),
      ),
  });
  const error = keep.error ?? addTo.error;

  const data = page.data;
  const rows = data?.rows ?? [];
  const list = [...picked];
  const allOnPage = rows.length > 0 && rows.every((r) => picked.has(r.key));
  const toggle = (key: string) =>
    setPicked((p) => {
      const next = new Set(p);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });

  return (
    <div className="flex flex-col gap-4">
      {data && (
        <Card className="flex flex-col gap-2 p-4">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <p className="text-sm">
              <span className="text-lg font-semibold tabular-nums">
                {formatNumber(data.covered)}
              </span>{" "}
              of {formatNumber(data.senders)} senders have a rule.{" "}
              <span className="text-muted-foreground">
                {data.senders - data.covered === 0
                  ? "Every sender is covered."
                  : `${formatNumber(data.senders - data.covered)} to go.`}
              </span>
            </p>
            <Link to="/rules" className="text-sm text-primary underline-offset-4 hover:underline">
              See all rules
            </Link>
          </div>
          <Bar
            value={data.covered}
            max={Math.max(1, data.senders)}
            label={`${formatNumber(data.covered)} of ${formatNumber(data.senders)} senders have a rule`}
          />
          <p className="text-xs text-muted-foreground">
            A rule naming the address or its domain counts, even paused or not yet approved. A rule
            can be Keep (do nothing): their mail is left alone on purpose.
          </p>
        </Card>
      )}

      {done && (
        <p role="status" className="rounded-lg border bg-muted/40 p-3 text-sm">
          {done.text}{" "}
          <Link
            to={`/rules/${done.rule.id}`}
            className="text-primary underline-offset-4 hover:underline"
          >
            Open the rule
          </Link>
        </p>
      )}
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error instanceof ApiError ? error.message : "Something went wrong. Try again."}
        </p>
      )}

      <Card>
        <div className="flex flex-wrap items-center gap-3 p-4">
          <div className="relative w-full max-w-xs">
            <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input
              aria-label="Search senders without a rule"
              placeholder="Search name or address"
              className="pl-9"
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setLimit(100);
              }}
            />
          </div>
          <div className="inline-flex rounded-lg border p-1" role="radiogroup" aria-label="Sort by">
            {SORTS.map((o) => (
              <button
                key={o.id}
                type="button"
                role="radio"
                aria-checked={sort === o.id}
                onClick={() => setSort(o.id)}
                className={cn(
                  "rounded-md px-3 py-1 text-sm transition",
                  sort === o.id
                    ? "bg-accent text-accent-foreground"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {o.label}
              </button>
            ))}
          </div>
        </div>

        {picked.size > 0 && (
          <div
            className="flex flex-wrap items-center gap-2 border-t bg-accent/40 px-4 py-2.5 text-sm"
            role="region"
            aria-label="Picked senders"
          >
            <span className="font-medium">{formatNumber(picked.size)} picked:</span>
            <Button size="sm" onClick={() => navigate(newRuleLink(list))}>
              <Workflow />
              New rule for them
            </Button>
            <span className="flex items-center gap-1">
              <select
                aria-label="Add them to a rule"
                className="h-8 max-w-56 rounded-lg border bg-card px-2 text-sm"
                value={target}
                onChange={(e) => setTarget(e.target.value)}
              >
                <option value="">Add to a rule…</option>
                {(rules.data ?? []).map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.name}
                    {isKeep(r) ? " (keeps)" : ""}
                  </option>
                ))}
              </select>
              <Button
                size="sm"
                variant="secondary"
                disabled={!target || addTo.isPending}
                onClick={() => addTo.mutate({ id: Number(target), senders: list })}
              >
                Add
              </Button>
            </span>
            <Button
              size="sm"
              variant="secondary"
              disabled={keep.isPending}
              onClick={() => keep.mutate(list)}
            >
              <ShieldCheck />
              Keep (do nothing)
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setPicked(new Set())}>
              Clear
            </Button>
          </div>
        )}

        {!data ? (
          <LoaderCircle className="m-5 size-5 animate-spin text-muted-foreground" />
        ) : rows.length === 0 ? (
          <p className="border-t p-5 text-sm text-muted-foreground">
            {search ? "No sender without a rule matches." : "Every sender has a rule."}
          </p>
        ) : (
          <div className="overflow-x-auto border-t">
            <table className="w-full min-w-[48rem] text-sm">
              <thead className="text-left text-xs text-muted-foreground">
                <tr className="border-b">
                  <th className="w-10 px-4 py-2">
                    <input
                      type="checkbox"
                      aria-label="Pick every sender shown"
                      className="size-4 accent-[var(--primary)]"
                      checked={allOnPage}
                      onChange={() =>
                        setPicked(allOnPage ? new Set() : new Set(rows.map((r) => r.key)))
                      }
                    />
                  </th>
                  <th className="px-2 py-2 font-medium">Sender</th>
                  <th className="px-3 py-2 text-right font-medium">Emails</th>
                  <th className="px-3 py-2 text-right font-medium">Space</th>
                  <th className="w-36 px-3 py-2 font-medium">Unread</th>
                  <th className="px-3 py-2 font-medium">Latest</th>
                  <th className="px-5 py-2 text-right font-medium">
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.key} className="border-b last:border-0 hover:bg-muted/40">
                    <td className="px-4 py-2.5">
                      <input
                        type="checkbox"
                        aria-label={`Pick ${row.key}`}
                        className="size-4 accent-[var(--primary)]"
                        checked={picked.has(row.key)}
                        onChange={() => toggle(row.key)}
                      />
                    </td>
                    <td className="max-w-72 px-2 py-2.5">
                      <p className="truncate font-medium">{row.name || row.key}</p>
                      {row.name && (
                        <p className="truncate text-xs text-muted-foreground">{row.key}</p>
                      )}
                    </td>
                    <td className="px-3 py-2.5 text-right tabular-nums">
                      {formatNumber(row.count)}
                    </td>
                    <td className="px-3 py-2.5 text-right tabular-nums">
                      {formatBytes(row.bytes)}
                    </td>
                    <td className="px-3 py-2.5">
                      <div className="flex items-center gap-2">
                        <Bar
                          value={row.unread_share}
                          max={1}
                          label={`${formatPercent(row.unread_share)} unread`}
                        />
                        <span className="w-9 text-right text-xs tabular-nums">
                          {formatPercent(row.unread_share)}
                        </span>
                      </div>
                    </td>
                    <td className="px-3 py-2.5 tabular-nums">{formatDate(row.last_received)}</td>
                    <td className="px-5 py-2.5">
                      <div className="flex justify-end gap-1">
                        <Link
                          to={mailLink({ sender: row.key })}
                          title="See their mail"
                          aria-label={`See mail from ${row.key}`}
                          className={iconLink}
                        >
                          <MailOpen className="size-4" />
                        </Link>
                        <Button
                          variant="ghost"
                          size="sm"
                          disabled={keep.isPending}
                          onClick={() => keep.mutate([row.key])}
                          aria-label={`Keep mail from ${row.key} as it is`}
                        >
                          <ShieldCheck />
                          Keep
                        </Button>
                        <Link
                          to={newRuleLink([row.key])}
                          aria-label={`Make a rule for ${row.key}`}
                          className="inline-flex h-8 items-center gap-1.5 rounded-lg px-2.5 text-sm text-muted-foreground hover:bg-muted hover:text-foreground [&_svg]:size-4"
                        >
                          <Workflow />
                          Rule…
                        </Link>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {data && data.total > rows.length && (
          <div className="flex items-center justify-between gap-3 border-t px-4 py-2.5 text-sm">
            <span className="text-muted-foreground">
              {formatNumber(rows.length)} of {formatNumber(data.total)} shown
            </span>
            <Button size="sm" variant="secondary" onClick={() => setLimit((n) => n + 100)}>
              Show more
            </Button>
          </div>
        )}
      </Card>
    </div>
  );
}
