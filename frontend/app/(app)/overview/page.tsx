"use client";

import { RequirePermission } from "@/components/access/RequirePermission";
import { ComingSoon } from "@/components/access/ComingSoon";

export default function OverviewPage() {
  return (
    <RequirePermission permission="dashboard.firm">
      <ComingSoon
        title="Fund overview"
        detail="Team progress, tickers across teams and read-only View-as for every team. Built in the CIO overview PR (#10)."
      />
    </RequirePermission>
  );
}
