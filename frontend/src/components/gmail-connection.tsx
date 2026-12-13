import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CircleAlert, ListChecks, LoaderCircle, Mail, RefreshCw, Unplug } from "lucide-react";
import { useState } from "react";

import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui";
import { Dialog } from "@/components/ui/dialog";
import { api, ApiError, type GmailStatus, type Queued } from "@/lib/api";
import { queuedText } from "@/lib/jobs";
import { needsReconnect, useGmailStatus } from "@/lib/gmail";
import { formatDateTime, formatInterval, formatNumber, formatWhen } from "@/lib/utils";

function errorText(error: unknown): string {
  return error instanceof ApiError ? error.message : "Something went wrong. Try again.";
}

export function SyncProgress({ status }: { status: GmailStatus }) {
  const sync = status.sync;
  if (!sync) return null;
  if (sync.state === "running") {
    const pct = sync.total ? Math.min(100, Math.round((sync.done / sync.total) * 100)) : null;
    return (
      <div className="flex flex-col gap-2" role="status">
        <div className="flex items-center gap-2 text-sm">
          <LoaderCircle className="size-4 animate-spin text-primary" />
          {sync.kind === "full" ? "Reading your whole mailbox" : "Fetching what changed"}
          {sync.total !== null && (
            <span className="text-muted-foreground tabular-nums">
              {formatNumber(sync.done)} of {formatNumber(sync.total)}
            </span>
          )}
        </div>
        <div className="h-2 w-full overflow-hidden rounded-full bg-muted">
          <div
            className="h-full rounded-full bg-primary transition-[width]"
            style={{ width: `${pct ?? 5}%` }}
          />
        </div>
      </div>
    );
  }
  if (sync.state === "error" && needsReconnect(status)) {
    return (
      <p className="flex items-start gap-2 text-sm text-danger" role="alert">
        <CircleAlert className="mt-0.5 size-4 shrink-0" />
        Last sync failed: Google has ended this app&apos;s access to Gmail (its sign-in was revoked
        or expired). Syncs and rules can&apos;t run until you press Reconnect Gmail in Settings;
        your synced data is kept.
      </p>
    );
  }
  if (sync.state === "error") {
    return (
      <p className="flex items-start gap-2 text-sm text-danger" role="alert">
        <CircleAlert className="mt-0.5 size-4 shrink-0" />
        Last sync failed: {sync.error} Sync now carries on where it stopped.
      </p>
    );
  }
  return (
    <p className="text-sm text-muted-foreground">
      Last synced {formatDateTime(sync.last_sync_at)}.{" "}
      {status.sync_queued
        ? "A sync is waiting in the queue."
        : status.next_sync_at
          ? `Next sync ${formatWhen(status.next_sync_at)}, then the rules.`
          : "Automatic syncs are off."}
    </p>
  );
}

/** How often to sync on its own; the approved rules run after each one (D-035). */
function SyncFrequency({ status }: { status: GmailStatus }) {
  const queryClient = useQueryClient();
  const save = useMutation({
    mutationFn: (hours: number) =>
      api.put<GmailStatus>("/gmail/schedule", { sync_interval_hours: hours }),
    onSuccess: (next) => {
      queryClient.setQueryData(["gmail-status"], next);
      void queryClient.invalidateQueries({ queryKey: ["rules"] });
    },
  });
  return (
    <div className="flex flex-col gap-1.5">
      <label className="flex flex-wrap items-center gap-2 text-sm">
        <span className="text-muted-foreground">Sync on its own</span>
        <select
          className="h-8 rounded-lg border bg-card px-2 text-sm"
          value={status.sync_interval_hours}
          disabled={save.isPending}
          onChange={(e) => save.mutate(Number(e.target.value))}
        >
          {status.sync_interval_choices.map((h) => (
            <option key={h} value={h}>
              {h === 0 ? "Off (only when I press Sync now)" : formatInterval(h)}
            </option>
          ))}
        </select>
        {save.isPending && <LoaderCircle className="size-4 animate-spin text-muted-foreground" />}
      </label>
      <p className="text-xs text-muted-foreground">
        {status.sync_interval_hours === 0
          ? "Approved rules then run only with Sync and run rules, or a rule's Run now."
          : "Approved rules run after each of these syncs."}
      </p>
      {save.isError && (
        <p role="alert" className="text-sm text-danger">
          {errorText(save.error)}
        </p>
      )}
    </div>
  );
}

/** Settings › Gmail connection: connect, sync now, disconnect. */
export function GmailConnectionCard({ notice }: { notice?: { ok: boolean; text: string } | null }) {
  const queryClient = useQueryClient();
  const status = useGmailStatus();
  const [confirmDisconnect, setConfirmDisconnect] = useState(false);
  // After Sync now, offer to run the rules once that sync is done (D-046): the last sync time
  // when it was pressed, so the dialog opens when a newer sync has finished.
  const [offerAfter, setOfferAfter] = useState<{ since: string | null } | null>(null);

  const refresh = () => queryClient.invalidateQueries({ queryKey: ["gmail-status"] });
  const connect = useMutation({
    mutationFn: () => api.post<{ url: string }>("/gmail/oauth/start"),
    onSuccess: ({ url }) => window.location.assign(url),
  });
  const syncNow = useMutation({
    mutationFn: ({ full, runRules }: { full: boolean; runRules: boolean }) =>
      api.post<Queued & { started: boolean }>("/gmail/sync", { full, run_rules: runRules }),
    onSettled: () => {
      void refresh();
      void queryClient.invalidateQueries({ queryKey: ["jobs"] });
    },
  });
  const disconnect = useMutation({
    mutationFn: () => api.post("/gmail/disconnect"),
    onSuccess: () => {
      setConfirmDisconnect(false);
      void queryClient.invalidateQueries();
    },
  });

  const data = status.data;
  const running = data?.sync?.state === "running";
  const error = connect.error ?? syncNow.error ?? disconnect.error;
  const rulesToRun = data?.rules_to_run ?? 0;
  const offerOpen =
    offerAfter !== null &&
    rulesToRun > 0 &&
    data?.sync?.state === "idle" &&
    !data.sync_queued &&
    data.sync.last_sync_at !== offerAfter.since;

  const startSync = (full: boolean, runRules: boolean) => {
    setOfferAfter(
      runRules || rulesToRun === 0 ? null : { since: data?.sync?.last_sync_at ?? null },
    );
    syncNow.mutate({ full, runRules });
  };

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center gap-2">
          <CardTitle>Gmail connection</CardTitle>
          {data?.connected ? <Badge tone="success">Connected</Badge> : <Badge>Not connected</Badge>}
        </div>
        <CardDescription>
          Permission to read, label and move mail to the Bin; never permanent deletion. Only
          metadata (sender, subject, date, size, labels) is stored for the analysis; the token is
          encrypted on the server.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {notice && (
          <p role="status" className={notice.ok ? "text-sm text-success" : "text-sm text-danger"}>
            {notice.text}
          </p>
        )}
        {status.isPending && <LoaderCircle className="size-5 animate-spin text-muted-foreground" />}
        {data && !data.connected && !data.configured && (
          <p className="text-sm text-muted-foreground">
            Google isn&apos;t set up on this server yet: it needs <code>GOOGLE_CLIENT_ID</code> and{" "}
            <code>GOOGLE_CLIENT_SECRET</code> (docs/GOOGLE_SETUP.md).
          </p>
        )}
        {data && !data.connected && (
          <div>
            <Button
              onClick={() => connect.mutate()}
              disabled={!data.configured || connect.isPending}
            >
              {connect.isPending ? <LoaderCircle className="animate-spin" /> : <Mail />}
              Connect Gmail
            </Button>
          </div>
        )}
        {data?.connected && (
          <>
            <dl className="grid gap-x-6 gap-y-1 text-sm sm:grid-cols-[auto_1fr]">
              <dt className="text-muted-foreground">Account</dt>
              <dd className="font-medium">{data.email}</dd>
              <dt className="text-muted-foreground">Emails analysed</dt>
              <dd className="tabular-nums">{formatNumber(data.messages)}</dd>
              <dt className="text-muted-foreground">Connected</dt>
              <dd>{formatDateTime(data.connected_at)}</dd>
            </dl>
            <SyncProgress status={data} />
            {syncNow.data?.queued && data.sync_queued && (
              <p role="status" className="text-sm text-muted-foreground">
                {queuedText(syncNow.data.ahead)}
              </p>
            )}
            <SyncFrequency status={data} />
            <div className="flex flex-wrap gap-2">
              <Button
                variant="secondary"
                onClick={() => startSync(false, false)}
                disabled={syncNow.isPending}
              >
                <RefreshCw />
                Sync now
              </Button>
              <Button
                variant="secondary"
                onClick={() => startSync(false, true)}
                disabled={syncNow.isPending || rulesToRun === 0}
                title={rulesToRun === 0 ? "No approved rules to run" : undefined}
              >
                <ListChecks />
                Sync and run rules
              </Button>
              <Button
                variant="ghost"
                onClick={() => startSync(true, false)}
                disabled={syncNow.isPending}
              >
                Full re-sync
              </Button>
              <Button
                variant={needsReconnect(data) ? "primary" : "ghost"}
                onClick={() => connect.mutate()}
                disabled={!data.configured || connect.isPending}
              >
                {connect.isPending ? <LoaderCircle className="animate-spin" /> : <Mail />}
                Reconnect Gmail
              </Button>
              <Button variant="ghost" onClick={() => setConfirmDisconnect(true)} disabled={running}>
                <Unplug />
                Disconnect
              </Button>
            </div>
          </>
        )}
        {error && (
          <p role="alert" className="text-sm text-danger">
            {errorText(error)}
          </p>
        )}
      </CardContent>

      <Dialog open={offerOpen} onClose={() => setOfferAfter(null)} title="Sync finished">
        <p className="text-sm text-muted-foreground">
          Run your{" "}
          {rulesToRun === 1 ? "approved rule" : `${formatNumber(rulesToRun)} approved rules`} now?
          It syncs once more, then each rule acts on what matches, as after an automatic sync: never
          on starred mail, and a rule matching more than 500 emails waits for your OK on the Rules
          page.
        </p>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setOfferAfter(null)}>
            Not now
          </Button>
          <Button onClick={() => startSync(false, true)}>
            <ListChecks />
            Run the rules
          </Button>
        </div>
      </Dialog>

      <Dialog
        open={confirmDisconnect}
        onClose={() => setConfirmDisconnect(false)}
        title="Disconnect Gmail?"
      >
        <p className="text-sm text-muted-foreground">
          The app forgets its access token (and tells Google) and deletes the synced metadata. Your
          mail in Gmail and anything archived on the server are not touched. You can connect again
          at any time.
        </p>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setConfirmDisconnect(false)}>
            Cancel
          </Button>
          <Button
            variant="danger"
            onClick={() => disconnect.mutate()}
            disabled={disconnect.isPending}
          >
            {disconnect.isPending && <LoaderCircle className="animate-spin" />}
            Disconnect
          </Button>
        </div>
      </Dialog>
    </Card>
  );
}
