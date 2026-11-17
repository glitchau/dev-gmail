import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArchiveRestore,
  ArrowLeft,
  Download,
  LoaderCircle,
  Paperclip,
  ShieldCheck,
} from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router";

import { Badge, Button, Card, CardContent } from "@/components/ui";
import { Dialog } from "@/components/ui/dialog";
import { api, ApiError, type ArchivedDetail, type RestoreResult } from "@/lib/api";
import { GMAIL_ACTION_LABEL } from "@/lib/archive";
import { cn, formatBytes, formatDateTime } from "@/lib/utils";

function RestoreDialog({
  email,
  open,
  onClose,
}: {
  email: ArchivedDetail;
  open: boolean;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const restore = useMutation({
    mutationFn: () => api.post<RestoreResult>(`/archive/messages/${email.id}/restore`),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["archive"] }),
  });
  const close = () => {
    restore.reset();
    onClose();
  };
  return (
    <Dialog open={open} onClose={close} title="Put back into Gmail?">
      {restore.data ? (
        <>
          <p className="text-sm">
            {restore.data.how === "untrash"
              ? "It was still in Gmail's Bin, so it has been taken out, back where it was."
              : "It's back in Gmail, uploaded from the archive with the labels it had."}
          </p>
          <div className="flex justify-end">
            <Button onClick={close}>Done</Button>
          </div>
        </>
      ) : (
        <>
          <p className="text-sm text-muted-foreground">
            If it is in Gmail&apos;s Bin it is taken out; if Gmail has deleted it, the saved copy is
            uploaded again. If it is still in Gmail, nothing happens, so there is never a second
            copy. The archived copy stays.
          </p>
          {restore.isError && (
            <p role="alert" className="text-sm text-danger">
              {restore.error instanceof ApiError ? restore.error.message : "It didn't work."}
            </p>
          )}
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={close}>
              Cancel
            </Button>
            <Button onClick={() => restore.mutate()} disabled={restore.isPending}>
              {restore.isPending ? <LoaderCircle className="animate-spin" /> : <ArchiveRestore />}
              Put back
            </Button>
          </div>
        </>
      )}
    </Dialog>
  );
}

export function ArchiveMessagePage() {
  const { id } = useParams();
  const [view, setView] = useState<"html" | "text">("html");
  const [restoring, setRestoring] = useState(false);
  const email = useQuery({
    queryKey: ["archive", "message", id],
    queryFn: () => api.get<ArchivedDetail>(`/archive/messages/${id}`),
  });
  const e = email.data;

  if (email.isError) return <p className="text-sm text-danger">{(email.error as Error).message}</p>;
  if (!e) return <LoaderCircle className="size-6 animate-spin text-muted-foreground" />;

  const shown = e.has_html && (view === "html" || e.text === null) ? "html" : "text";
  const files = e.attachments.filter((a) => !a.inline);
  const headers: [string, string][] = [
    ["From", e.from_name ? `${e.from_name} <${e.from_email}>` : e.from_email],
    ["To", e.to_addrs],
    ["Cc", e.cc_addrs],
    ["Date", formatDateTime(e.received_at)],
  ];

  return (
    <div className="flex flex-col gap-6">
      <div>
        <Link
          to="/archive"
          className="mb-2 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"
        >
          <ArrowLeft className="size-4" /> Archive
        </Link>
        <h2 className="text-2xl font-semibold tracking-tight break-words">
          {e.subject || "(no subject)"}
        </h2>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <Badge tone="success">
            <ShieldCheck className="size-3" /> Archived {formatDateTime(e.archived_at)}
          </Badge>
          <Badge>
            {e.restored_at ? "Put back into Gmail" : GMAIL_ACTION_LABEL[e.gmail_action]}
          </Badge>
          {e.label_names.map((l) => (
            <Badge key={l} tone="accent">
              {l}
            </Badge>
          ))}
        </div>
      </div>

      <Card>
        <CardContent className="flex flex-col gap-4 pt-5">
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
            {headers
              .filter(([, v]) => v)
              .map(([k, v]) => (
                <div key={k} className="contents">
                  <dt className="text-muted-foreground">{k}</dt>
                  <dd className="break-words">{v}</dd>
                </div>
              ))}
          </dl>
          <div className="flex flex-wrap gap-2">
            <a
              href={`/api/archive/messages/${e.id}/eml`}
              download
              className="inline-flex h-8 items-center gap-2 rounded-lg border bg-card px-3 text-sm hover:bg-muted"
            >
              <Download className="size-4" /> Download .eml ({formatBytes(e.size_bytes)})
            </a>
            <Button variant="secondary" size="sm" onClick={() => setRestoring(true)}>
              <ArchiveRestore /> Put back into Gmail
            </Button>
          </div>
          {files.length > 0 && (
            <ul className="flex flex-wrap gap-2" aria-label="Attachments">
              {files.map((a) => (
                <li key={a.id}>
                  <a
                    href={`/api/archive/messages/${e.id}/attachments/${a.id}`}
                    download
                    className="inline-flex items-center gap-2 rounded-lg border px-3 py-1.5 text-sm hover:bg-muted"
                  >
                    <Paperclip className="size-4 text-muted-foreground" />
                    <span className="max-w-64 truncate">{a.filename || a.content_type}</span>
                    <span className="text-xs text-muted-foreground">
                      {formatBytes(a.size_bytes)}
                    </span>
                  </a>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>

      <Card className="overflow-hidden">
        {e.has_html && e.text !== null && (
          <div className="flex gap-1 border-b px-3" role="tablist" aria-label="Show as">
            {(["html", "text"] as const).map((v) => (
              <button
                key={v}
                type="button"
                role="tab"
                aria-selected={shown === v}
                onClick={() => setView(v)}
                className={cn(
                  "-mb-px border-b-2 px-3 py-2 text-sm font-medium transition",
                  shown === v
                    ? "border-primary text-foreground"
                    : "border-transparent text-muted-foreground hover:text-foreground",
                )}
              >
                {v === "html" ? "As sent" : "Plain text"}
              </button>
            ))}
          </div>
        )}
        {shown === "html" ? (
          <>
            <p className="border-b bg-muted/40 px-4 py-2 text-xs text-muted-foreground">
              Remote images and scripts are blocked, so the sender can&apos;t tell you opened it.
            </p>
            {/* Sandboxed: no scripts, no same-origin access; links open in a new tab (D-018). */}
            <iframe
              title="Email content"
              src={`/api/archive/messages/${e.id}/html`}
              sandbox="allow-popups allow-popups-to-escape-sandbox"
              referrerPolicy="no-referrer"
              className="h-[70vh] w-full"
            />
          </>
        ) : (
          <pre className="max-h-[70vh] overflow-auto p-5 font-sans text-sm whitespace-pre-wrap break-words">
            {e.text ?? "(This email has no text.)"}
            {e.text_cut && "\n\n(Cut short here: download the .eml to see all of it.)"}
          </pre>
        )}
      </Card>
      <RestoreDialog email={e} open={restoring} onClose={() => setRestoring(false)} />
    </div>
  );
}
