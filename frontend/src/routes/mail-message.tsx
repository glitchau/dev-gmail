import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Archive,
  ArrowLeft,
  ImageOff,
  Image as ImageIcon,
  LoaderCircle,
  Mail,
  Paperclip,
  Sparkles,
  Tag,
  Trash2,
  Workflow,
} from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { ActionDialog, type Kind } from "@/components/action-dialog";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui";
import { api } from "@/lib/api";
import { useCategories } from "@/lib/categories";
import { draftFrom, mailLink, type Idea, type MailRead } from "@/lib/mail";
import { cn, formatBytes, formatDateTime, formatNumber } from "@/lib/utils";

function Ideas({ gmailId }: { gmailId: string }) {
  const navigate = useNavigate();
  const ideas = useQuery({
    queryKey: ["mail-similar", gmailId],
    queryFn: () => api.get<Idea[]>(`/mail/${gmailId}/similar`),
  });
  return (
    <Card>
      <CardHeader>
        <CardTitle>More like this</CardTitle>
        <CardDescription>Emails like this one, each a rule in one click.</CardDescription>
      </CardHeader>
      <CardContent>
        {!ideas.data ? (
          <LoaderCircle className="size-5 animate-spin text-muted-foreground" />
        ) : ideas.data.length === 0 ? (
          <p className="text-sm text-muted-foreground">Nothing much like it.</p>
        ) : (
          <ul className="flex flex-col divide-y text-sm">
            {ideas.data.map((idea) => (
              <li key={idea.title} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2">
                <span className="min-w-48 flex-1">
                  {idea.title}
                  <span className="block text-xs text-muted-foreground">
                    {formatNumber(idea.count)} emails, {formatBytes(idea.bytes)}
                  </span>
                </span>
                <Link
                  to={mailLink(idea.mail_filter)}
                  className="text-xs text-primary underline-offset-4 hover:underline"
                >
                  See them
                </Link>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => navigate("/rules/new", { state: { draft: draftFrom(idea) } })}
                >
                  <Workflow /> Make a rule
                </Button>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

export function MailMessagePage() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [images, setImages] = useState(false);
  const [view, setView] = useState<"html" | "text">("html");
  const [acting, setActing] = useState<Kind | null>(null);
  const categories = useCategories();
  const email = useQuery({
    queryKey: ["mail-read", id],
    queryFn: () => api.get<MailRead>(`/mail/${id}`),
    staleTime: 5 * 60 * 1000,
  });
  const unread = useMutation({
    mutationFn: () => api.post<void>(`/mail/${id}/unread`),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["mail"] });
      navigate(-1);
    },
  });
  const e = email.data;

  if (email.isError) return <p className="text-sm text-danger">{(email.error as Error).message}</p>;
  if (!e) return <LoaderCircle className="size-6 animate-spin text-muted-foreground" />;

  const aiName = e.ai_category
    ? (categories.data?.categories.find((c) => c.key === e.ai_category)?.name ?? "Other")
    : null;
  const shown = e.has_html && (view === "html" || e.text === null) ? "html" : "text";
  const files = e.attachments.filter((a) => !a.inline);
  const at = e.thread.indexOf(e.gmail_id);

  return (
    <div className="flex flex-col gap-6">
      <div>
        <button
          type="button"
          onClick={() => navigate(-1)}
          className="mb-2 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"
        >
          <ArrowLeft className="size-4" /> Back
        </button>
        <h2 className="text-2xl font-semibold tracking-tight break-words">
          {e.subject || "(no subject)"}
        </h2>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          {aiName && (
            <Badge tone="accent">
              <Sparkles className="size-3" /> {aiName}
              {e.ai_confidence !== null && ` · ${Math.round(e.ai_confidence * 100)}%`}
            </Badge>
          )}
          {e.label_names.map((l) => (
            <Badge key={l}>{l}</Badge>
          ))}
          {e.archived_id && (
            <Link to={`/archive/${e.archived_id}`}>
              <Badge tone="success">In the archive</Badge>
            </Link>
          )}
        </div>
      </div>

      <Card>
        <CardContent className="flex flex-col gap-4 pt-5">
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
            {(
              [
                ["From", e.from_name ? `${e.from_name} <${e.from_email}>` : e.from_email],
                ["To", e.to_addrs],
                ["Cc", e.cc_addrs],
                ["Date", formatDateTime(e.received_at)],
                ["Size", formatBytes(e.size_bytes)],
              ] as [string, string][]
            )
              .filter(([, v]) => v)
              .map(([k, v]) => (
                <div key={k} className="contents">
                  <dt className="text-muted-foreground">{k}</dt>
                  <dd className="break-words">{v}</dd>
                </div>
              ))}
          </dl>
          <div className="flex flex-wrap gap-2" role="toolbar" aria-label="This email">
            <Button variant="danger" size="sm" onClick={() => setActing("trash")}>
              <Trash2 /> Bin
            </Button>
            <Button variant="secondary" size="sm" onClick={() => setActing("archive")}>
              <Archive /> Archive
            </Button>
            <Button variant="secondary" size="sm" onClick={() => setActing("label")}>
              <Tag /> Label
            </Button>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => unread.mutate()}
              disabled={unread.isPending}
            >
              <Mail /> Mark unread
            </Button>
            {e.thread.length > 1 && (
              <span className="ml-auto flex items-center gap-1 text-sm text-muted-foreground">
                Conversation: {at + 1} of {e.thread.length}
                <Button
                  variant="ghost"
                  size="sm"
                  disabled={at <= 0}
                  onClick={() => navigate(`/mail/${e.thread[at - 1]}`, { replace: true })}
                >
                  Earlier
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  disabled={at < 0 || at >= e.thread.length - 1}
                  onClick={() => navigate(`/mail/${e.thread[at + 1]}`, { replace: true })}
                >
                  Later
                </Button>
              </span>
            )}
          </div>
          {files.length > 0 && (
            <ul className="flex flex-wrap gap-2" aria-label="Attachments">
              {files.map((a) => (
                <li key={a.id}>
                  <a
                    href={`/api/mail/${e.gmail_id}/attachments/${a.id}`}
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
        <div className="flex flex-wrap items-center gap-1 border-b px-3">
          {e.has_html && e.text !== null && (
            <div className="flex gap-1" role="tablist" aria-label="Show as">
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
          {shown === "html" && (
            <Button
              variant="ghost"
              size="sm"
              className="ml-auto my-1"
              onClick={() => setImages((i) => !i)}
            >
              {images ? <ImageOff /> : <ImageIcon />}
              {images ? "Block images again" : "Show images"}
            </Button>
          )}
        </div>
        {shown === "html" ? (
          <>
            {!images && (
              <p className="border-b bg-muted/40 px-4 py-2 text-xs text-muted-foreground">
                Remote images are blocked, so the sender can&apos;t tell you opened it. Show images
                loads them for this email (the sender&apos;s servers then see it).
              </p>
            )}
            {/* Sandboxed: no scripts, no same-origin access; links open in a new tab (D-018). */}
            <iframe
              key={String(images)}
              title="Email content"
              src={`/api/mail/${e.gmail_id}/html${images ? "?images=true" : ""}`}
              sandbox="allow-popups allow-popups-to-escape-sandbox"
              referrerPolicy="no-referrer"
              className="h-[70vh] w-full"
            />
          </>
        ) : (
          <pre className="max-h-[70vh] overflow-auto p-5 font-sans text-sm whitespace-pre-wrap break-words">
            {e.text ?? "(This email has no text.)"}
            {e.text_cut && "\n\n(Cut short here.)"}
          </pre>
        )}
      </Card>

      <Ideas gmailId={e.gmail_id} />
      <ActionDialog
        key={acting ?? "closed"}
        selection={acting ? { ids: [e.gmail_id] } : null}
        initial={acting ?? "trash"}
        title="This email"
        onClose={() => setActing(null)}
        onDone={() => {
          if (acting === "trash" || acting === "archive") navigate("/mail");
        }}
      />
    </div>
  );
}
