"use client";

import { RequirePermission } from "@/components/access/RequirePermission";
import { ComingSoon } from "@/components/access/ComingSoon";

export default function AdminPage() {
  return (
    <RequirePermission permission="users.manage">
      <ComingSoon
        title="Admin"
        detail="Users, roles, teams and the audit log. Built in the admin console PR (#8)."
      />
    </RequirePermission>
  );
}
