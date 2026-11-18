import { useQuery } from "@tanstack/react-query";
import { LoaderCircle } from "lucide-react";
import { useState } from "react";

import { Button, Input } from "@/components/ui";
import { Dialog } from "@/components/ui/dialog";
import { api, ApiError } from "@/lib/api";
import type { ActionPreview, Keep, SenderBreakdown } from "@/lib/mail";
import { formatBytes, formatDate, formatNumber } from "@/lib/utils";

/** yyyy-mm-dd (this browser's day) -> the moment it starts, as ISO; plusDays for an end. */
function dayStart(day: string, plusDays = 0): string {
  const [y = 1970, m = 1, d = 1] = day.split("-").map(Number);
  return new Date(y, m - 1, d + plusDays).toISOString();
}

function Check({
  label,
  detail,
  checked,
  onChange,
}: {
  label: string;
  detail: string;
  checked: boolean;
  onChange: (on: boolean) => void;
}) {
  return (
    <label className="flex items-center gap-2 text-sm">
      <input
        type="checkbox"
        className="size-4 accent-[var(--primary)]"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
      />
      <span className="flex-1">{label}</span>
      <span className="text-xs text-muted-foreground tabular-nums">{detail}</span>
    </label>
  );
}

function toggle(list: string[], key: string, on: boolean): string[] {
  return on ? [...list, key] : list.filter((k) => k !== key);
}

/**
 * "All except" for one sender (D-040): tick what to keep (Gmail tabs, AI categories, a date
 * range); the rest goes on to the action dialog (Bin or Archive, with its confirmation).
 */
export function ExceptDialog({
  sender,
  onClose,
  onContinue,
}: {
  sender: string | null;
  onClose: () => void;
  onContinue: (keep: Keep, text: string) => void;
}) {
  const [tabs, setTabs] = useState<string[]>([]);
  const [ai, setAi] = useState<string[]>([]);
  const [unsorted, setUnsorted] = useState(true);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");

  const breakdown = useQuery({
    queryKey: ["sender-breakdown", sender],
    queryFn: () =>
      api.get<SenderBreakdown>(
        `/analysis/sender-breakdown?${new URLSearchParams({ sender: sender ?? "" })}`,
      ),
    enabled: sender !== null,
  });
  const data = breakdown.data;

  const keep: Keep = {};
  if (tabs.length) keep.categories = tabs;
  if (ai.length) {
    keep.ai = ai;
    if (unsorted && (data?.unclassified ?? 0) > 0) keep.unclassified = true;
  }
  if (from) keep.after = dayStart(from);
  if (to) keep.before = dayStart(to, 1);
  const badRange = Boolean(from && to && from > to);
  const chosen = Object.keys(keep).length > 0 && !badRange;

  const preview = useQuery({
    queryKey: ["action-preview", { sender, keep }],
    queryFn: () => api.post<ActionPreview>("/mail/actions/preview", { sender, keep }),
    enabled: sender !== null && chosen,
    gcTime: 0,
  });

  const tabName = (k: string) => data?.categories.find((c) => c.key === k)?.name ?? k;
  const aiName = (k: string) => data?.ai.find((c) => c.key === k)?.name ?? k;
  const text = [
    ...tabs.map(tabName),
    ...ai.map(aiName),
    ...(keep.unclassified ? ["not categorised yet"] : []),
    ...(from || to ? [`${from || "the start"} to ${to || "now"}`] : []),
  ].join(", ");
  const left = data && preview.data ? data.count - preview.data.count : null;

  return (
    <Dialog
      open={sender !== null}
      onClose={onClose}
      title={`All mail from ${sender ?? ""} except…`}
      className="w-[min(34rem,calc(100vw-2rem))]"
    >
      {!data ? (
        <LoaderCircle className="size-5 animate-spin text-muted-foreground" />
      ) : (
        <>
          <p className="text-sm text-muted-foreground">
            {formatNumber(data.count)} emails, {formatBytes(data.bytes)}, from{" "}
            {formatDate(data.oldest)} to {formatDate(data.newest)}. Tick what to keep; everything
            else goes on to Bin or Archive. Starred emails are always kept.
          </p>

          <fieldset className="flex flex-col gap-2">
            <legend className="mb-1 text-xs font-medium text-muted-foreground">
              Keep these Gmail tabs
            </legend>
            {data.categories.map((c) => (
              <Check
                key={c.key}
                label={c.name}
                detail={`${formatNumber(c.count)} · ${formatBytes(c.bytes)}`}
                checked={tabs.includes(c.key)}
                onChange={(on) => setTabs(toggle(tabs, c.key, on))}
              />
            ))}
          </fieldset>

          {data.ai.length > 0 && (
            <fieldset className="flex flex-col gap-2">
              <legend className="mb-1 text-xs font-medium text-muted-foreground">
                Keep these AI categories
              </legend>
              {data.ai.map((c) => (
                <Check
                  key={c.key}
                  label={c.name}
                  detail={`${formatNumber(c.count)} · ${formatBytes(c.bytes)}`}
                  checked={ai.includes(c.key)}
                  onChange={(on) => setAi(toggle(ai, c.key, on))}
                />
              ))}
              {ai.length > 0 && data.unclassified > 0 && (
                <Check
                  label="Also keep emails not categorised yet"
                  detail={formatNumber(data.unclassified)}
                  checked={unsorted}
                  onChange={setUnsorted}
                />
              )}
            </fieldset>
          )}

          <fieldset className="flex flex-col gap-2">
            <legend className="mb-1 text-xs font-medium text-muted-foreground">
              Keep emails received between
            </legend>
            <div className="flex flex-wrap items-center gap-2">
              <Input
                type="date"
                aria-label="Keep from"
                className="w-auto"
                value={from}
                onChange={(e) => setFrom(e.target.value)}
              />
              <span className="text-sm text-muted-foreground">and</span>
              <Input
                type="date"
                aria-label="Keep to"
                className="w-auto"
                value={to}
                onChange={(e) => setTo(e.target.value)}
              />
            </div>
            {badRange && (
              <p role="alert" className="text-sm text-danger">
                The range ends before it starts.
              </p>
            )}
          </fieldset>

          <p className="text-sm" role="status">
            {!chosen ? (
              <span className="text-muted-foreground">Tick something to keep.</span>
            ) : preview.data && left !== null ? (
              <>
                <span className="font-semibold tabular-nums">
                  {formatNumber(preview.data.count)}
                </span>{" "}
                emails ({formatBytes(preview.data.bytes)}) to bin or archive; keeping{" "}
                {formatNumber(left)}
                {preview.data.starred_kept > 0 &&
                  ` (${formatNumber(preview.data.starred_kept)} of them starred)`}
                .
              </>
            ) : preview.error ? (
              <span className="text-danger">
                {preview.error instanceof ApiError ? preview.error.message : "Couldn't count them."}
              </span>
            ) : (
              <LoaderCircle className="size-4 animate-spin text-muted-foreground" />
            )}
          </p>

          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={onClose}>
              Cancel
            </Button>
            <Button
              disabled={!chosen || !preview.data || preview.data.count === 0}
              onClick={() => onContinue(keep, text)}
            >
              Continue…
            </Button>
          </div>
        </>
      )}
    </Dialog>
  );
}
