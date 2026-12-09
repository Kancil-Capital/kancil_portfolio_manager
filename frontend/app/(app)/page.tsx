"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";

import { useMe } from "@/hooks/useMe";
import { landingPath } from "@/lib/access";
import { PageSkeleton } from "@/components/access/RequirePermission";
import { AccessCheckFailed } from "@/components/access/Forbidden";

/** "/" sends each user to their own home page (see landingPath). */
export default function LandingPage() {
  const router = useRouter();
  const { me, error } = useMe();

  useEffect(() => {
    if (me) router.replace(landingPath(me));
  }, [me, router]);

  if (error) return <AccessCheckFailed />;
  return <PageSkeleton />;
}
