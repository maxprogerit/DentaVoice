"use client";

import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export function SystemStatus() {
  const t = useTranslations("Home");
  const { data, isPending, isError } = useQuery({
    queryKey: ["readyz"],
    queryFn: async () => {
      const res = await fetch("/readyz");
      if (!res.ok) throw new Error(`readyz ${res.status}`);
      return (await res.json()) as { status: string; database: string | null };
    },
    refetchInterval: 15_000,
  });

  const state = isPending ? "checking" : isError ? "down" : "ok";
  const dbState = isPending ? "checking" : data?.database === "ok" ? "ok" : "down";

  return (
    <Card className="w-full max-w-sm">
      <CardHeader>
        <CardTitle>{t("systemStatus")}</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <StatusRow label={t("backend")} state={state} text={t(state)} />
        <StatusRow label={t("database")} state={dbState} text={t(dbState)} />
      </CardContent>
    </Card>
  );
}

function StatusRow({
  label,
  state,
  text,
}: {
  label: string;
  state: "checking" | "ok" | "down";
  text: string;
}) {
  const variant = state === "ok" ? "default" : state === "down" ? "destructive" : "secondary";
  return (
    <div className="flex items-center justify-between" data-testid={`status-${label}`}>
      <span className="text-sm">{label}</span>
      <Badge variant={variant}>{text}</Badge>
    </div>
  );
}
