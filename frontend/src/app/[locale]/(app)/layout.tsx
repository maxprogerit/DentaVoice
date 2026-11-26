"use client";

import { Suspense } from "react";

import { AppShell } from "@/components/app-shell";
import { MeContext } from "@/components/me-context";

// Cache Components: the shell reads the URL (usePathname) and the session, which only exist at
// request time, so it streams in under Suspense instead of blocking prerendering.
export default function AppLayout({ children }: { children: React.ReactNode }) {
  return (
    <Suspense fallback={<div className="flex-1" />}>
      <AppShell>{(me) => <MeContext.Provider value={me}>{children}</MeContext.Provider>}</AppShell>
    </Suspense>
  );
}
