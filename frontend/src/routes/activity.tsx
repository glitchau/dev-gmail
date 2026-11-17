import { useQuery } from "@tanstack/react-query";
import { LoaderCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { useLocation } from "react-router";

import { JobList } from "@/components/job-list";

import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui";
import { describe } from "@/lib/activity";
import { api, type ActivityEvent } from "@/lib/api";
import { cn, formatDateTime } from "@/lib/utils";

type Kind = "all" | "actions" | "security";
const KINDS: { id: Kind; label: string }[] = [
  { id: "all", label: "Everything" },
  { id: "actions", label: "Mail and rules" },
  { id: "security", label: "Sign-ins" },
];

export function ActivityPage() {
  const [kind, setKind] = useState<Kind>("all");
  const events = useQuery({
    queryKey: ["activity", kind],
    queryFn: () => api.get<ActivityEvent[]>(`/activity?kind=${kind}&limit=200`),
  });
  const { hash } = useLocation();
  useEffect(() => {
    if (hash === "#jobs") document.getElementById("jobs")?.scrollIntoView?.({ block: "start" });
  }, [hash]);

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h2 className="text-2xl font-semibold tracking-tight">Activity</h2>
        <p className="text-sm text-muted-foreground">Everything the app did, newest first.</p>
      </div>
      <Card id="jobs" className="scroll-mt-20">
        <CardHeader>
          <CardTitle>Background jobs</CardTitle>
          <CardDescription>
            Binning, archiving, rule runs and syncs run one at a time: what is running now, then the
            queue in order (move or cancel what waits), then the latest. A running one-off action
            can be stopped; what it already did stays done.
          </CardDescription>
        </CardHeader>
        <div className="border-t">
          <JobList />
        </div>
      </Card>
      <div className="inline-flex w-fit rounded-lg border p-1" role="radiogroup" aria-label="Show">
        {KINDS.map((k) => (
          <button
            key={k.id}
            type="button"
            role="radio"
            aria-checked={kind === k.id}
            onClick={() => setKind(k.id)}
            className={cn(
              "rounded-md px-3 py-1 text-sm transition",
              kind === k.id
                ? "bg-accent text-accent-foreground"
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            {k.label}
          </button>
        ))}
      </div>
      <Card>
        {events.isPending && (
          <LoaderCircle className="m-5 size-5 animate-spin text-muted-foreground" />
        )}
        {events.data?.length === 0 && (
          <p className="p-5 text-sm text-muted-foreground">Nothing yet.</p>
        )}
        <ul className="divide-y">
          {events.data?.map((event) => {
            const { icon: Icon, text, tone } = describe(event);
            return (
              <li key={event.id} className="flex items-start gap-3 px-5 py-3">
                <span
                  className={cn(
                    "mt-0.5 grid size-7 shrink-0 place-items-center rounded-lg",
                    tone === "danger"
                      ? "bg-danger/15 text-danger"
                      : "bg-accent text-accent-foreground",
                  )}
                >
                  <Icon className="size-3.5" />
                </span>
                <div className="min-w-0 flex-1">
                  <p className="text-sm">{text}</p>
                  <p className="text-xs text-muted-foreground">
                    {formatDateTime(event.created_at)}
                    {event.actor === "rule" ? " · automatic" : ""}
                  </p>
                </div>
              </li>
            );
          })}
        </ul>
      </Card>
    </div>
  );
}
