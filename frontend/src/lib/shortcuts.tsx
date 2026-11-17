import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";

import { Dialog } from "@/components/ui/dialog";

/** g then a letter: go to a page (D-025). */
export const GO: { key: string; to: string; label: string }[] = [
  { key: "h", to: "/", label: "Overview" },
  { key: "a", to: "/analysis", label: "Analysis" },
  { key: "m", to: "/mail", label: "Mail" },
  { key: "r", to: "/rules", label: "Rules" },
  { key: "e", to: "/archive", label: "Archive" },
  { key: "c", to: "/activity", label: "Activity" },
  { key: "t", to: "/stats", label: "Stats" },
  { key: "s", to: "/settings", label: "Settings" },
];

const OTHER: { keys: string; label: string }[] = [
  { keys: "/", label: "Search on this page" },
  { keys: "j / k", label: "Next / previous row (mail, archive)" },
  { keys: "Enter", label: "Open the row" },
  { keys: "?", label: "These shortcuts" },
  { keys: "Esc", label: "Leave a search box or close a dialog" },
];

function typing(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  return (
    target.isContentEditable ||
    ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName) ||
    target.closest("dialog") !== null
  );
}

function moveRow(by: number) {
  const rows = Array.from(document.querySelectorAll<HTMLElement>("[data-row]"));
  if (rows.length === 0) return;
  const at = rows.indexOf(document.activeElement as HTMLElement);
  const next =
    rows[
      at === -1 ? (by > 0 ? 0 : rows.length - 1) : Math.min(rows.length - 1, Math.max(0, at + by))
    ];
  next?.focus();
  next?.scrollIntoView({ block: "nearest" });
}

/** The app's keyboard shortcuts; returns whether the help is open and a way to close it. */
export function useShortcuts() {
  const navigate = useNavigate();
  const [help, setHelp] = useState(false);
  const pendingG = useRef<number | null>(null);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape" && event.target instanceof HTMLInputElement) {
        event.target.blur();
        return;
      }
      if (event.ctrlKey || event.metaKey || event.altKey || typing(event.target)) return;
      if (pendingG.current !== null) {
        window.clearTimeout(pendingG.current);
        pendingG.current = null;
        const page = GO.find((g) => g.key === event.key.toLowerCase());
        if (page) {
          event.preventDefault();
          navigate(page.to);
        }
        return;
      }
      switch (event.key) {
        case "g":
          pendingG.current = window.setTimeout(() => (pendingG.current = null), 1500);
          break;
        case "/": {
          const box = document.querySelector<HTMLInputElement>('[data-shortcut="search"]');
          if (box) {
            event.preventDefault();
            box.focus();
            box.select();
          }
          break;
        }
        case "?":
          event.preventDefault();
          setHelp((h) => !h);
          break;
        case "j":
          moveRow(1);
          break;
        case "k":
          moveRow(-1);
          break;
        case "Enter": {
          const row = document.activeElement as HTMLElement | null;
          if (row?.hasAttribute("data-row")) {
            event.preventDefault();
            row.querySelector<HTMLAnchorElement>("a")?.click();
          }
          break;
        }
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [navigate]);

  return { help, closeHelp: () => setHelp(false) };
}

export function ShortcutsHelp({ open, onClose }: { open: boolean; onClose: () => void }) {
  return (
    <Dialog open={open} onClose={onClose} title="Keyboard shortcuts">
      <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5 text-sm">
        {GO.map((g) => (
          <div key={g.key} className="contents">
            <dt>
              <kbd className="rounded border bg-muted px-1.5 font-mono text-xs">g</kbd>{" "}
              <kbd className="rounded border bg-muted px-1.5 font-mono text-xs">{g.key}</kbd>
            </dt>
            <dd className="text-muted-foreground">{g.label}</dd>
          </div>
        ))}
        {OTHER.map((o) => (
          <div key={o.keys} className="contents">
            <dt>
              <kbd className="rounded border bg-muted px-1.5 font-mono text-xs">{o.keys}</kbd>
            </dt>
            <dd className="text-muted-foreground">{o.label}</dd>
          </div>
        ))}
      </dl>
    </Dialog>
  );
}
