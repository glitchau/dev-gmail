import { LoaderCircle, Monitor, Moon, ShieldCheck, Sun } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useSearchParams } from "react-router";

import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
  Label,
} from "@/components/ui";
import { AiCategoriesCard } from "@/components/ai-categories";
import { GmailConnectionCard } from "@/components/gmail-connection";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useTheme, type ThemePreference } from "@/lib/theme";
import { cn } from "@/lib/utils";

function PasswordForm() {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setMessage(null);
    try {
      await api.post("/auth/password", { current_password: current, new_password: next });
      setCurrent("");
      setNext("");
      setMessage({ ok: true, text: "Password changed. Other sessions were signed out." });
    } catch (e) {
      setMessage({ ok: false, text: e instanceof ApiError ? e.message : "Could not change it." });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="grid max-w-md gap-4">
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="current">Current password</Label>
        <Input
          id="current"
          type="password"
          autoComplete="current-password"
          required
          value={current}
          onChange={(e) => setCurrent(e.target.value)}
        />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="new">New password</Label>
        <Input
          id="new"
          type="password"
          autoComplete="new-password"
          minLength={12}
          required
          value={next}
          onChange={(e) => setNext(e.target.value)}
        />
        <p className="text-xs text-muted-foreground">
          At least 12 characters. A passphrase is easiest.
        </p>
      </div>
      {message && (
        <p role="status" className={cn("text-sm", message.ok ? "text-success" : "text-danger")}>
          {message.text}
        </p>
      )}
      <div>
        <Button type="submit" disabled={busy}>
          {busy && <LoaderCircle className="animate-spin" />}
          Change password
        </Button>
      </div>
    </form>
  );
}

const THEMES: { value: ThemePreference; label: string; icon: typeof Moon }[] = [
  { value: "dark", label: "Dark", icon: Moon },
  { value: "light", label: "Light", icon: Sun },
  { value: "system", label: "System", icon: Monitor },
];

export function SettingsPage() {
  const { me } = useAuth();
  const { preference, setPreference } = useTheme();
  // Google sends the browser back to /settings?gmail=connected (or ?gmail_error=...).
  const [params] = useSearchParams();
  const notice = params.get("gmail_error")
    ? { ok: false, text: params.get("gmail_error")! }
    : params.get("gmail") === "connected"
      ? { ok: true, text: "Gmail is connected. The first sync is reading your mailbox now." }
      : null;

  return (
    <div className="flex flex-col gap-6">
      <h2 className="text-2xl font-semibold tracking-tight">Settings</h2>

      <Card>
        <CardHeader>
          <CardTitle>Account</CardTitle>
          <CardDescription>
            Signed in as {me?.username}. There is one admin account.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <PasswordForm />
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <div className="flex items-center gap-2">
            <CardTitle>Two-step sign-in</CardTitle>
            <Badge tone="success">
              <ShieldCheck className="size-3" /> On
            </Badge>
          </div>
          <CardDescription>
            Lost your authenticator? On the server, run{" "}
            <code className="rounded bg-muted px-1">python -m app.cli reset-totp</code>; the next
            sign-in sets up a new one.
          </CardDescription>
        </CardHeader>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Appearance</CardTitle>
          <CardDescription>Saved in this browser.</CardDescription>
        </CardHeader>
        <CardContent>
          <div className="inline-flex rounded-lg border p-1" role="radiogroup" aria-label="Theme">
            {THEMES.map(({ value, label, icon: Icon }) => (
              <button
                key={value}
                type="button"
                role="radio"
                aria-checked={preference === value}
                onClick={() => setPreference(value)}
                className={cn(
                  "flex items-center gap-2 rounded-md px-3 py-1.5 text-sm font-medium transition",
                  preference === value
                    ? "bg-accent text-accent-foreground"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                <Icon className="size-4" />
                {label}
              </button>
            ))}
          </div>
        </CardContent>
      </Card>

      <GmailConnectionCard notice={notice} />

      <AiCategoriesCard />
    </div>
  );
}
