import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  ArrowDown,
  ArrowUp,
  Copy,
  KeyRound,
  LoaderCircle,
  Plus,
  Save,
  Sparkles,
  X,
} from "lucide-react";
import { useState } from "react";

import { AiPauseControls } from "@/components/ai-pause";
import { Bar } from "@/components/bars";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
} from "@/components/ui";
import { Dialog } from "@/components/ui/dialog";
import { api, ApiError, type AiCategory, type CategoryStatus } from "@/lib/api";
import { useCategories } from "@/lib/categories";
import { formatDateTime, formatNumber } from "@/lib/utils";

function errorText(error: unknown): string {
  return error instanceof ApiError ? error.message : "Something went wrong. Try again.";
}

/** Seen in the last 15 minutes: the worker is running (it asks at least every 5). */
function isOnline(lastSeen: string | null): boolean {
  return lastSeen !== null && Date.now() - new Date(lastSeen).getTime() < 15 * 60 * 1000;
}

function WorkerKey({ connected }: { connected: boolean }) {
  const queryClient = useQueryClient();
  const [token, setToken] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const make = useMutation({
    mutationFn: () => api.post<{ token: string }>("/categories/token"),
    onSuccess: (answer) => {
      setToken(answer.token);
      void queryClient.invalidateQueries({ queryKey: ["categories"] });
    },
  });
  const revoke = useMutation({
    mutationFn: () => api.delete<void>("/categories/token"),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["categories"] }),
  });
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button variant="secondary" size="sm" onClick={() => make.mutate()} disabled={make.isPending}>
        <KeyRound />
        {connected ? "Make a new worker key" : "Make a worker key"}
      </Button>
      {connected && (
        <Button
          variant="ghost"
          size="sm"
          onClick={() => revoke.mutate()}
          disabled={revoke.isPending}
        >
          Remove the key
        </Button>
      )}
      {(make.isError || revoke.isError) && (
        <p role="alert" className="text-sm text-danger">
          {errorText(make.error ?? revoke.error)}
        </p>
      )}
      <Dialog open={token !== null} onClose={() => setToken(null)} title="The worker key">
        <p className="text-sm text-muted-foreground">
          Put it in <code>.env.worker</code> on your GPU PC as <code>MAILTIDY_WORKER_KEY</code>. It
          is shown only now; a new key stops the old one working.
        </p>
        <code className="block rounded-md bg-muted px-3 py-2 text-sm break-all">{token}</code>
        <div className="flex justify-end gap-2">
          <Button
            variant="secondary"
            onClick={() => {
              void navigator.clipboard?.writeText(token ?? "");
              setCopied(true);
            }}
          >
            <Copy />
            {copied ? "Copied" : "Copy"}
          </Button>
          <Button onClick={() => setToken(null)}>Done</Button>
        </div>
      </Dialog>
    </div>
  );
}

function ListEditor({ status }: { status: CategoryStatus }) {
  const queryClient = useQueryClient();
  const [rows, setRows] = useState<AiCategory[]>(status.categories);
  const changed = JSON.stringify(rows) !== JSON.stringify(status.categories);
  const save = useMutation({
    mutationFn: () =>
      api.put<CategoryStatus>("/categories", {
        categories: rows.map((r) => ({ key: r.key || null, name: r.name, hint: r.hint })),
      }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["categories"] }),
  });
  const update = (i: number, patch: Partial<AiCategory>) =>
    setRows((rs) => rs.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  const move = (i: number, by: number) =>
    setRows((rs) => {
      const next = [...rs];
      const [item] = next.splice(i, 1);
      next.splice(i + by, 0, item!);
      return next;
    });

  return (
    <div className="flex flex-col gap-3">
      <ul className="flex flex-col gap-2" aria-label="Categories">
        {rows.map((row, i) => (
          <li key={row.key || `new-${i}`} className="flex flex-wrap items-center gap-2">
            <Input
              aria-label={`Category ${i + 1} name`}
              className="w-44"
              maxLength={60}
              value={row.name}
              onChange={(e) => update(i, { name: e.target.value })}
            />
            <Input
              aria-label={`Category ${i + 1} description`}
              className="min-w-48 flex-1"
              maxLength={300}
              placeholder="What belongs here (helps the model)"
              value={row.hint}
              onChange={(e) => update(i, { hint: e.target.value })}
            />
            <Button
              variant="ghost"
              size="icon"
              aria-label="Move up"
              disabled={i === 0}
              onClick={() => move(i, -1)}
            >
              <ArrowUp />
            </Button>
            <Button
              variant="ghost"
              size="icon"
              aria-label="Move down"
              disabled={i === rows.length - 1}
              onClick={() => move(i, 1)}
            >
              <ArrowDown />
            </Button>
            <Button
              variant="ghost"
              size="icon"
              aria-label={`Remove ${row.name || "category"}`}
              disabled={rows.length <= 1}
              onClick={() => setRows((rs) => rs.filter((_, j) => j !== i))}
            >
              <X />
            </Button>
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap items-center gap-2">
        <Button
          variant="ghost"
          size="sm"
          disabled={rows.length >= 20}
          onClick={() => setRows((rs) => [...rs, { key: "", name: "", hint: "" }])}
        >
          <Plus /> Add a category
        </Button>
        {changed && (
          <>
            <Button
              size="sm"
              onClick={() => save.mutate()}
              disabled={save.isPending || rows.some((r) => !r.name.trim())}
            >
              {save.isPending ? <LoaderCircle className="animate-spin" /> : <Save />}
              Save the list
            </Button>
            <span className="text-xs text-warning">
              Saving a changed list categorises every email again.
            </span>
          </>
        )}
        {save.isError && (
          <p role="alert" className="text-sm text-danger">
            {errorText(save.error)}
          </p>
        )}
      </div>
      <p className="text-xs text-muted-foreground">
        Emails that fit none of these are &quot;Other&quot;.
      </p>
    </div>
  );
}

export function AiCategoriesCard() {
  const status = useCategories();
  const data = status.data;
  const online = isOnline(data?.worker_last_seen ?? null);
  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center gap-2">
          <CardTitle>AI categories</CardTitle>
          {data?.pause.paused && data.worker_connected && <Badge tone="warning">Paused</Badge>}
          {data &&
            (online ? (
              <Badge tone="success">
                <Sparkles className="size-3" /> Worker running
              </Badge>
            ) : data.worker_connected ? (
              <Badge tone="warning">Worker not seen lately</Badge>
            ) : (
              <Badge>Off</Badge>
            ))}
        </div>
        <CardDescription>
          A model on your own GPU PC sorts emails into these categories (sender, subject and the
          start of the text go only to that PC). Rules can then use a category.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-5">
        {!data ? (
          <LoaderCircle className="size-5 animate-spin text-muted-foreground" />
        ) : (
          <>
            {data.worker_connected && <AiPauseControls pause={data.pause} />}
            {data.worker_connected && (
              <div className="flex flex-col gap-2 text-sm">
                <div className="flex items-center gap-3">
                  <Bar
                    value={data.classified}
                    max={Math.max(1, data.messages)}
                    label={`${formatNumber(data.classified)} of ${formatNumber(data.messages)} categorised`}
                  />
                  <span className="shrink-0 tabular-nums">
                    {formatNumber(data.classified)} of {formatNumber(data.messages)}
                  </span>
                </div>
                <p className="text-xs text-muted-foreground">
                  {data.worker_last_seen
                    ? `Last asked for work ${formatDateTime(data.worker_last_seen)}${data.worker_model ? ` (${data.worker_model})` : ""}.`
                    : "The worker hasn't connected yet: start it on the PC (docs/AI_CATEGORIES.md)."}
                  {data.remaining > 0 &&
                    ` ${formatNumber(data.remaining)} still to do, newest first.`}
                </p>
              </div>
            )}
            <WorkerKey connected={data.worker_connected} />
            <ListEditor key={data.version} status={data} />
          </>
        )}
      </CardContent>
    </Card>
  );
}
