import { LoaderCircle, Mail } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { SyncProgress } from "@/components/gmail-connection";
import { Card } from "@/components/ui";
import { useGmailStatus } from "@/lib/gmail";

/** Shows its children once Gmail is connected and has been synced at least once. */
export function NeedsGmail({ children }: { children: ReactNode }) {
  const status = useGmailStatus();
  const data = status.data;

  if (status.isPending) {
    return (
      <LoaderCircle className="size-6 animate-spin text-muted-foreground" aria-label="Loading" />
    );
  }
  if (!data?.connected) {
    return (
      <Card className="flex flex-col items-center gap-3 border-dashed px-6 py-14 text-center">
        <span className="grid size-12 place-items-center rounded-2xl bg-accent text-accent-foreground">
          <Mail className="size-6" />
        </span>
        <p className="font-medium">Connect Gmail to see this</p>
        <p className="max-w-md text-sm text-muted-foreground">
          In{" "}
          <Link to="/settings" className="text-primary underline-offset-4 hover:underline">
            Settings
          </Link>
          , connect your Gmail account. The first sync reads every email&apos;s sender, subject,
          date and size (not the contents).
        </p>
      </Card>
    );
  }
  if (!data.sync?.last_sync_at) {
    return (
      <Card className="p-6">
        <SyncProgress status={data} />
      </Card>
    );
  }
  return <>{children}</>;
}
