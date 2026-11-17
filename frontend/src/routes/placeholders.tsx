import { Activity, Archive, ChartColumn, Workflow } from "lucide-react";

import { ComingSoon } from "@/components/empty-state";

export function AnalysisPage() {
  return (
    <ComingSoon icon={ChartColumn} title="Analysis" phase="Phase 2">
      <p>
        Your top senders and domains with the space they use and when you last opened one; mailbox
        size by year and by category; the largest emails and attachments; senders you never open
        that offer an unsubscribe link.
      </p>
      <p>Every list has one-click actions: make a rule, bin everything from a sender, archive.</p>
    </ComingSoon>
  );
}

export function RulesPage() {
  return (
    <ComingSoon icon={Workflow} title="Rules" phase="Phase 3">
      <p>
        Rules made of conditions (sender, subject or body words, Gmail category or label, age, size,
        attachments, or a raw Gmail search such as <code>from:seek.com.au older_than:14d</code>),
        with optional categories from a local AI model on your PC.
      </p>
      <p>
        Actions: move to the Bin, archive to the server, label. Each new rule shows a preview first;
        once approved it runs on its schedule, and every run is logged.
      </p>
    </ComingSoon>
  );
}

export function ArchivePage() {
  return (
    <ComingSoon icon={Archive} title="Archive" phase="Phase 4">
      <p>
        Selected emails saved on the server as the original .eml with their attachments, checked,
        then (if you choose) moved to Gmail&apos;s Bin or labelled.
      </p>
      <p>
        Browse by date, sender and label, search sender and subject, download any email or
        attachment.
      </p>
    </ComingSoon>
  );
}

export function ActivityPage() {
  return (
    <ComingSoon icon={Activity} title="Activity" phase="Phase 3">
      <p>
        Everything the app did, newest first: rule runs and what they touched, archives, deletions,
        sign-ins and security changes, with the space each run freed.
      </p>
    </ComingSoon>
  );
}
