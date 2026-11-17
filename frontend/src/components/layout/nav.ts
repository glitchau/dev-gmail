import {
  Activity,
  Archive,
  ChartColumn,
  Inbox,
  LayoutDashboard,
  Settings,
  Workflow,
  type LucideIcon,
} from "lucide-react";

export type NavItem = { to: string; label: string; icon: LucideIcon };

export const NAV: NavItem[] = [
  { to: "/", label: "Overview", icon: LayoutDashboard },
  { to: "/analysis", label: "Analysis", icon: ChartColumn },
  { to: "/mail", label: "Mail", icon: Inbox },
  { to: "/rules", label: "Rules", icon: Workflow },
  { to: "/archive", label: "Archive", icon: Archive },
  { to: "/activity", label: "Activity", icon: Activity },
  { to: "/settings", label: "Settings", icon: Settings },
];
