import {
  Archive,
  Bookmark,
  MailX,
  Clock,
  Pause,
  Play,
  CircleStop,
  Sparkles,
  ArchiveRestore,
  Download,
  KeyRound,
  LogIn,
  LogOut,
  Mail,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Trash2,
  Workflow,
  type LucideIcon,
} from "lucide-react";

import type { ActivityEvent } from "./api";
import { formatBytes, formatNumber } from "./utils";

const num = (v: unknown) => (typeof v === "number" ? v : 0);
const str = (v: unknown) => (typeof v === "string" ? v : "");

/** A sentence and an icon for each kind of event. */
export function describe(event: ActivityEvent): {
  icon: LucideIcon;
  text: string;
  tone?: "danger";
} {
  const d = event.detail;
  switch (event.action) {
    case "rule.run": {
      const status = str(d.status);
      const rule = `"${str(d.rule)}"`;
      const how = str(d.trigger) === "schedule" ? "scheduled run" : "run";
      if (status === "needs_approval")
        return {
          icon: Workflow,
          text: `${rule} ${how}: ${formatNumber(num(d.matched))} match, waiting for your approval`,
        };
      if (status === "error")
        return { icon: Workflow, text: `${rule} ${how} failed`, tone: "danger" };
      const binned = Array.isArray(d.actions) && d.actions.includes("trash");
      if (Array.isArray(d.actions) && d.actions.includes("archive"))
        return {
          icon: Archive,
          text:
            `${rule} ${how}: ${formatNumber(num(d.acted))} emails archived` +
            (num(d.failed) ? `, ${num(d.failed)} failed` : "") +
            (str(d.error) ? ` (${str(d.error)})` : ""),
          tone: str(d.error) ? "danger" : undefined,
        };
      return {
        icon: Workflow,
        text:
          `${rule} ${how}: ${formatNumber(num(d.acted))} emails ${binned ? "moved to the Bin" : "tidied"}` +
          (binned && num(d.bytes) ? ` (${formatBytes(num(d.bytes))})` : "") +
          (num(d.failed) ? `, ${num(d.failed)} failed` : ""),
      };
    }
    case "rule.created":
      return { icon: Workflow, text: `Rule "${str(d.name)}" created` };
    case "rule.updated":
      return {
        icon: Workflow,
        text: `Rule #${num(d.rule_id)} changed${d.approval_reset ? " (needs approval again)" : ""}`,
      };
    case "rule.approved":
      return {
        icon: ShieldCheck,
        text: `Rule #${num(d.rule_id)} approved (${formatNumber(num(d.matched))} matched)`,
      };
    case "rule.deleted":
      return { icon: Workflow, text: `Rule "${str(d.name)}" deleted` };
    case "rule.paused":
      return { icon: Workflow, text: `Rule #${num(d.rule_id)} paused` };
    case "rule.enabled":
      return { icon: Workflow, text: `Rule #${num(d.rule_id)} resumed` };
    case "rule.run_requested":
      return { icon: Workflow, text: `Run now for rule #${num(d.rule_id)}` };
    case "gmail.bin_sender":
      return {
        icon: Trash2,
        text: `${formatNumber(num(d.binned))} emails from ${str(d.sender)} moved to the Bin (${formatBytes(num(d.bytes))})`,
      };
    case "archive.job": {
      const mode =
        str(d.mode) === "bin" ? ", then binned" : str(d.mode) === "label" ? ", then labelled" : "";
      if (str(d.status) === "error")
        return { icon: Archive, text: "Archiving failed", tone: "danger" };
      return {
        icon: Archive,
        text:
          `${formatNumber(num(d.archived))} emails archived${mode} (${formatBytes(num(d.bytes))})` +
          (num(d.failed) ? `, ${num(d.failed)} failed` : ""),
      };
    }
    case "mail.action": {
      const acts = Array.isArray(d.actions) ? (d.actions as string[]) : [];
      const what = acts.includes("trash")
        ? "moved to the Bin"
        : acts.includes("archive")
          ? "archived"
          : acts.includes("label")
            ? `labelled "${str(d.label)}"`
            : "tidied";
      const status = str(d.status);
      if (status === "error" && !num(d.done))
        return { icon: Trash2, text: `One-off action on ${str(d.scope)} failed`, tone: "danger" };
      return {
        icon: acts.includes("archive") ? Archive : acts.includes("trash") ? Trash2 : Mail,
        text:
          `${formatNumber(num(d.done))} emails ${what} (${str(d.scope)})` +
          (num(d.bytes) ? `, ${formatBytes(num(d.bytes))}` : "") +
          (status === "stopped"
            ? `, stopped by you after ${formatNumber(num(d.done))} of ${formatNumber(num(d.requested))}`
            : "") +
          (num(d.failed) ? `, ${num(d.failed)} failed` : ""),
      };
    }
    case "mail.action_requested":
      return {
        icon: Mail,
        text: `Started a one-off action on ${formatNumber(num(d.count))} emails (${str(d.scope)})`,
      };
    case "queue.cancelled":
      return {
        icon: Clock,
        text: `Cancelled a queued task${str(d.title) ? `: ${str(d.title)}` : ""}`,
      };
    case "queue.paused":
      return { icon: Pause, text: "Paused the task queue" };
    case "queue.resumed":
      return { icon: Play, text: "Resumed the task queue" };
    case "gmail.schedule":
      return {
        icon: RefreshCw,
        text:
          num(d.sync_interval_hours) === 0
            ? "Automatic syncs turned off"
            : `Sync frequency set to every ${num(d.sync_interval_hours)} hours`,
      };
    case "categories.paused":
      return {
        icon: Pause,
        text: str(d.until)
          ? `AI categories paused until ${new Date(str(d.until)).toLocaleString("en-AU")}`
          : "AI categories paused until resumed",
      };
    case "categories.resumed":
      return { icon: Play, text: "AI categories resumed" };
    case "categories.hours":
      return {
        icon: Sparkles,
        text: d.enabled
          ? `AI categories run only from ${str(d.start)} to ${str(d.end)}`
          : "AI categories run at any time",
      };
    case "mail.action_stop":
      return { icon: CircleStop, text: `Asked job #${num(d.job_id)} to stop` };
    case "archive.requested":
      return { icon: Archive, text: `Archiving ${formatNumber(num(d.count))} emails` };
    case "archive.restored":
      return {
        icon: ArchiveRestore,
        text: `Put back into Gmail: "${str(d.subject)}"${str(d.how) === "untrash" ? " (out of the Bin)" : ""}`,
      };
    case "archive.exported":
      return {
        icon: Download,
        text: `${formatNumber(num(d.count))} archived emails downloaded as a zip`,
      };
    case "categories.changed":
      return {
        icon: Sparkles,
        text: `AI categories changed${d.recategorise ? " (everything is categorised again)" : ""}`,
      };
    case "categories.worker_key":
      return { icon: Sparkles, text: "New key for the AI worker" };
    case "categories.worker_key_revoked":
      return { icon: Sparkles, text: "AI worker key removed" };
    case "gmail.unsubscribe":
      return {
        icon: MailX,
        text:
          str(d.status) === "done"
            ? `Unsubscribed from ${str(d.sender)}`
            : str(d.status) === "failed"
              ? `${str(d.sender)} refused the one-click unsubscribe`
              : `Opened ${str(d.sender)}'s unsubscribe page`,
        tone: str(d.status) === "failed" ? "danger" : undefined,
      };
    case "view.saved":
      return { icon: Bookmark, text: `View "${str(d.name)}" saved` };
    case "view.deleted":
      return { icon: Bookmark, text: `View "${str(d.name)}" deleted` };
    case "gmail.connected":
      return { icon: Mail, text: `Gmail connected: ${str(d.email)}` };
    case "gmail.disconnected":
      return { icon: Mail, text: `Gmail disconnected: ${str(d.email)}` };
    case "gmail.sync_started":
      return { icon: RefreshCw, text: d.full ? "Full re-sync started" : "Sync started" };
    case "login.succeeded":
      return { icon: LogIn, text: "Signed in" };
    case "login.failed":
      return { icon: ShieldAlert, text: "Wrong password", tone: "danger" };
    case "login.code_failed":
      return { icon: ShieldAlert, text: "Wrong authenticator code", tone: "danger" };
    case "logout":
      return { icon: LogOut, text: "Signed out" };
    case "totp.enabled":
      return { icon: ShieldCheck, text: "Two-step sign-in set up" };
    case "password.changed":
      return { icon: KeyRound, text: "Password changed" };
    default:
      return { icon: Workflow, text: event.action };
  }
}
