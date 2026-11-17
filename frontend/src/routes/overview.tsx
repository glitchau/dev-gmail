import { useQuery } from "@tanstack/react-query";
import {
  Archive,
  Check,
  Circle,
  HardDrive,
  Mail,
  ShieldCheck,
  Workflow,
  type LucideIcon,
} from "lucide-react";

import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui";
import { api, type Overview } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { cn, formatBytes, formatNumber } from "@/lib/utils";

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
      <p className="mt-1 text-xs text-muted-foreground">{hint}</p>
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

export function OverviewPage() {
  const { me } = useAuth();
  const overview = useQuery({
    queryKey: ["overview"],
    queryFn: () => api.get<Overview>("/overview"),
  });
  const data = overview.data;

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
          label="Gmail"
          value={data?.gmail_connected ? "Connected" : "Not connected"}
          hint="Connect your account in phase 2"
        />
        <Stat
          icon={Workflow}
          label="Active rules"
          value={formatNumber(data?.active_rules ?? 0)}
          hint="Preview first, then scheduled"
        />
        <Stat
          icon={Archive}
          label="Archived emails"
          value={formatNumber(data?.archive.messages ?? 0)}
          hint="Kept on the server"
        />
        <Stat
          icon={HardDrive}
          label="Archive size"
          value={formatBytes(data?.archive.bytes ?? 0)}
          hint="Copied off the server incrementally"
        />
      </div>

      <Card>
        <CardHeader>
          <div className="flex items-center gap-2">
            <CardTitle>Getting started</CardTitle>
            <Badge tone="accent">Phase 1 of 5</Badge>
          </div>
          <CardDescription>
            The steps to a tidy mailbox. The guide is docs/GOOGLE_SETUP.md.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <ol className="flex flex-col gap-4">
            <Step
              done
              title="Admin account with two-step sign-in"
              text="Password plus an authenticator code."
            />
            <Step
              done={false}
              title="Create the Google Cloud project"
              text="Enable the Gmail API and an OAuth client for this site."
            />
            <Step
              done={false}
              title="Connect Gmail"
              text="Sign in with Google once; the app keeps an encrypted token."
            />
            <Step
              done={false}
              title="Look at the analysis"
              text="Top senders, space by age and category, unsubscribe candidates."
            />
            <Step
              done={false}
              title="Create your first rule"
              text="For example: bin job adverts older than 14 days."
            />
          </ol>
          <div className="mt-6 flex flex-wrap gap-2">
            <Button disabled>
              <Mail />
              Connect Gmail
            </Button>
            <Button variant="secondary" disabled>
              <ShieldCheck />
              Review permissions
            </Button>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
