import { LogOut, Menu, X } from "lucide-react";
import { useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router";

import { Button } from "@/components/ui";
import { useAuth } from "@/lib/auth";
import { cn } from "@/lib/utils";

import { JobsIndicator } from "@/components/job-list";

import { Brand } from "./brand";
import { ShortcutsHelp, useShortcuts } from "@/lib/shortcuts";

import { NAV } from "./nav";
import { ThemeToggle } from "./theme-toggle";

function SideNav({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <nav className="flex flex-col gap-1" aria-label="Main">
      {NAV.map(({ to, label, icon: Icon }) => (
        <NavLink
          key={to}
          to={to}
          end={to === "/"}
          onClick={onNavigate}
          className={({ isActive }) =>
            cn(
              "flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition",
              isActive
                ? "bg-accent text-accent-foreground"
                : "text-muted-foreground hover:bg-muted hover:text-foreground",
            )
          }
        >
          <Icon className="size-4" />
          {label}
        </NavLink>
      ))}
    </nav>
  );
}

export function AppShell() {
  const { me, logout } = useAuth();
  const [open, setOpen] = useState(false);
  const shortcuts = useShortcuts();
  const location = useLocation();
  const title = NAV.find((n) =>
    n.to === "/" ? location.pathname === "/" : location.pathname.startsWith(n.to),
  )?.label;

  return (
    <div className="min-h-dvh lg:grid lg:grid-cols-[15rem_1fr]">
      <aside className="hidden border-r bg-sidebar lg:flex lg:flex-col lg:gap-6 lg:p-4">
        <Brand className="px-2 pt-1" />
        <SideNav />
        <p className="mt-auto px-3 text-xs text-muted-foreground">
          {window.location.host} · press <kbd className="font-mono">?</kbd> for shortcuts
        </p>
      </aside>

      {open && (
        <div
          className="fixed inset-0 z-40 lg:hidden"
          role="dialog"
          aria-modal="true"
          aria-label="Menu"
        >
          <button
            type="button"
            className="absolute inset-0 bg-black/50 backdrop-blur-sm"
            aria-label="Close menu"
            onClick={() => setOpen(false)}
          />
          <div className="absolute inset-y-0 left-0 flex w-64 flex-col gap-6 border-r bg-sidebar p-4 shadow-xl">
            <div className="flex items-center justify-between">
              <Brand className="px-2" />
              <Button
                variant="ghost"
                size="icon"
                aria-label="Close menu"
                onClick={() => setOpen(false)}
              >
                <X />
              </Button>
            </div>
            <SideNav onNavigate={() => setOpen(false)} />
          </div>
        </div>
      )}

      <div className="flex min-w-0 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center gap-2 border-b bg-background/80 px-4 backdrop-blur lg:px-8">
          <Button
            variant="ghost"
            size="icon"
            className="lg:hidden"
            aria-label="Open menu"
            onClick={() => setOpen(true)}
          >
            <Menu />
          </Button>
          <h1 className="text-sm font-semibold">{title}</h1>
          <div className="ml-auto flex min-w-0 items-center gap-1">
            <JobsIndicator />
            <ThemeToggle />
            <span className="hidden px-2 text-sm text-muted-foreground sm:inline">
              {me?.username}
            </span>
            <Button variant="ghost" size="sm" aria-label="Sign out" onClick={() => void logout()}>
              <LogOut />
              <span className="hidden sm:inline">Sign out</span>
            </Button>
          </div>
        </header>
        <main className="bg-glow flex-1 px-4 py-6 lg:px-8 lg:py-8">
          <div className="mx-auto max-w-6xl">
            <Outlet />
          </div>
        </main>
        <ShortcutsHelp open={shortcuts.help} onClose={shortcuts.closeHelp} />
      </div>
    </div>
  );
}
