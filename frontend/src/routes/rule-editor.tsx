import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  CircleAlert,
  Eye,
  LoaderCircle,
  Pause,
  Play,
  Save,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router";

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
import { ConditionFields, Field } from "@/components/condition-fields";
import { Dialog } from "@/components/ui/dialog";
import {
  api,
  ApiError,
  type ArchiveMode,
  type Rule,
  type RuleAction,
  type RuleDefinition,
  type RuleDetail,
  type RuleTemplate,
  type RunDetail,
  type RunStart,
} from "@/lib/api";
import type { RuleDraft } from "@/lib/mail";
import { queuedText } from "@/lib/jobs";
import {
  ACTION_LABEL,
  ARCHIVE_MODE_LABEL,
  emptyDefinition,
  isKeep,
  nextRunText,
  RUN_STATUS_LABEL,
} from "@/lib/rules";
import { cn, formatBytes, formatDate, formatDateTime, formatNumber } from "@/lib/utils";

const CHANGE_ACTIONS: RuleAction[] = ["label", "mark_read", "remove_inbox"];
type Kind = "trash" | "archive" | "tidy" | "keep";
const KINDS: { id: Kind; label: string; hint: string }[] = [
  {
    id: "keep",
    label: "Keep (do nothing)",
    hint: "Leave it as it is. No preview or approval needed.",
  },
  { id: "trash", label: "Move to Bin", hint: "Gmail keeps it 30 days, then deletes it." },
  { id: "archive", label: "Archive", hint: "Save it on your server, then bin, keep or label it." },
  { id: "tidy", label: "Keep, but tidy", hint: "Label, mark read, take out of the Inbox." },
];

function errorText(error: unknown): string {
  return error instanceof ApiError ? error.message : "Something went wrong. Try again.";
}

/** The Gmail search the form builds, from the server (the one place it is built). */
function useBuiltQuery(definition: RuleDefinition) {
  const [debounced, setDebounced] = useState(definition);
  useEffect(() => {
    const t = setTimeout(() => setDebounced(definition), 300);
    return () => clearTimeout(t);
  }, [definition]);
  return useQuery({
    queryKey: ["rule-query", debounced],
    queryFn: () =>
      api.post<{ query: string | null; error: string | null }>("/rules/query", {
        definition: debounced,
      }),
    placeholderData: (previous) => previous,
  });
}

function RuleForm({
  initial,
  initialName,
  rule,
}: {
  initial: RuleDefinition;
  initialName: string;
  rule?: Rule;
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [name, setName] = useState(initialName);
  const [def, setDef] = useState<RuleDefinition>(initial);
  const built = useBuiltQuery(def);
  const kind: Kind = def.actions.includes("keep")
    ? "keep"
    : def.actions.includes("trash")
      ? "trash"
      : def.actions.includes("archive")
        ? "archive"
        : "tidy";

  const setKind = (next: Kind) =>
    setDef((d) => ({
      ...d,
      actions:
        next === "keep"
          ? ["keep"]
          : next === "trash"
            ? ["trash"]
            : next === "archive"
              ? ["archive"]
              : kind === "tidy"
                ? d.actions
                : ["mark_read"],
    }));

  const toggleChange = (action: RuleAction) =>
    setDef((d) => {
      const current: RuleAction[] = d.actions.filter(
        (a) => a !== "trash" && a !== "archive" && a !== "keep",
      );
      const next = current.includes(action)
        ? current.filter((a) => a !== action)
        : [...current, action];
      return { ...d, actions: next };
    });

  const save = useMutation({
    mutationFn: () => {
      const body = { name, enabled: rule?.enabled ?? true, definition: def };
      return rule ? api.put<Rule>(`/rules/${rule.id}`, body) : api.post<Rule>("/rules", body);
    },
    onSuccess: (saved) => {
      void queryClient.invalidateQueries({ queryKey: ["rules"] });
      void queryClient.invalidateQueries({ queryKey: ["rule", saved.id] });
      if (!rule) navigate(`/rules/${saved.id}`, { replace: true });
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    save.mutate();
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-6">
      <Card>
        <CardHeader>
          <CardTitle>Which emails</CardTitle>
          <CardDescription>
            Every condition you fill in must match. Spam and Bin are never included.
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-4 md:grid-cols-2">
          <div className="md:col-span-2">
            <Field id="name" label="Rule name">
              <Input
                id="name"
                required
                maxLength={120}
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </Field>
          </div>
          <ConditionFields ai value={def} onChange={(next) => setDef((d) => ({ ...d, ...next }))} />
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>What to do</CardTitle>
          <CardDescription>Starred emails are always left alone.</CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          <div
            className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4"
            role="radiogroup"
            aria-label="Kind of action"
          >
            {KINDS.map((k) => (
              <button
                key={k.id}
                type="button"
                role="radio"
                aria-checked={kind === k.id}
                onClick={() => setKind(k.id)}
                className={cn(
                  "rounded-lg border p-3 text-left text-sm transition",
                  kind === k.id
                    ? "border-primary bg-accent text-accent-foreground"
                    : "hover:bg-muted",
                )}
              >
                <span className="font-medium">{k.label}</span>
                <span className="block text-xs text-muted-foreground">{k.hint}</span>
              </button>
            ))}
          </div>
          {kind === "archive" && (
            <div className="flex flex-col gap-3 rounded-lg border p-4">
              <p className="text-sm text-muted-foreground">
                Each email is saved on the server as its original .eml and checked. Then its Gmail
                copy:
              </p>
              <div className="flex flex-wrap gap-4" role="radiogroup" aria-label="After archiving">
                {(Object.keys(ARCHIVE_MODE_LABEL) as ArchiveMode[]).map((mode) => (
                  <label key={mode} className="flex items-center gap-2 text-sm">
                    <input
                      type="radio"
                      name="archive-mode"
                      className="size-4 accent-[var(--primary)]"
                      checked={def.archive_mode === mode}
                      onChange={() => setDef((d) => ({ ...d, archive_mode: mode }))}
                    />
                    {ARCHIVE_MODE_LABEL[mode]}
                  </label>
                ))}
              </div>
              {def.archive_mode === "label" && (
                <Field
                  id="archive-label"
                  label="Label to add"
                  hint="Created in Gmail if it doesn't exist."
                >
                  <Input
                    id="archive-label"
                    required
                    value={def.label_name}
                    onChange={(e) => setDef((d) => ({ ...d, label_name: e.target.value }))}
                  />
                </Field>
              )}
            </div>
          )}
          {kind === "tidy" && (
            <div className="flex flex-col gap-3 rounded-lg border p-4">
              {CHANGE_ACTIONS.map((action) => (
                <label key={action} className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    className="size-4 accent-[var(--primary)]"
                    checked={def.actions.includes(action)}
                    onChange={() => toggleChange(action)}
                  />
                  {ACTION_LABEL[action]}
                </label>
              ))}
              {def.actions.includes("label") && (
                <Field
                  id="label-name"
                  label="Label to add"
                  hint="Created in Gmail if it doesn't exist."
                >
                  <Input
                    id="label-name"
                    required
                    value={def.label_name}
                    onChange={(e) => setDef((d) => ({ ...d, label_name: e.target.value }))}
                  />
                </Field>
              )}
            </div>
          )}
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              className="size-4 accent-[var(--primary)]"
              checked={def.include_important}
              onChange={(e) => setDef((d) => ({ ...d, include_important: e.target.checked }))}
            />
            Include emails Gmail marked Important
          </label>
        </CardContent>
      </Card>

      <Card className="p-5">
        <p className="mb-2 text-xs font-medium text-muted-foreground">
          Gmail search this rule uses
        </p>
        {built.data?.query ? (
          <code className="block rounded-md bg-muted px-3 py-2 text-sm break-words">
            {built.data.query}
          </code>
        ) : (
          <p className="text-sm text-warning">{built.data?.error ?? "…"}</p>
        )}
        {rule?.approved && (
          <p className="mt-3 text-xs text-muted-foreground">
            Saving changes to what the rule matches or does needs a new preview and approval.
          </p>
        )}
        <div className="mt-4 flex flex-wrap items-center gap-2">
          <Button type="submit" disabled={save.isPending || !built.data?.query}>
            {save.isPending ? <LoaderCircle className="animate-spin" /> : <Save />}
            {rule ? "Save changes" : "Save rule"}
          </Button>
          {save.isError && (
            <p role="alert" className="text-sm text-danger">
              {errorText(save.error)}
            </p>
          )}
          {save.isSuccess && rule && <p className="text-sm text-success">Saved.</p>}
        </div>
      </Card>
    </form>
  );
}

function SampleTable({ run }: { run: RunDetail }) {
  if (run.items.length === 0)
    return <p className="text-sm text-muted-foreground">Nothing matches right now.</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[36rem] text-sm">
        <thead className="text-left text-xs text-muted-foreground">
          <tr className="border-b">
            <th className="py-2 pr-3 font-medium">From</th>
            <th className="py-2 pr-3 font-medium">Subject</th>
            <th className="py-2 pr-3 font-medium">Date</th>
            <th className="py-2 text-right font-medium">Size</th>
          </tr>
        </thead>
        <tbody>
          {run.items.map((item) => (
            <tr key={item.gmail_id} className="border-b last:border-0">
              <td className="max-w-48 truncate py-2 pr-3 text-muted-foreground">
                {item.from_email}
              </td>
              <td className="max-w-80 truncate py-2 pr-3">{item.subject || "(no subject)"}</td>
              <td className="py-2 pr-3 tabular-nums">{formatDate(item.received_at)}</td>
              <td className="py-2 text-right tabular-nums">{formatBytes(item.size_bytes)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ApprovalPanel({ rule }: { rule: RuleDetail }) {
  const queryClient = useQueryClient();
  // A preview searches Gmail in the background (D-039): follow it until it is done.
  const [previewId, setPreviewId] = useState<number | null>(null);
  const previewRun = useQuery({
    queryKey: ["rule-run", previewId],
    queryFn: () => api.get<RunDetail>(`/rules/runs/${previewId}`),
    enabled: previewId !== null,
    staleTime: Infinity, // a finished preview never changes; one still searching is polled
    refetchInterval: (query) => (query.state.data?.status === "previewing" ? 1500 : false),
  });
  const preview = previewId !== null ? (previewRun.data ?? null) : null;
  const searching = preview?.status === "previewing";
  const [confirmLarge, setConfirmLarge] = useState<number | null>(null);
  const [queued, setQueued] = useState<string | null>(null);
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ["rule", rule.id] });
    void queryClient.invalidateQueries({ queryKey: ["rules"] });
  };

  const runPreview = useMutation({
    mutationFn: () => api.post<RunDetail>(`/rules/${rule.id}/preview`),
    onSuccess: (run) => {
      queryClient.setQueryData(["rule-run", run.id], run);
      setPreviewId(run.id);
      refresh();
    },
  });
  const approve = useMutation({
    mutationFn: (runId: number) =>
      api.post<Rule>(`/rules/${rule.id}/approve`, { preview_run_id: runId }),
    onSuccess: () => {
      setPreviewId(null);
      refresh();
    },
  });
  const runNow = useMutation({
    mutationFn: (allowUpTo: number | null) =>
      api.post<RunStart>(`/rules/${rule.id}/run`, allowUpTo ? { allow_up_to: allowUpTo } : {}),
    onSuccess: (answer) => {
      if (answer.over_cap && answer.matched) setConfirmLarge(answer.matched);
      else setConfirmLarge(null);
      setQueued(answer.queued ? queuedText(answer.ahead) : null);
      refresh();
    },
  });
  const toggle = useMutation({
    mutationFn: () => api.post<Rule>(`/rules/${rule.id}/enabled`, { enabled: !rule.enabled }),
    onSuccess: refresh,
  });

  const showPreview = preview && preview.current !== false;
  const busy = rule.runs[0]?.status === "running";
  const error = runPreview.error ?? approve.error ?? runNow.error ?? toggle.error;

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center gap-2">
          <CardTitle>Preview and approval</CardTitle>
          {rule.approved ? (
            <Badge tone="success">
              <ShieldCheck className="size-3" /> Approved {formatDate(rule.approved_at)}
            </Badge>
          ) : (
            <Badge tone="warning">Not approved</Badge>
          )}
          {rule.approved && !rule.enabled && <Badge>Paused</Badge>}
        </div>
        <CardDescription>
          {rule.approved
            ? `${nextRunText(rule)} Run now to do it as soon as the queue allows.`
            : "Preview what the rule matches in Gmail right now, then approve it. Nothing changes until then."}
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {rule.pending_count !== null && (
          <p
            className="flex items-start gap-2 rounded-lg border border-warning/40 bg-warning/10 p-3 text-sm"
            role="alert"
          >
            <CircleAlert className="mt-0.5 size-4 shrink-0 text-warning" />
            The last run found {formatNumber(rule.pending_count)} emails, more than the{" "}
            {formatNumber(500)} a run takes on its own. Preview to check them, then Run now to
            approve that larger run.
          </p>
        )}
        <div className="flex flex-wrap gap-2">
          <Button
            variant={rule.approved ? "secondary" : "primary"}
            onClick={() => runPreview.mutate()}
            disabled={runPreview.isPending || searching}
          >
            {runPreview.isPending || searching ? (
              <LoaderCircle className="animate-spin" />
            ) : (
              <Eye />
            )}
            Preview
          </Button>
          {rule.approved && (
            <>
              <Button onClick={() => runNow.mutate(null)} disabled={runNow.isPending || busy}>
                {runNow.isPending || busy ? <LoaderCircle className="animate-spin" /> : <Play />}
                {busy ? "Running…" : "Run now"}
              </Button>
              <Button variant="ghost" onClick={() => toggle.mutate()} disabled={toggle.isPending}>
                {rule.enabled ? <Pause /> : <Play />}
                {rule.enabled ? "Pause automatic runs" : "Resume automatic runs"}
              </Button>
            </>
          )}
        </div>
        {error && (
          <p role="alert" className="text-sm text-danger">
            {errorText(error)}
          </p>
        )}
        {queued && rule.run_queued && (
          <p role="status" className="text-sm text-muted-foreground">
            {queued} Follow it under{" "}
            <Link to="/activity#jobs" className="text-primary underline-offset-4 hover:underline">
              Activity
            </Link>
            .
          </p>
        )}
        {searching && (
          <p role="status" className="flex items-center gap-2 text-sm text-muted-foreground">
            <LoaderCircle className="size-4 animate-spin" />
            Searching Gmail… {formatNumber(preview.matched)} emails so far. A broad rule can take a
            few minutes.
          </p>
        )}
        {preview?.status === "error" && (
          <p role="alert" className="text-sm text-danger">
            The preview failed: {preview.error}
          </p>
        )}
        {showPreview && preview.status === "preview" && (
          <div className="flex flex-col gap-3 rounded-lg border p-4">
            <p className="text-sm">
              <span className="text-lg font-semibold tabular-nums">
                {formatNumber(preview.matched)}
              </span>{" "}
              emails match now
              {preview.matched > preview.items.length &&
                preview.items.length > 0 &&
                `; the newest ${preview.items.length}:`}
              {preview.matched > preview.cap && (
                <span className="block text-warning">
                  More than {formatNumber(preview.cap)}: each run will ask you before acting on this
                  many.
                </span>
              )}
            </p>
            <SampleTable run={preview} />
            {!rule.approved && (
              <div>
                <Button onClick={() => approve.mutate(preview.id)} disabled={approve.isPending}>
                  {approve.isPending ? <LoaderCircle className="animate-spin" /> : <ShieldCheck />}
                  Approve this rule
                </Button>
              </div>
            )}
          </div>
        )}
      </CardContent>

      <Dialog
        open={confirmLarge !== null}
        onClose={() => setConfirmLarge(null)}
        title="Run on all of them?"
      >
        <p className="text-sm text-muted-foreground">
          {formatNumber(confirmLarge ?? 0)} emails match, more than the {formatNumber(500)} a run
          takes on its own. The rule will act on up to {formatNumber(confirmLarge ?? 0)} of them
          now.
        </p>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setConfirmLarge(null)}>
            Cancel
          </Button>
          <Button onClick={() => runNow.mutate(confirmLarge)} disabled={runNow.isPending}>
            {runNow.isPending && <LoaderCircle className="animate-spin" />}
            Run on {formatNumber(confirmLarge ?? 0)}
          </Button>
        </div>
      </Dialog>
    </Card>
  );
}

function History({ rule }: { rule: RuleDetail }) {
  const runs = rule.runs.filter((r) => r.trigger !== "preview");
  const max = Math.max(0, ...runs.map((r) => r.bytes));
  return (
    <Card>
      <CardHeader>
        <CardTitle>Runs</CardTitle>
        <CardDescription>
          The last 30, newest first. Space is what the run freed or touched.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {runs.length === 0 ? (
          <p className="text-sm text-muted-foreground">No runs yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[38rem] text-sm">
              <thead className="text-left text-xs text-muted-foreground">
                <tr className="border-b">
                  <th className="py-2 pr-3 font-medium">When</th>
                  <th className="py-2 pr-3 font-medium">How</th>
                  <th className="py-2 pr-3 font-medium">Result</th>
                  <th className="py-2 pr-3 text-right font-medium">Matched</th>
                  <th className="py-2 pr-3 text-right font-medium">Done</th>
                  <th className="w-48 py-2 font-medium">Space</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((run) => (
                  <tr key={run.id} className="border-b last:border-0">
                    <td className="py-2 pr-3 tabular-nums">{formatDateTime(run.started_at)}</td>
                    <td className="py-2 pr-3 text-muted-foreground">
                      {run.trigger === "schedule" ? "Scheduled" : "Run now"}
                    </td>
                    <td
                      className={cn("py-2 pr-3", run.status === "error" && "text-danger")}
                      title={run.error ?? undefined}
                    >
                      {RUN_STATUS_LABEL[run.status]}
                      {run.failed > 0 && ` (${run.failed} failed)`}
                    </td>
                    <td className="py-2 pr-3 text-right tabular-nums">
                      {formatNumber(run.matched)}
                    </td>
                    <td className="py-2 pr-3 text-right tabular-nums">{formatNumber(run.acted)}</td>
                    <td className="py-2">
                      <div className="flex items-center gap-2">
                        <Bar
                          value={run.bytes}
                          max={max}
                          label={`${formatBytes(run.bytes)} on ${formatDateTime(run.started_at)}`}
                        />
                        <span className="w-16 text-right text-xs tabular-nums">
                          {formatBytes(run.bytes)}
                        </span>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function DeleteRule({ rule }: { rule: Rule }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const remove = useMutation({
    mutationFn: () => api.delete(`/rules/${rule.id}`),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["rules"] });
      navigate("/rules");
    },
  });
  return (
    <>
      <Button variant="ghost" onClick={() => setOpen(true)}>
        <Trash2 />
        Delete rule
      </Button>
      <Dialog open={open} onClose={() => setOpen(false)} title="Delete this rule?">
        <p className="text-sm text-muted-foreground">
          The rule and its run history are deleted. Mail it already moved stays where it is.
        </p>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setOpen(false)}>
            Cancel
          </Button>
          <Button variant="danger" onClick={() => remove.mutate()} disabled={remove.isPending}>
            Delete
          </Button>
        </div>
      </Dialog>
    </>
  );
}

export function RuleEditorPage() {
  const { id } = useParams();
  const [params] = useSearchParams();
  const isNew = id === undefined;
  // From an idea (More like this, a category, Suggestions): conditions and actions to start with.
  const draft = (useLocation().state as { draft?: RuleDraft } | null)?.draft;

  const rule = useQuery({
    queryKey: ["rule", Number(id)],
    queryFn: () => api.get<RuleDetail>(`/rules/${id}`),
    enabled: !isNew,
    refetchInterval: (query) => (query.state.data?.runs[0]?.status === "running" ? 2000 : false),
  });
  const templates = useQuery({
    queryKey: ["rule-templates"],
    queryFn: () => api.get<RuleTemplate[]>("/rules/templates"),
    enabled: isNew && params.has("template"),
    staleTime: Infinity,
  });

  let body: ReactNode = <LoaderCircle className="size-6 animate-spin text-muted-foreground" />;
  if (isNew && (!params.has("template") || templates.data)) {
    const template = templates.data?.find((t) => t.id === params.get("template"));
    const senders = params.getAll("sender");
    const sender = senders.length === 1 ? senders[0] : null;
    const ai = params.get("ai");
    const initial = structuredClone(template?.definition ?? emptyDefinition());
    if (senders.length) initial.conditions.senders = senders;
    if (params.get("action") === "keep") initial.actions = ["keep"];
    if (ai) initial.conditions.ai_category = ai;
    if (draft) {
      initial.conditions = { ...initial.conditions, ...draft.conditions };
      initial.actions = draft.actions as RuleDefinition["actions"];
    }
    body = (
      <RuleForm
        key={params.toString() + (draft?.name ?? "")}
        initial={initial}
        initialName={
          draft?.name ??
          template?.name ??
          (sender
            ? `Mail from ${sender}`
            : senders.length
              ? `Mail from ${senders.length} senders`
              : ai
                ? `AI category: ${params.get("ai_name") ?? ai}`
                : "")
        }
      />
    );
  } else if (rule.data) {
    body = (
      <div className="flex flex-col gap-6">
        {isKeep(rule.data) ? (
          <Card>
            <CardHeader>
              <CardTitle>Keeps mail</CardTitle>
              <CardDescription>
                These senders&apos; mail is left as it is, on purpose. The rule never runs, so it
                needs no preview or approval; it means they count as having a rule.
              </CardDescription>
            </CardHeader>
          </Card>
        ) : (
          <ApprovalPanel rule={rule.data} />
        )}
        <RuleForm
          key={rule.data.updated_at}
          initial={rule.data.definition}
          initialName={rule.data.name}
          rule={rule.data}
        />
        <History rule={rule.data} />
        <div>
          <DeleteRule rule={rule.data} />
        </div>
      </div>
    );
  } else if (rule.isError) {
    body = <p className="text-sm text-danger">{errorText(rule.error)}</p>;
  }

  return (
    <div className="flex flex-col gap-6">
      <div>
        <Link
          to="/rules"
          className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"
        >
          <ArrowLeft className="size-4" />
          Rules
        </Link>
        <h2 className="mt-2 text-2xl font-semibold tracking-tight">
          {isNew ? "New rule" : (rule.data?.name ?? "Rule")}
        </h2>
        {isNew && (
          <p className="text-sm text-muted-foreground">
            Save it, then preview what it matches and approve it. Nothing happens to your mail
            before that.
          </p>
        )}
      </div>
      {body}
    </div>
  );
}
