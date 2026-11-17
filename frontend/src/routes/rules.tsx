import { useQuery } from "@tanstack/react-query";
import { Clock, Lightbulb, LoaderCircle, Plus, Sparkles, Workflow } from "lucide-react";
import { Link, useNavigate } from "react-router";

import { Badge, Card } from "@/components/ui";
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

function RuleCard({ rule }: { rule: Rule }) {
  const state = ruleState(rule);
  return (
    <Link to={`/rules/${rule.id}`} className="block">
      <Card className="flex flex-col gap-3 p-5 transition hover:border-primary/50 hover:shadow-md">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="font-semibold">{rule.name}</h3>
          <Badge tone={STATE_TONE[state]}>
            {state === "waiting"
              ? `${formatNumber(rule.pending_count ?? 0)} match: approve the run`
              : STATE_LABEL[state]}
          </Badge>
          {rule.definition.conditions.ai_category && (
            <Badge>AI: {rule.definition.conditions.ai_category}</Badge>
          )}
          {rule.definition.actions.map((a) => (
            <Badge key={a} tone="accent">
              {a === "label"
                ? `Label "${rule.definition.label_name}"`
                : a === "archive"
                  ? `Archive, ${ARCHIVE_MODE_LABEL[rule.definition.archive_mode].toLowerCase()}`
                  : ACTION_LABEL[a]}
            </Badge>
          ))}
        </div>
        <code className="block truncate rounded-md bg-muted px-2 py-1 text-xs text-muted-foreground">
          {rule.query}
        </code>
        {nextRunText(rule) && (
          <p className="flex items-center gap-1.5 text-sm">
            <Clock className="size-3.5 text-muted-foreground" />
            {nextRunText(rule)}
          </p>
        )}
        <p className="text-sm text-muted-foreground">
          {rule.stats.runs === 0 ? (
            "Not run yet."
          ) : (
            <>
              {formatNumber(rule.stats.acted)} emails in {formatNumber(rule.stats.runs)} runs
              {rule.definition.actions.includes("trash") && (
                <>, {formatBytes(rule.stats.bytes)} freed</>
              )}
              . Last run {formatDateTime(rule.last_run_at)}
              {rule.last_run_status && `: ${RUN_STATUS_LABEL[rule.last_run_status].toLowerCase()}`}.
            </>
          )}
        </p>
      </Card>
    </Link>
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
      {rules.data && rules.data.length > 0 && (
        <div className="grid gap-3">
          {rules.data.map((rule) => (
            <RuleCard key={rule.id} rule={rule} />
          ))}
        </div>
      )}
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
