import { useQuery } from "@tanstack/react-query";
import { Lightbulb, LoaderCircle, Plus, Search, Sparkles, Workflow } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";

import { Badge, Card, Input } from "@/components/ui";
import { api, type Rule, type RuleTemplate } from "@/lib/api";
import { draftFrom, mailLink, type Idea } from "@/lib/mail";
import {
  ACTION_LABEL,
  ARCHIVE_MODE_LABEL,
  RUN_STATUS_LABEL,
  nextRunText,
  ruleState,
  STATE_LABEL,
  type RuleState,
} from "@/lib/rules";
import { formatBytes, formatDateTime, formatInterval, formatNumber, formatWhen } from "@/lib/utils";
import { useGmailStatus } from "@/lib/gmail";

const STATE_TONE: Record<RuleState, "neutral" | "accent" | "success" | "warning"> = {
  draft: "neutral",
  active: "success",
  paused: "neutral",
  waiting: "warning",
  keep: "accent",
};

/** Rules that would help most (D-030), from what the mailbox shows. */
function Suggestions() {
  const navigate = useNavigate();
  const ideas = useQuery({
    queryKey: ["rule-suggestions"],
    queryFn: () => api.get<Idea[]>("/rules/suggestions"),
  });
  if (!ideas.data?.length) return null;
  return (
    <div className="flex flex-col gap-3">
      <h3 className="flex items-center gap-2 text-sm font-semibold">
        <Lightbulb className="size-4 text-primary" />
        Suggestions
      </h3>
      <div className="grid gap-3 md:grid-cols-2">
        {ideas.data.map((idea) => (
          <Card key={idea.title} className="flex flex-col gap-2 p-4">
            <p className="font-medium">{idea.title}</p>
            <p className="text-sm text-muted-foreground">
              {idea.reason ? `${idea.reason}. ` : ""}
              {formatNumber(idea.count)} emails, {formatBytes(idea.bytes)}.
            </p>
            <div className="flex items-center gap-3">
              <button
                type="button"
                className={`${linkButton} border bg-card hover:bg-muted`}
                onClick={() => navigate("/rules/new", { state: { draft: draftFrom(idea) } })}
              >
                <Workflow className="size-4" /> Make this rule
              </button>
              <Link
                to={mailLink(idea.mail_filter)}
                className="text-xs text-primary underline-offset-4 hover:underline"
              >
                See the emails
              </Link>
            </div>
          </Card>
        ))}
      </div>
    </div>
  );
}

const linkButton =
  "inline-flex h-10 items-center gap-2 rounded-lg px-4 text-sm font-medium transition [&_svg]:size-4";

function actionText(rule: Rule): string {
  return rule.definition.actions
    .map((a) =>
      a === "label"
        ? `Label "${rule.definition.label_name}"`
        : a === "archive"
          ? `Archive, ${ARCHIVE_MODE_LABEL[rule.definition.archive_mode].toLowerCase()}`
          : ACTION_LABEL[a],
    )
    .join(", ");
}

/** What the rule matches, in words: its senders first, then the rest of the search. */
function SendersCell({ rule }: { rule: Rule }) {
  const senders = rule.definition.conditions.senders;
  if (senders.length === 0)
    return (
      <code className="block max-w-48 truncate text-xs text-muted-foreground" title={rule.query}>
        {rule.query}
      </code>
    );
  return (
    <span className="block max-w-48 truncate" title={senders.join(", ")}>
      {senders.slice(0, 2).join(", ")}
      {senders.length > 2 && (
        <span className="text-muted-foreground"> +{formatNumber(senders.length - 2)}</span>
      )}
    </span>
  );
}

const STATE_FILTERS: { id: RuleState | "all"; label: string }[] = [
  { id: "all", label: "Any state" },
  { id: "active", label: STATE_LABEL.active },
  { id: "keep", label: STATE_LABEL.keep },
  { id: "draft", label: STATE_LABEL.draft },
  { id: "waiting", label: STATE_LABEL.waiting },
  { id: "paused", label: STATE_LABEL.paused },
];

/** Every rule in one table you can search (D-041): names, senders, the search, the action. */
function RulesTable({ rules }: { rules: Rule[] }) {
  const navigate = useNavigate();
  const [search, setSearch] = useState("");
  const [state, setState] = useState<RuleState | "all">("all");
  const needle = search.trim().toLowerCase();
  const shown = rules
    .filter((r) => state === "all" || ruleState(r) === state)
    .filter(
      (r) =>
        !needle ||
        [r.name, r.query, actionText(r), ...r.definition.conditions.senders].some((t) =>
          t.toLowerCase().includes(needle),
        ),
    )
    .sort((a, b) => a.name.localeCompare(b.name));
  return (
    <Card>
      <div className="flex flex-wrap items-center gap-3 p-4">
        <div className="relative w-full max-w-sm">
          <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            aria-label="Search rules"
            data-shortcut="search"
            placeholder="Search name, sender or action"
            className="pl-9"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <select
          aria-label="State"
          className="h-9 rounded-lg border bg-card px-2 text-sm"
          value={state}
          onChange={(e) => setState(e.target.value as RuleState | "all")}
        >
          {STATE_FILTERS.map((f) => (
            <option key={f.id} value={f.id}>
              {f.label}
            </option>
          ))}
        </select>
        <span className="text-sm text-muted-foreground">
          {shown.length === rules.length
            ? `${formatNumber(rules.length)} rules`
            : `${formatNumber(shown.length)} of ${formatNumber(rules.length)} rules`}
        </span>
      </div>
      {shown.length === 0 ? (
        <p className="border-t p-5 text-sm text-muted-foreground">No rule matches.</p>
      ) : (
        <div className="overflow-x-auto border-t">
          <table className="w-full min-w-[40rem] text-sm">
            <thead className="text-left text-xs text-muted-foreground">
              <tr className="border-b">
                <th className="px-5 py-2 font-medium">Rule</th>
                <th className="px-3 py-2 font-medium">Senders</th>
                <th className="px-3 py-2 font-medium">Does</th>
                <th className="px-3 py-2 font-medium">State</th>
                <th className="px-5 py-2 text-right font-medium">Done so far</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((rule) => {
                const st = ruleState(rule);
                return (
                  <tr
                    key={rule.id}
                    className="cursor-pointer border-b last:border-0 hover:bg-muted/40"
                    onClick={() => navigate(`/rules/${rule.id}`)}
                  >
                    <td className="max-w-64 px-5 py-2.5">
                      <Link
                        to={`/rules/${rule.id}`}
                        className="block truncate font-medium hover:underline"
                        onClick={(e) => e.stopPropagation()}
                      >
                        {rule.name}
                      </Link>
                      {rule.definition.conditions.ai_category && (
                        <span className="text-xs text-muted-foreground">
                          AI: {rule.definition.conditions.ai_category}
                        </span>
                      )}
                    </td>
                    <td className="px-3 py-2.5">
                      <SendersCell rule={rule} />
                    </td>
                    <td className="max-w-40 px-3 py-2.5">{actionText(rule)}</td>
                    <td className="px-3 py-2.5">
                      <Badge tone={STATE_TONE[st]} className="whitespace-nowrap">
                        {st === "waiting"
                          ? `${formatNumber(rule.pending_count ?? 0)} match: approve`
                          : STATE_LABEL[st]}
                      </Badge>
                      <span className="mt-1 block max-w-56 text-xs text-muted-foreground">
                        {nextRunText(rule) ?? "Preview and approve it first."}
                      </span>
                    </td>
                    <td className="px-5 py-2.5 text-right text-xs whitespace-nowrap tabular-nums">
                      {rule.stats.runs === 0 ? (
                        <span className="text-muted-foreground">Not run yet</span>
                      ) : (
                        <>
                          {formatNumber(rule.stats.acted)} emails
                          {rule.stats.bytes > 0 && `, ${formatBytes(rule.stats.bytes)}`}
                          <span className="block text-muted-foreground">
                            last {formatDateTime(rule.last_run_at)}
                            {rule.last_run_status &&
                              `: ${RUN_STATUS_LABEL[rule.last_run_status].toLowerCase()}`}
                          </span>
                        </>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

export function RulesPage() {
  const rules = useQuery({ queryKey: ["rules"], queryFn: () => api.get<Rule[]>("/rules") });
  const gmail = useGmailStatus();
  const templates = useQuery({
    queryKey: ["rule-templates"],
    queryFn: () => api.get<RuleTemplate[]>("/rules/templates"),
    staleTime: Infinity,
  });

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-2xl font-semibold tracking-tight">Rules</h2>
          <p className="text-sm text-muted-foreground">
            Approved rules run after every scheduled sync
            {gmail.data && (
              <>
                {" "}
                ({formatInterval(gmail.data.sync_interval_hours)}
                {gmail.data.next_sync_at ? `; next ${formatWhen(gmail.data.next_sync_at)}` : ""};
                change it in{" "}
                <Link to="/settings" className="text-primary underline-offset-4 hover:underline">
                  Settings
                </Link>
                )
              </>
            )}
            . Each new or changed rule needs a preview and your approval first; a run never touches
            starred mail or more than 500 emails without asking.
          </p>
        </div>
        <Link
          to="/rules/new"
          className={`${linkButton} bg-primary text-primary-foreground shadow-sm shadow-primary/20 hover:brightness-110`}
        >
          <Plus />
          New rule
        </Link>
      </div>

      {rules.isPending && <LoaderCircle className="size-6 animate-spin text-muted-foreground" />}
      {rules.data && rules.data.length > 0 && <RulesTable rules={rules.data} />}
      {rules.data?.length === 0 && (
        <Card className="flex flex-col items-center gap-3 border-dashed px-6 py-12 text-center">
          <span className="grid size-12 place-items-center rounded-2xl bg-accent text-accent-foreground">
            <Workflow className="size-6" />
          </span>
          <p className="font-medium">No rules yet</p>
          <p className="max-w-md text-sm text-muted-foreground">
            Start from scratch, from a sender in the Analysis, or from a template below.
          </p>
        </Card>
      )}

      <Suggestions />

      {templates.data && (
        <div className="flex flex-col gap-3">
          <h3 className="flex items-center gap-2 text-sm font-semibold">
            <Sparkles className="size-4 text-primary" />
            Templates
          </h3>
          <div className="flex flex-wrap gap-2">
            {templates.data.map((t) => (
              <Link
                key={t.id}
                to={`/rules/new?template=${t.id}`}
                className={`${linkButton} border bg-card hover:bg-muted`}
              >
                {t.name}
              </Link>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
