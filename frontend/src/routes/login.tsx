import { useQuery } from "@tanstack/react-query";
import { ArrowRight, KeyRound, LoaderCircle, ShieldCheck } from "lucide-react";
import { useState, type FormEvent } from "react";

import { Brand } from "@/components/layout/brand";
import { ThemeToggle } from "@/components/layout/theme-toggle";
import {
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
  Label,
} from "@/components/ui";
import { api, ApiError, setCsrfToken, type LoginResult, type TotpSetup } from "@/lib/api";
import { useAuth } from "@/lib/auth";

type Step = "password" | "totp" | "totp_setup";

function errorText(error: unknown): string {
  return error instanceof ApiError ? error.message : "Something went wrong. Try again.";
}

function PasswordStep({ onDone }: { onDone: (next: Step) => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const result = await api.post<LoginResult>("/auth/login", { username, password });
      setCsrfToken(result.csrf_token);
      onDone(result.next);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="username">Username</Label>
        <Input
          id="username"
          autoComplete="username"
          autoFocus
          required
          value={username}
          onChange={(e) => setUsername(e.target.value)}
        />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="password">Password</Label>
        <Input
          id="password"
          type="password"
          autoComplete="current-password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
      </div>
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      <Button type="submit" disabled={busy}>
        {busy ? <LoaderCircle className="animate-spin" /> : <ArrowRight />}
        Continue
      </Button>
    </form>
  );
}

function CodeForm({ submitLabel }: { submitLabel: string }) {
  const { refresh } = useAuth();
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const me = await api.post<{ csrf_token: string }>("/auth/totp", { code });
      setCsrfToken(me.csrf_token);
      await refresh();
    } catch (e) {
      setError(errorText(e));
      setCode("");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="code">6-digit code</Label>
        <Input
          id="code"
          inputMode="numeric"
          autoComplete="one-time-code"
          pattern="[0-9 ]{6,7}"
          maxLength={7}
          autoFocus
          required
          className="text-center font-mono text-lg tracking-[0.4em]"
          value={code}
          onChange={(e) => setCode(e.target.value)}
        />
      </div>
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      <Button type="submit" disabled={busy}>
        {busy ? <LoaderCircle className="animate-spin" /> : <ShieldCheck />}
        {submitLabel}
      </Button>
    </form>
  );
}

function SetupStep() {
  const setup = useQuery({
    queryKey: ["totp-setup"],
    queryFn: () => api.get<TotpSetup>("/auth/totp/setup"),
    staleTime: Infinity,
  });
  return (
    <div className="flex flex-col gap-5">
      <ol className="list-decimal space-y-1 pl-5 text-sm text-muted-foreground">
        <li>
          Open an authenticator app (Google Authenticator, Microsoft Authenticator, 1Password...).
        </li>
        <li>Scan this code, or type the key below.</li>
        <li>Enter the 6-digit code it shows.</li>
      </ol>
      {setup.data ? (
        <div className="flex flex-col items-center gap-3">
          <img
            src={setup.data.qr_code}
            alt="QR code for your authenticator app"
            className="size-44 rounded-lg bg-white p-1"
          />
          <code className="rounded-md bg-muted px-2 py-1 text-xs break-all select-all">
            {setup.data.secret.match(/.{1,4}/g)?.join(" ")}
          </code>
        </div>
      ) : setup.isError ? (
        <p role="alert" className="text-sm text-danger">
          {errorText(setup.error)}
        </p>
      ) : (
        <div className="grid h-44 place-items-center">
          <LoaderCircle className="size-6 animate-spin text-muted-foreground" />
        </div>
      )}
      <CodeForm submitLabel="Turn on and sign in" />
    </div>
  );
}

const HEADINGS: Record<Step, { title: string; description: string }> = {
  password: { title: "Sign in", description: "Admin access to your mailbox tools." },
  totp: { title: "Two-step sign-in", description: "Enter the code from your authenticator app." },
  totp_setup: {
    title: "Set up two-step sign-in",
    description: "Required once: this site can act on your mailbox.",
  },
};

export function LoginPage({ initialStep = "password" }: { initialStep?: Step }) {
  const [step, setStep] = useState<Step>(initialStep);
  const heading = HEADINGS[step];

  return (
    <div className="bg-glow relative grid min-h-dvh place-items-center px-4 py-10">
      <div className="absolute top-4 right-4">
        <ThemeToggle />
      </div>
      <div className="flex w-full max-w-sm flex-col items-center gap-6">
        <Brand className="text-lg" />
        <Card className="w-full shadow-xl shadow-black/5">
          <CardHeader className="items-center text-center">
            <span className="mb-2 grid size-10 place-items-center rounded-full bg-accent text-accent-foreground">
              {step === "password" ? (
                <KeyRound className="size-5" />
              ) : (
                <ShieldCheck className="size-5" />
              )}
            </span>
            <CardTitle className="text-lg">{heading.title}</CardTitle>
            <CardDescription>{heading.description}</CardDescription>
          </CardHeader>
          <CardContent>
            {step === "password" && <PasswordStep onDone={setStep} />}
            {step === "totp" && <CodeForm submitLabel="Sign in" />}
            {step === "totp_setup" && <SetupStep />}
          </CardContent>
        </Card>
        {step !== "password" && (
          <Button variant="ghost" size="sm" onClick={() => setStep("password")}>
            Use a different account
          </Button>
        )}
        {/* Plain pages served by the server (D-044), so full page loads, not router links. */}
        <nav className="flex gap-4 text-xs text-muted-foreground">
          <a href="/about" className="hover:text-foreground hover:underline">
            About
          </a>
          <a href="/privacy" className="hover:text-foreground hover:underline">
            Privacy
          </a>
          <a href="/terms" className="hover:text-foreground hover:underline">
            Terms
          </a>
        </nav>
      </div>
    </div>
  );
}
