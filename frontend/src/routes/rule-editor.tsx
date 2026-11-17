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
import { Link, useNavigate, useParams, useSearchParams } from "react-router";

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
  Label,
} from "@/components/ui";
import { Dialog } from "@/components/ui/dialog";
import {
  api,
  ApiError,
  type Category,
  type Rule,
  type RuleAction,
  type RuleDefinition,
  type RuleDetail,
  type RuleTemplate,
  type RunDetail,
  type RunStart,
} from "@/lib/api";
import { ACTION_LABEL, emptyDefinition, parseSenders, RUN_STATUS_LABEL } from "@/lib/rules";
import { cn, formatBytes, formatDate, formatDateTime, formatNumber } from "@/lib/utils";

const CATEGORIES: { value: Category; label: string }[] = [
  { value: "primary", label: "Primary" },
  { value: "social", label: "Social" },
  { value: "promotions", label: "Promotions" },
  { value: "updates", label: "Updates" },
  { value: "forums", label: "Forums" },
];
const CHANGE_ACTIONS: RuleAction[] = ["label", "mark_read", "remove_inbox"];
const select =
  "h-10 w-full rounded-lg border border-input bg-background px-3 text-sm focus-visible:border-ring focus-visible:outline-none";

function errorText(error: unknown): string {
  return error instanceof ApiError ? error.message : "Something went wrong. Try again.";
}

function Field({
  id,
  label,
  hint,
  children,
}: {
  id: string;
  label: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      {children}
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}

function numberOrNull(value: string): number | null {
  const n = Number(value);
  return value.trim() === "" || !Number.isFinite(n) || n <= 0 ? null : n;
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
  const [sendersText, setSendersText] = useState(initial.conditions.senders.join(", "));
  const built = useBuiltQuery(def);
  const c = def.conditions;
  const binning = def.actions.includes("trash");

  const setCond = <K extends keyof RuleDefinition["conditions"]>(
    key: K,
    value: RuleDefinition["conditions"][K],
  ) => setDef((d) => ({ ...d, conditions: { ...d.conditions, [key]: value } }));

  const toggleChange = (action: RuleAction) =>
    setDef((d) => {
      const current: RuleAction[] = d.actions.filter((a) => a !== "trash");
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
          <div className="md:col-span-2">
            <Field
              id="senders"
              label="From"
              hint="Addresses or domains, separated by commas: jobs@seek.com.au, linkedin.com"
            >
              <Input
                id="senders"
                value={sendersText}
                onChange={(e) => {
                  setSendersText(e.target.value);
                  setCond("senders", parseSenders(e.target.value));
                }}
              />
            </Field>
          </div>
          <Field id="subject" label="Subject contains">
            <Input
              id="subject"
              value={c.subject}
              onChange={(e) => setCond("subject", e.target.value)}
            />
          </Field>
          <Field
            id="words"
            label="Words anywhere"
            hint='Searched by Gmail, bodies included. "Quotes" for a phrase.'
          >
            <Input id="words" value={c.words} onChange={(e) => setCond("words", e.target.value)} />
          </Field>
          <Field id="category" label="Gmail category">
            <select
              id="category"
              className={select}
              value={c.category ?? ""}
              onChange={(e) => setCond("category", (e.target.value || null) as Category | null)}
            >
              <option value="">Any</option>
              {CATEGORIES.map((cat) => (
                <option key={cat.value} value={cat.value}>
                  {cat.label}
                </option>
              ))}
            </select>
          </Field>
          <Field id="label" label="Has the Gmail label">
            <Input id="label" value={c.label} onChange={(e) => setCond("label", e.target.value)} />
          </Field>
          <Field id="older" label="Older than (days)">
            <Input
              id="older"
              type="number"
              min={1}
              max={3650}
              inputMode="numeric"
              value={c.older_than_days ?? ""}
              onChange={(e) => setCond("older_than_days", numberOrNull(e.target.value))}
            />
          </Field>
          <Field id="larger" label="Larger than (MB)">
            <Input
              id="larger"
              type="number"
              min={0.1}
              max={50}
              step={0.1}
              value={c.larger_than_mb ?? ""}
              onChange={(e) => setCond("larger_than_mb", numberOrNull(e.target.value))}
            />
          </Field>
          <Field id="unread" label="Read or unread">
            <select
              id="unread"
              className={select}
              value={c.unread === null ? "" : c.unread ? "unread" : "read"}
              onChange={(e) =>
                setCond("unread", e.target.value === "" ? null : e.target.value === "unread")
              }
            >
              <option value="">Either</option>
              <option value="unread">Unread only</option>
              <option value="read">Read only</option>
            </select>
          </Field>
          <label className="flex items-center gap-2 self-end pb-2 text-sm">
            <input
              type="checkbox"
              className="size-4 accent-[var(--primary)]"
              checked={c.has_attachment}
              onChange={(e) => setCond("has_attachment", e.target.checked)}
            />
            Has an attachment
          </label>
          <details className="md:col-span-2">
            <summary className="cursor-pointer text-sm font-medium text-muted-foreground hover:text-foreground">
              Advanced: extra Gmail search terms
            </summary>
            <div className="mt-3">
              <Field
                id="extra"
                label="Gmail search"
                hint="Added to the conditions, e.g. -from:boss@work.com or list:news.example.com"
              >
                <Input
                  id="extra"
                  className="font-mono"
                  value={def.extra_query}
                  onChange={(e) => setDef((d) => ({ ...d, extra_query: e.target.value }))}
                />
              </Field>
            </div>
          </details>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>What to do</CardTitle>
          <CardDescription>Starred emails are always left alone.</CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          <div className="grid gap-2 sm:grid-cols-2" role="radiogroup" aria-label="Kind of action">
            <button
              type="button"
              role="radio"
              aria-checked={binning}
              onClick={() => setDef((d) => ({ ...d, actions: ["trash"] }))}
              className={cn(
                "rounded-lg border p-3 text-left text-sm transition",
                binning ? "border-primary bg-accent text-accent-foreground" : "hover:bg-muted",
              )}
            >
              <span className="font-medium">Move to Bin</span>
              <span className="block text-xs text-muted-foreground">
                Gmail keeps it 30 days, then deletes it.
              </span>
            </button>
            <button
              type="button"
              role="radio"
              aria-checked={!binning}
              onClick={() =>
                setDef((d) => ({
                  ...d,
                  actions: d.actions.includes("trash") ? ["mark_read"] : d.actions,
                }))
              }
              className={cn(
                "rounded-lg border p-3 text-left text-sm transition",
                !binning ? "border-primary bg-accent text-accent-foreground" : "hover:bg-muted",
              )}
            >
              <span className="font-medium">Keep, but tidy</span>
              <span className="block text-xs text-muted-foreground">
                Label, mark read, take out of the Inbox.
              </span>
            </button>
          </div>
          {!binning && (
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
  const [preview, setPreview] = useState<RunDetail | null>(null);
  const [confirmLarge, setConfirmLarge] = useState<number | null>(null);
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ["rule", rule.id] });
    void queryClient.invalidateQueries({ queryKey: ["rules"] });
  };

  const runPreview = useMutation({
    mutationFn: () => api.post<RunDetail>(`/rules/${rule.id}/preview`),
    onSuccess: (run) => {
      setPreview(run);
      refresh();
    },
  });
  const approve = useMutation({
    mutationFn: (runId: number) =>
      api.post<Rule>(`/rules/${rule.id}/approve`, { preview_run_id: runId }),
    onSuccess: () => {
      setPreview(null);
      refresh();
    },
  });
  const runNow = useMutation({
    mutationFn: (allowUpTo: number | null) =>
      api.post<RunStart>(`/rules/${rule.id}/run`, allowUpTo ? { allow_up_to: allowUpTo } : {}),
    onSuccess: (answer) => {
      if (answer.over_cap && answer.matched) setConfirmLarge(answer.matched);
      else setConfirmLarge(null);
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
            ? "Runs every day after the sync. Run now to do it straight away."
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
            disabled={runPreview.isPending}
          >
            {runPreview.isPending ? <LoaderCircle className="animate-spin" /> : <Eye />}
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
                {rule.enabled ? "Pause daily run" : "Resume daily run"}
              </Button>
            </>
          )}
        </div>
        {error && (
          <p role="alert" className="text-sm text-danger">
            {errorText(error)}
          </p>
        )}
        {showPreview && (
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
                      {run.trigger === "schedule" ? "Daily" : "Run now"}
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
    const sender = params.get("sender");
    const initial = structuredClone(template?.definition ?? emptyDefinition());
    if (sender) initial.conditions.senders = [sender];
    body = (
      <RuleForm
        key={params.toString()}
        initial={initial}
        initialName={template?.name ?? (sender ? `Mail from ${sender}` : "")}
      />
    );
  } else if (rule.data) {
    body = (
      <div className="flex flex-col gap-6">
        <ApprovalPanel rule={rule.data} />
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
