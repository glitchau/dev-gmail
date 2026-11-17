import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { Badge, Card } from "@/components/ui";

/** A page whose feature is still to come: what it will do, and in which phase. */
export function ComingSoon({
  icon: Icon,
  title,
  phase,
  children,
}: {
  icon: LucideIcon;
  title: string;
  phase: string;
  children: ReactNode;
}) {
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h2 className="text-2xl font-semibold tracking-tight">{title}</h2>
      </div>
      <Card className="flex flex-col items-center gap-4 border-dashed px-6 py-14 text-center">
        <span className="grid size-12 place-items-center rounded-2xl bg-accent text-accent-foreground">
          <Icon className="size-6" />
        </span>
        <Badge tone="accent">{phase}</Badge>
        <div className="max-w-lg space-y-2 text-sm text-muted-foreground">{children}</div>
      </Card>
    </div>
  );
}
