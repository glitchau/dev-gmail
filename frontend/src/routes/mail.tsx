import { useQuery } from "@tanstack/react-query";
import {
  Archive,
  ChevronLeft,
  ChevronRight,
  LoaderCircle,
  MailCheck,
  Paperclip,
  Search,
  Star,
  Tag,
  Trash2,
  X,
} from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";

import { ActionDialog, type Kind } from "@/components/action-dialog";
import { selectClass } from "@/components/condition-fields";
import { NeedsGmail } from "@/components/needs-gmail";
import { Badge, Button, Card, Input } from "@/components/ui";
import { api } from "@/lib/api";
import { useCategories } from "@/lib/categories";
import {
  filtersFrom,
  toText,
  useMailLabels,
  type MailPage as Page,
  type MailRow,
  type Selection,
} from "@/lib/mail";
import { cn, formatBytes, formatDate, formatNumber } from "@/lib/utils";

const GMAIL_CATEGORIES = ["primary", "social", "promotions", "updates", "forums"];
const CHIP_LABEL: Record<string, string> = {
  sender: "From",
  domain: "Domain",
  subject: "Subject has",
  to: "To",
  to_domain: "To domain",
};
const CHIP_KEYS = ["sender", "domain", "to", "to_domain", "subject"] as const;

/** yyyy-mm-dd in this browser's day <-> the ISO moment the API filters on. */
function toDay(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}
function fromDay(day: string, plusDays = 0): string {
  const [y = 1970, m = 1, d = 1] = day.split("-").map(Number);
  return new Date(y, m - 1, d + plusDays).toISOString();
}

function YesNo({
  label,
  value,
  onChange,
}: {
  label: string;
  value: string | null;
  onChange: (v: string) => void;
}) {
  return (
    <select
      aria-label={label}
      className={`${selectClass} w-auto`}
      value={value ?? ""}
      onChange={(e) => onChange(e.target.value)}
    >
      <option value="">{label}: any</option>
      <option value="true">{label}: yes</option>
      <option value="false">{label}: no</option>
    </select>
  );
}

function Row({
  row,
  checked,
  onToggle,
  aiName,
  threads,
  toFirst,
}: {
  toFirst: string;
  row: MailRow;
  checked: boolean;
  onToggle: () => void;
  aiName: string | null;
  threads: boolean;
}) {
  const navigate = useNavigate();
  return (
    <tr
      data-row
      tabIndex={-1}
      className={cn(
        "cursor-pointer border-b outline-none last:border-0 hover:bg-muted/40 focus:bg-accent",
        row.is_unread && "font-semibold",
      )}
      onClick={() => navigate(`/mail/${row.gmail_id}`)}
    >
      <td className="w-10 px-4 py-2" onClick={(e) => e.stopPropagation()}>
        <input
          type="checkbox"
          aria-label={`Select ${row.subject || "(no subject)"}`}
          className="size-4 accent-[var(--primary)]"
          checked={checked}
          onChange={onToggle}
        />
      </td>
      <td className="max-w-52 truncate px-2 py-2">
        {row.is_starred && (
          <Star className="mr-1 inline size-3.5 text-warning" aria-label="Starred" />
        )}
        {row.is_sent ? (
          <span title={row.recipients.join(", ")}>{toText(row.recipients, toFirst)}</span>
        ) : (
          row.from_name || row.from_email
        )}
      </td>
      <td className="max-w-[28rem] px-2 py-2">
        <Link
          to={`/mail/${row.gmail_id}`}
          className="flex items-center gap-2"
          onClick={(e) => e.stopPropagation()}
        >
          {row.has_attachments && (
            <Paperclip
              className="size-3.5 shrink-0 text-muted-foreground"
              aria-label="Has attachments"
            />
          )}
          <span className="truncate">{row.subject || "(no subject)"}</span>
          {threads && row.thread_count > 1 && (
            <span className="shrink-0 text-xs font-normal text-muted-foreground">
              {row.thread_count}
            </span>
          )}
          {aiName && (
            <Badge tone="accent" className="shrink-0 font-normal">
              {aiName}
            </Badge>
          )}
          {row.archived && (
            <Badge tone="success" className="shrink-0 font-normal">
              Archived
            </Badge>
          )}
        </Link>
      </td>
      <td className="px-2 py-2 font-normal tabular-nums whitespace-nowrap">
        {formatDate(row.received_at)}
      </td>
      <td className="px-4 py-2 text-right font-normal tabular-nums text-muted-foreground">
        {formatBytes(row.size_bytes)}
      </td>
    </tr>
  );
}

export function MailPage() {
  const [params, setParams] = useSearchParams();
  const filters = filtersFrom(params);
  const threads = params.get("threads") === "true";
  const sort = params.get("sort") ?? "newest";
  const page = Number(params.get("page") ?? "1") || 1;
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [allMatching, setAllMatching] = useState(false);
  const [acting, setActing] = useState<{ selection: Selection; kind: Kind } | null>(null);
  const categories = useCategories();
  const labels = useMailLabels();
  const aiNames = Object.fromEntries(
    (categories.data?.categories ?? []).map((c) => [c.key, c.name]),
  );

  const query = new URLSearchParams({ ...filters, sort, page: String(page) });
  if (threads) query.set("threads", "true");
  const mail = useQuery({
    queryKey: ["mail", query.toString()],
    queryFn: () => api.get<Page>(`/mail?${query}`),
    placeholderData: (previous) => previous,
  });
  const data = mail.data;
  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;
  const keyOf = (r: MailRow) => (threads ? r.thread_id : r.gmail_id);
  const onPage = data?.items.map(keyOf) ?? [];
  const pageChecked = onPage.length > 0 && onPage.every((k) => picked.has(k));

  function update(changes: Record<string, string | null>) {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(changes)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    if (!("page" in changes)) next.delete("page");
    setParams(next, { replace: true });
    setPicked(new Set());
    setAllMatching(false);
  }

  const selection: Selection = allMatching
    ? { filter: filters }
    : threads
      ? { threads: [...picked] }
      : { ids: [...picked] };
  const count = allMatching ? (data?.total ?? 0) : picked.size;

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h2 className="text-2xl font-semibold tracking-tight">Mail</h2>
        <p className="text-sm text-muted-foreground">
          Your mailbox as of the last sync. Open an email to read it; tick some to act on them.
        </p>
      </div>
      <NeedsGmail>
        <Card>
          <div className="flex flex-wrap items-center gap-2 p-4">
            <div className="relative w-full max-w-xs">
              <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
              <Input
                aria-label="Search sender and subject"
                data-shortcut="search"
                placeholder="Search sender and subject"
                className="pl-9"
                defaultValue={filters.q ?? ""}
                key={filters.q ?? ""}
                onKeyDown={(e) => {
                  if (e.key === "Enter") update({ q: e.currentTarget.value.trim() || null });
                }}
                onBlur={(e) => {
                  if ((filters.q ?? "") !== e.currentTarget.value.trim())
                    update({ q: e.currentTarget.value.trim() || null });
                }}
              />
            </div>
            <select
              aria-label="Gmail category"
              className={`${selectClass} w-auto`}
              value={filters.category ?? ""}
              onChange={(e) => update({ category: e.target.value || null })}
            >
              <option value="">Any Gmail category</option>
              {GMAIL_CATEGORIES.map((c) => (
                <option key={c} value={c}>
                  {c[0]!.toUpperCase() + c.slice(1)}
                </option>
              ))}
            </select>
            {categories.data && categories.data.categories.length > 0 && (
              <select
                aria-label="AI category"
                className={`${selectClass} w-auto`}
                value={filters.ai ?? ""}
                onChange={(e) => update({ ai: e.target.value || null })}
              >
                <option value="">Any AI category</option>
                {categories.data.categories.map((c) => (
                  <option key={c.key} value={c.key}>
                    {c.name}
                  </option>
                ))}
                <option value="other">Other</option>
              </select>
            )}
            <select
              aria-label="Label"
              className={`${selectClass} w-auto`}
              value={filters.label ?? ""}
              onChange={(e) => update({ label: e.target.value || null })}
            >
              <option value="">Any label</option>
              {(labels.data ?? []).map((l) => (
                <option key={l.id} value={l.id}>
                  {l.name}
                </option>
              ))}
            </select>
            <YesNo
              label="Sent by you"
              value={filters.sent ?? null}
              onChange={(v) => update({ sent: v || null })}
            />
            <YesNo
              label="Unread"
              value={filters.unread ?? null}
              onChange={(v) => update({ unread: v || null })}
            />
            <YesNo
              label="Starred"
              value={filters.starred ?? null}
              onChange={(v) => update({ starred: v || null })}
            />
            <YesNo
              label="Attachments"
              value={filters.attachments ?? null}
              onChange={(v) => update({ attachments: v || null })}
            />
            <label className="flex items-center gap-1 text-xs text-muted-foreground">
              From
              <Input
                type="date"
                aria-label="Received from"
                className="w-auto"
                value={toDay(filters.after ?? null)}
                onChange={(e) => update({ after: e.target.value ? fromDay(e.target.value) : null })}
              />
            </label>
            <label className="flex items-center gap-1 text-xs text-muted-foreground">
              To
              <Input
                type="date"
                aria-label="Received to"
                className="w-auto"
                value={
                  filters.before
                    ? toDay(new Date(new Date(filters.before).getTime() - 1).toISOString())
                    : ""
                }
                onChange={(e) =>
                  update({ before: e.target.value ? fromDay(e.target.value, 1) : null })
                }
              />
            </label>
          </div>
          {CHIP_KEYS.some((k) => filters[k]) && (
            <div className="flex flex-wrap gap-2 px-4 pb-3">
              {CHIP_KEYS.filter((k) => filters[k]).map((k) => (
                <span
                  key={k}
                  className="inline-flex items-center gap-1 rounded-full border bg-card py-0.5 pr-1 pl-3 text-sm"
                >
                  {CHIP_LABEL[k]}: {filters[k]}
                  <button
                    type="button"
                    aria-label={`Remove ${CHIP_LABEL[k]} filter`}
                    className="rounded-full p-1 text-muted-foreground hover:text-foreground"
                    onClick={() => update({ [k]: null })}
                  >
                    <X className="size-3" />
                  </button>
                </span>
              ))}
            </div>
          )}

          <div className="flex flex-wrap items-center justify-between gap-3 border-t px-4 py-2.5 text-sm">
            <div className="flex items-center gap-3">
              <div
                className="inline-flex rounded-lg border p-1"
                role="radiogroup"
                aria-label="Show"
              >
                {[
                  { v: false, label: "Emails" },
                  { v: true, label: "Conversations" },
                ].map((o) => (
                  <button
                    key={o.label}
                    type="button"
                    role="radio"
                    aria-checked={threads === o.v}
                    onClick={() => update({ threads: o.v ? "true" : null })}
                    className={cn(
                      "rounded-md px-3 py-1 text-sm transition",
                      threads === o.v
                        ? "bg-accent text-accent-foreground"
                        : "text-muted-foreground hover:text-foreground",
                    )}
                  >
                    {o.label}
                  </button>
                ))}
              </div>
              <select
                aria-label="Sort"
                className={`${selectClass} h-8 w-auto`}
                value={sort}
                onChange={(e) =>
                  update({ sort: e.target.value === "newest" ? null : e.target.value })
                }
              >
                <option value="newest">Newest first</option>
                <option value="oldest">Oldest first</option>
                <option value="largest">Largest first</option>
              </select>
            </div>
            <span className="text-muted-foreground">
              {data ? `${formatNumber(data.total)} ${threads ? "conversations" : "emails"}` : "…"}
            </span>
          </div>

          {count > 0 && (
            <div
              className="flex flex-wrap items-center gap-2 border-t bg-accent/40 px-4 py-2 text-sm"
              role="toolbar"
              aria-label="Act on the selected"
            >
              <span className="font-medium">
                {formatNumber(count)} selected{allMatching ? " (all matching)" : ""}
              </span>
              {pageChecked && !allMatching && data && data.total > onPage.length && (
                <Button variant="ghost" size="sm" onClick={() => setAllMatching(true)}>
                  Select all {formatNumber(data.total)} matching
                </Button>
              )}
              <span className="mx-1 h-5 w-px bg-border" />
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setActing({ selection, kind: "trash" })}
              >
                <Trash2 /> Bin
              </Button>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setActing({ selection, kind: "archive" })}
              >
                <Archive /> Archive
              </Button>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setActing({ selection, kind: "label" })}
              >
                <Tag /> Label
              </Button>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setActing({ selection, kind: "tidy" })}
              >
                <MailCheck /> Read / out of Inbox
              </Button>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => {
                  setPicked(new Set());
                  setAllMatching(false);
                }}
              >
                Clear
              </Button>
            </div>
          )}

          {!data ? (
            <LoaderCircle className="m-5 size-5 animate-spin text-muted-foreground" />
          ) : data.items.length === 0 ? (
            <p className="border-t p-6 text-sm text-muted-foreground">Nothing matches.</p>
          ) : (
            <div className="overflow-x-auto border-t">
              <table className="w-full min-w-[44rem] text-sm">
                <thead className="text-left text-xs text-muted-foreground">
                  <tr className="border-b">
                    <th className="w-10 px-4 py-2">
                      <input
                        type="checkbox"
                        aria-label="Select this page"
                        className="size-4 accent-[var(--primary)]"
                        checked={pageChecked}
                        onChange={() => {
                          setAllMatching(false);
                          setPicked((s) => {
                            const next = new Set(s);
                            for (const k of onPage) {
                              if (pageChecked) next.delete(k);
                              else next.add(k);
                            }
                            return next;
                          });
                        }}
                      />
                    </th>
                    <th className="px-2 py-2 font-medium">From</th>
                    <th className="px-2 py-2 font-medium">Subject</th>
                    <th className="px-2 py-2 font-medium">Date</th>
                    <th className="px-4 py-2 text-right font-medium">Size</th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((row) => (
                    <Row
                      key={keyOf(row)}
                      row={row}
                      threads={threads}
                      toFirst={filters.to ?? (filters.to_domain ? `@${filters.to_domain}` : "")}
                      checked={allMatching || picked.has(keyOf(row))}
                      aiName={
                        row.ai_category
                          ? (aiNames[row.ai_category] ??
                            (row.ai_category === "other" ? "Other" : null))
                          : null
                      }
                      onToggle={() => {
                        setAllMatching(false);
                        setPicked((s) => {
                          const next = new Set(s);
                          const k = keyOf(row);
                          if (next.has(k)) next.delete(k);
                          else if (next.size < 500) next.add(k);
                          return next;
                        });
                      }}
                    />
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {data && pages > 1 && (
            <div className="flex items-center justify-end gap-2 border-t px-4 py-2.5 text-sm">
              <Button
                variant="ghost"
                size="sm"
                disabled={page <= 1}
                onClick={() => update({ page: String(page - 1) })}
                aria-label="Previous page"
              >
                <ChevronLeft />
              </Button>
              <span className="tabular-nums">
                Page {page} of {formatNumber(pages)}
              </span>
              <Button
                variant="ghost"
                size="sm"
                disabled={page >= pages}
                onClick={() => update({ page: String(page + 1) })}
                aria-label="Next page"
              >
                <ChevronRight />
              </Button>
            </div>
          )}
        </Card>
        <ActionDialog
          key={acting ? `${acting.kind}-${count}` : "closed"}
          selection={acting?.selection ?? null}
          initial={acting?.kind ?? "trash"}
          title={`${formatNumber(count)} selected`}
          onClose={() => setActing(null)}
          onDone={() => {
            setPicked(new Set());
            setAllMatching(false);
          }}
        />
      </NeedsGmail>
    </div>
  );
}
