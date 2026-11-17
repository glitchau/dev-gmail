import { Archive } from "lucide-react";

import { ComingSoon } from "@/components/empty-state";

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
