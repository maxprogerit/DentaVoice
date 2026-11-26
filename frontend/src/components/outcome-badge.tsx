"use client";

import { useTranslations } from "next-intl";

import { Badge } from "@/components/ui/badge";
import type { Outcome } from "@/lib/api";

// Outcome is identity, not status: text label always present, color only supports it.
const VARIANT: Record<Outcome, "default" | "secondary" | "outline" | "destructive"> = {
  booked: "default",
  rescheduled: "secondary",
  cancelled: "outline",
  transferred: "destructive",
  no_action: "outline",
};

export function OutcomeBadge({ outcome }: { outcome: Outcome | null }) {
  const t = useTranslations("Outcome");
  if (!outcome) return <Badge variant="secondary">{t("in_progress")}</Badge>;
  return <Badge variant={VARIANT[outcome]}>{t(outcome)}</Badge>;
}
