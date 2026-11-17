import { Mail } from "lucide-react";

import { cn } from "@/lib/utils";

export const APP_NAME = "Mail Tidy";

export function Brand({ className }: { className?: string }) {
  return (
    <div className={cn("flex items-center gap-2.5 font-semibold tracking-tight", className)}>
      <span className="grid size-8 place-items-center rounded-lg bg-gradient-to-br from-indigo-400 to-violet-600 text-white shadow-md shadow-violet-500/25">
        <Mail className="size-4" />
      </span>
      {APP_NAME}
    </div>
  );
}
