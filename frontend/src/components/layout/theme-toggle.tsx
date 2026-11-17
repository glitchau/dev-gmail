import { Monitor, Moon, Sun } from "lucide-react";

import { Button } from "@/components/ui";
import { useTheme, type ThemePreference } from "@/lib/theme";

const ORDER: ThemePreference[] = ["dark", "light", "system"];
const LABEL: Record<ThemePreference, string> = {
  dark: "Dark theme",
  light: "Light theme",
  system: "System theme",
};

/** One button that cycles dark → light → system. */
export function ThemeToggle() {
  const { preference, setPreference } = useTheme();
  const next = ORDER[(ORDER.indexOf(preference) + 1) % ORDER.length] ?? "dark";
  const Icon = preference === "dark" ? Moon : preference === "light" ? Sun : Monitor;
  return (
    <Button
      variant="ghost"
      size="icon"
      aria-label={`${LABEL[preference]}; switch to ${LABEL[next].toLowerCase()}`}
      title={LABEL[preference]}
      onClick={() => setPreference(next)}
    >
      <Icon />
    </Button>
  );
}
