"use client";

import { useMe } from "@/hooks/useMe";
import { hasGroupPermission, hasPermission } from "@/lib/access";
import { Skeleton } from "@/components/ui/Skeleton";
import { AccessCheckFailed, Forbidden } from "@/components/access/Forbidden";

type Props = {
  children: React.ReactNode;
  /** A global permission, e.g. "dashboard.firm" */
  permission?: string;
  /** Or a group permission in this group, e.g. "group.read" */
  groupId?: string;
  groupPermission?: string;
  /** Shown while /api/me loads */
  fallback?: React.ReactNode;
};

/**
 * Renders its children only if the user has the permission; otherwise the 403
 * view. UX only: the backend still refuses the requests behind the page.
 */
export function RequirePermission({
  children,
  permission,
  groupId,
  groupPermission,
  fallback = <PageSkeleton />,
}: Props) {
  const { me, isLoading, error } = useMe();

  if (isLoading) return <>{fallback}</>;
  if (error || !me) return <AccessCheckFailed />;

  const allowed =
    (permission === undefined || hasPermission(me, permission)) &&
    (groupPermission === undefined ||
      (groupId !== undefined && hasGroupPermission(me, groupId, groupPermission)));

  return allowed ? <>{children}</> : <Forbidden />;
}

export function PageSkeleton() {
  return (
    <div className="flex flex-col gap-6" aria-busy="true" aria-label="Loading">
      <Skeleton className="h-7 w-64" />
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <Skeleton key={i} className="h-20 w-full" />
        ))}
      </div>
      <Skeleton className="h-64 w-full" />
    </div>
  );
}
