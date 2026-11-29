"use client";

import { useParams } from "next/navigation";

import { useMe } from "@/hooks/useMe";
import { hasPermission } from "@/lib/access";
import { PageSkeleton } from "@/components/access/RequirePermission";
import { AccessCheckFailed, Forbidden } from "@/components/access/Forbidden";
import { ComingSoon } from "@/components/access/ComingSoon";

/** A team's dashboard: its members, plus the CIO read-only. */
export default function GroupPage() {
  const { slug } = useParams<{ slug: string }>();
  const { me, isLoading, error } = useMe();

  if (isLoading) return <PageSkeleton />;
  if (error || !me) return <AccessCheckFailed />;

  const group = me.groups.find((g) => g.slug === slug);
  if (!group && !hasPermission(me, "groups.read_all")) return <Forbidden />;

  return (
    <ComingSoon
      title={group ? `${group.name} dashboard` : `Team ${slug}`}
      detail={
        group
          ? "The team's watchlist, earnings, sentiment and news. Built in the group dashboard PR (#11)."
          : "Read-only View-as for this team. Built in the CIO overview PR (#10)."
      }
    />
  );
}
