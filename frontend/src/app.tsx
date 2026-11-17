import { LoaderCircle } from "lucide-react";
import { Navigate, Route, Routes } from "react-router";

import { AppShell } from "@/components/layout/app-shell";
import { useAuth } from "@/lib/auth";
import { LoginPage } from "@/routes/login";
import { OverviewPage } from "@/routes/overview";
import { AnalysisPage } from "@/routes/analysis";
import { ActivityPage } from "@/routes/activity";
import { ArchivePage } from "@/routes/archive";
import { MailPage } from "@/routes/mail";
import { MailMessagePage } from "@/routes/mail-message";
import { ArchiveMessagePage } from "@/routes/archive-message";
import { ArchiveNewPage } from "@/routes/archive-new";
import { RuleEditorPage } from "@/routes/rule-editor";
import { RulesPage } from "@/routes/rules";
import { SettingsPage } from "@/routes/settings";
import { StatsPage } from "@/routes/stats";

export function App() {
  const { me, loading } = useAuth();

  if (loading) {
    return (
      <div className="grid min-h-dvh place-items-center" aria-busy="true">
        <LoaderCircle className="size-6 animate-spin text-muted-foreground" aria-label="Loading" />
      </div>
    );
  }

  if (!me?.authenticated) {
    // A half-finished sign-in (password done) resumes at the code step.
    const step = me?.stage === "password" ? (me.totp_enabled ? "totp" : "totp_setup") : "password";
    return <LoginPage key={step} initialStep={step} />;
  }

  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route index element={<OverviewPage />} />
        <Route path="analysis" element={<AnalysisPage />} />
        <Route path="mail" element={<MailPage />} />
        <Route path="mail/:id" element={<MailMessagePage />} />
        <Route path="rules" element={<RulesPage />} />
        <Route path="rules/new" element={<RuleEditorPage />} />
        <Route path="rules/:id" element={<RuleEditorPage />} />
        <Route path="archive" element={<ArchivePage />} />
        <Route path="archive/new" element={<ArchiveNewPage />} />
        <Route path="archive/:id" element={<ArchiveMessagePage />} />
        <Route path="stats" element={<StatsPage />} />
        <Route path="activity" element={<ActivityPage />} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
