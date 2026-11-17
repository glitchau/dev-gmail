import type { Rule, RuleAction, RuleDefinition, RunStatus } from "./api";

export const ACTION_LABEL: Record<RuleAction, string> = {
  trash: "Move to Bin",
  label: "Add label",
  mark_read: "Mark read",
  remove_inbox: "Remove from Inbox",
};

export const RUN_STATUS_LABEL: Record<RunStatus, string> = {
  running: "Running",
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
    },
    extra_query: "",
    actions: ["trash"],
    label_name: "",
    include_important: false,
  };
}

export type RuleState = "draft" | "active" | "paused" | "waiting";

/** What the rule is doing, for its badge. */
export function ruleState(rule: Rule): RuleState {
  if (!rule.approved) return "draft";
  if (rule.pending_count !== null) return "waiting";
  return rule.enabled ? "active" : "paused";
}

export const STATE_LABEL: Record<RuleState, string> = {
  draft: "Needs preview and approval",
  active: "Active, runs daily",
  paused: "Paused",
  waiting: "Waiting for you",
};

/** "a@b.c, d.com" or one per line -> ["a@b.c", "d.com"]. */
export function parseSenders(text: string): string[] {
  return text
    .split(/[\s,;]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}
