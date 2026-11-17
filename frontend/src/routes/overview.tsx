import { useQuery } from "@tanstack/react-query";
import {
  ArrowRight,
  Check,
  ChartColumn,
  Circle,
  HardDrive,
  Mail,
  MailOpen,
  Trophy,
  Workflow,
  type LucideIcon,
} from "lucide-react";
import { Link } from "react-router";

import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui";
import { api, type Overview } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useStats } from "@/lib/jobs";
import { cn, formatBytes, formatDateTime, formatNumber } from "@/lib/utils";

function Stat({
  icon: Icon,
  label,
  value,
  hint,
}: {
  icon: LucideIcon;
  label: string;
  value: string;
  hint: string;
}) {
  return (
    <Card className="p-5">
      <div className="flex items-center justify-between">
        <span className="text-sm text-muted-foreground">{label}</span>
        <span className="grid size-8 place-items-center rounded-lg bg-accent text-accent-foreground">
          <Icon className="size-4" />
        </span>
      </div>
      <p className="mt-3 text-2xl font-semibold tracking-tight tabular-nums">{value}</p>
      <p className="mt-1 truncate text-xs text-muted-foreground">{hint}</p>
    </Card>
  );
}

function Step({ done, title, text }: { done: boolean; title: string; text: string }) {
  return (
    <li className="flex gap-3">
      <span
        className={cn(
          "mt-0.5 grid size-6 shrink-0 place-items-center rounded-full border",
          done ? "border-success bg-success/15 text-success" : "text-muted-foreground",
        )}
      >
        {done ? <Check className="size-3.5" /> : <Circle className="size-2.5" />}
      </span>
      <div>
        <p className={cn("text-sm font-medium", done && "text-muted-foreground line-through")}>
          {title}
        </p>
        <p className="text-sm text-muted-foreground">{text}</p>
      </div>
    </li>
  );
}

function ButtonLink({
  to,
  icon: Icon,
  children,
}: {
  to: string;
  icon: LucideIcon;
  children: string;
}) {
  return (
    <Link
      to={to}
      className="inline-flex h-10 items-center gap-2 rounded-lg bg-primary px-4 text-sm font-medium text-primary-foreground shadow-sm shadow-primary/20 transition hover:brightness-110"
    >
      <Icon className="size-4" />
      {children}
    </Link>
  );
}

export function OverviewPage() {
  const { me } = useAuth();
  const overview = useQuery({
    queryKey: ["overview"],
    queryFn: () => api.get<Overview>("/overview"),
  });
  const stats = useStats();
  const data = overview.data;
  const connected = data?.gmail_connected ?? false;
  const synced = connected && data?.last_sync_at !== null;

  return (
    <div className="flex flex-col gap-8">
      <div>
        <h2 className="text-2xl font-semibold tracking-tight">Welcome back, {me?.username}</h2>
        <p className="text-sm text-muted-foreground">
          Find what fills your inbox, clear it out with rules, and archive what you want to keep.
        </p>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat
          icon={Mail}
          label="Emails"
          value={connected ? formatNumber(data?.mailbox_messages ?? 0) : "Not connected"}
          hint={connected ? (data?.gmail_email ?? "") : "Connect Gmail in Settings"}
        />
        <Stat
          icon={HardDrive}
          label="Space in Gmail"
          value={connected ? formatBytes(data?.mailbox_bytes ?? 0) : "—"}
          hint={synced ? `Synced ${formatDateTime(data?.last_sync_at)}` : "After the first sync"}
        />
        <Stat
          icon={MailOpen}
          label="Unread"
          value={connected ? formatNumber(data?.mailbox_unread ?? 0) : "—"}
          hint="Never opened"
        />
        <Stat
          icon={Workflow}
          label="Active rules"
          value={formatNumber(data?.active_rules ?? 0)}
          hint="Approved, running after each sync"
        />
      </div>

      {stats.data && stats.data.since !== null && (
        <Link
          to="/stats"
          className="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-xl border bg-card p-4 text-sm shadow-sm transition hover:bg-muted"
        >
          <span className="grid size-8 place-items-center rounded-lg bg-accent text-accent-foreground">
            <Trophy className="size-4" />
          </span>
          <span>
            <span className="font-semibold tabular-nums">
              {formatBytes(stats.data.freed.bytes)}
            </span>{" "}
            freed so far: {formatNumber(stats.data.freed.emails)} emails moved to the Bin,{" "}
            {formatNumber(stats.data.archive.emails)} archived.
          </span>
          <span className="ml-auto flex items-center gap-1 text-primary">
            See the stats <ArrowRight className="size-4" />
          </span>
        </Link>
      )}

      <Card>
        <CardHeader>
          <div className="flex items-center gap-2">
            <CardTitle>Getting started</CardTitle>
            <Badge tone="accent">Phase 4 of 5</Badge>
          </div>
          <CardDescription>The steps to a tidy mailbox.</CardDescription>
        </CardHeader>
        <CardContent>
          <ol className="flex flex-col gap-4">
            <Step
              done
              title="Admin account with two-step sign-in"
              text="Password plus an authenticator code."
            />
            <Step
              done={connected}
              title="Connect Gmail"
              text="Sign in with Google once; the app keeps an encrypted token."
            />
            <Step
              done={synced}
              title="First sync"
              text="Sender, subject, date, size and labels of every email (not the contents)."
            />
            <Step
              done={(data?.active_rules ?? 0) > 0}
              title="Look at the analysis"
              text="Top senders, space by year and category, unsubscribe candidates."
            />
            <Step
              done={(data?.active_rules ?? 0) > 0}
              title="Create your first rule"
              text="For example: bin job adverts older than 14 days (a template)."
            />
            <Step
              done={(data?.archive.messages ?? 0) > 0}
              title="Archive what you want to keep"
              text="Saved on your server as the original .eml, checked, then binned in Gmail if you like."
            />
          </ol>
          <div className="mt-6 flex flex-wrap gap-2">
            {synced ? (
              <ButtonLink to="/analysis" icon={ChartColumn}>
                Open the analysis
              </ButtonLink>
            ) : (
              <ButtonLink to="/settings" icon={connected ? ArrowRight : Mail}>
                {connected ? "See the sync" : "Connect Gmail"}
              </ButtonLink>
            )}
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
