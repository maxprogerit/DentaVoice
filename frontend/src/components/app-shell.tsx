"use client";

import { useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  BotMessageSquare,
  LayoutDashboard,
  LogOut,
  PhoneCall,
  PhoneForwarded,
  Settings,
  Users,
} from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect } from "react";

import { NativeSelect } from "@/components/native-select";
import { Button } from "@/components/ui/button";
import { Link, usePathname, useRouter } from "@/i18n/navigation";
import { routing } from "@/i18n/routing";
import { api, ApiError, type Me } from "@/lib/api";
import { useMe } from "@/lib/queries";
import { cn } from "@/lib/utils";

const NAV = [
  { href: "/overview", key: "overview", icon: LayoutDashboard, admin: false },
  { href: "/calls", key: "calls", icon: PhoneCall, admin: false },
  { href: "/callbacks", key: "callbacks", icon: PhoneForwarded, admin: false },
  { href: "/test-agent", key: "testAgent", icon: BotMessageSquare, admin: true },
  { href: "/settings", key: "settings", icon: Settings, admin: false },
  { href: "/users", key: "users", icon: Users, admin: true },
] as const;

export function AppShell({ children }: { children: (me: Me) => React.ReactNode }) {
  const t = useTranslations("Nav");
  const tc = useTranslations("Common");
  const { data: me, error, isPending } = useMe();
  const router = useRouter();
  const pathname = usePathname();
  const locale = useLocale();
  const qc = useQueryClient();

  useEffect(() => {
    if (error instanceof ApiError && error.status === 401) router.replace("/login");
  }, [error, router]);

  if (isPending || !me) {
    return (
      <div className="text-muted-foreground flex flex-1 items-center justify-center text-sm">
        {tc("loading")}
      </div>
    );
  }

  async function signOut() {
    await api("/auth/logout", { method: "POST" });
    qc.clear();
    router.replace("/login");
  }

  return (
    <div className="flex min-h-screen flex-1">
      <aside className="bg-muted/30 flex w-60 shrink-0 flex-col border-r p-4">
        <div className="mb-6 flex items-center gap-2 px-2">
          <Activity className="text-primary size-5" aria-hidden />
          <div>
            <div className="text-sm font-semibold">DentaVoice</div>
            <div className="text-muted-foreground text-xs">{me.clinic.name}</div>
          </div>
        </div>
        <nav className="flex flex-col gap-1" aria-label="Main">
          {NAV.filter((n) => !n.admin || me.role === "admin").map((n) => {
            const active = pathname.startsWith(n.href);
            return (
              <Link
                key={n.href}
                href={n.href}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "hover:bg-muted flex items-center gap-2 rounded-md px-2 py-1.5 text-sm",
                  active && "bg-muted font-medium",
                )}
              >
                <n.icon className="size-4" aria-hidden />
                {t(n.key)}
              </Link>
            );
          })}
        </nav>
        <div className="mt-auto flex flex-col gap-3 border-t pt-4">
          <div className="text-muted-foreground px-2 text-xs">
            {me.full_name || me.email}
            <br />
            {t(`roles.${me.role}`)}
          </div>
          <NativeSelect
            aria-label={t("language")}
            value={locale}
            onChange={(next) => router.replace(pathname, { locale: next })}
            options={routing.locales.map((l) => ({ value: l, label: l.toUpperCase() }))}
          />
          <Button variant="ghost" size="sm" className="justify-start" onClick={signOut}>
            <LogOut className="size-4" aria-hidden />
            {t("signOut")}
          </Button>
        </div>
      </aside>
      <main className="flex-1 overflow-x-auto p-6">{children(me)}</main>
    </div>
  );
}
