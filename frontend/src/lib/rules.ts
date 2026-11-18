import type { ArchiveMode, Rule, RuleAction, RuleDefinition, RunStatus } from "./api";
import { formatWhen } from "./utils";

export const ACTION_LABEL: Record<RuleAction, string> = {
  trash: "Move to Bin",
  label: "Add label",
  mark_read: "Mark read",
  remove_inbox: "Remove from Inbox",
  archive: "Archive",
  keep: "Keep (do nothing)",
};

/** A Keep rule: their mail is left alone on purpose; it never runs (D-041). */
export function isKeep(rule: { definition: RuleDefinition }): boolean {
  return rule.definition.actions.length === 1 && rule.definition.actions[0] === "keep";
}

/** What happens to the Gmail copy once the archived one is checked (D-007). */
export const ARCHIVE_MODE_LABEL: Record<ArchiveMode, string> = {
  bin: "Move to Bin",
  keep: "Leave in Gmail",
  label: "Add a Gmail label",
};

export const RUN_STATUS_LABEL: Record<RunStatus, string> = {
  running: "Running",
  previewing: "Previewing",
  preview: "Preview",
  done: "Done",
  partial: "Partly done",
  needs_approval: "Waiting for you",
  error: "Failed",
};

export function emptyDefinition(): RuleDefinition {
  return {
    conditions: {
      senders: [],
      subject: "",
      words: "",
      category: null,
      label: "",
      older_than_days: null,
      larger_than_mb: null,
      has_attachment: false,
      unread: null,
      ai_category: null,
      ai_min_confidence: 0.8,
    },
    extra_query: "",
    actions: ["trash"],
    label_name: "",
    include_important: false,
    archive_mode: "bin",
  };
}

export type RuleState = "draft" | "active" | "paused" | "waiting" | "keep";

/** What the rule is doing, for its badge. */
export function ruleState(rule: Rule): RuleState {
  if (isKeep(rule)) return "keep";
  if (!rule.approved) return "draft";
  if (rule.pending_count !== null) return "waiting";
  return rule.enabled ? "active" : "paused";
}

export const STATE_LABEL: Record<RuleState, string> = {
  draft: "Needs approval",
  active: "Active",
  paused: "Paused",
  waiting: "Waiting for you",
  keep: "Keeps mail",
};

/** "a@b.c, d.com" or one per line -> ["a@b.c", "d.com"]. */
export function parseSenders(text: string): string[] {
  return text
    .split(/[\s,;]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

/** When the rule next runs on its own (D-035), in a sentence; null for a draft. */
export function nextRunText(rule: Rule, now = new Date()): string | null {
  if (isKeep(rule)) return "Never runs: their mail is left as it is.";
  if (!rule.approved) return null;
  if (rule.run_queued) return "Run now is waiting in the queue.";
  if (!rule.enabled) return "Paused: it won't run on its own.";
  if (!rule.next_run_at) return "Automatic runs are off: the sync frequency in Settings is Off.";
  if (new Date(rule.next_run_at).getTime() - now.getTime() < 90_000)
    return "Next run: after the sync that is starting now.";
  return `Next run: ${formatWhen(rule.next_run_at, now)}, after the sync.`;
}
