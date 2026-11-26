"use client";

import { ArrowLeft, ShieldAlert, Wrench } from "lucide-react";
import { useParams } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";

import { useCurrentUser } from "@/components/me-context";
import { OutcomeBadge } from "@/components/outcome-badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Link } from "@/i18n/navigation";
import { fmtDateTime, fmtDuration, fmtMoney, fmtMs } from "@/lib/format";
import { useCall } from "@/lib/queries";
import { cn } from "@/lib/utils";

function Row({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="flex justify-between gap-4 py-1 text-sm">
      <span className="text-muted-foreground">{label}</span>
      <span className="text-right tabular-nums">{value}</span>
    </div>
  );
}

export default function CallDetailPage() {
  const { id } = useParams<{ id: string }>();
  const t = useTranslations("CallDetail");
  const tc = useTranslations("Common");
  const tr = useTranslations("Reasons");
  const tch = useTranslations("Channel");
  const locale = useLocale();
  const me = useCurrentUser();
  const { data: call, isPending, isError } = useCall(id);

  if (isPending) return <p className="text-muted-foreground text-sm">{tc("loading")}</p>;
  if (isError || !call) return <p className="text-destructive text-sm">{tc("error")}</p>;

  const lb = call.latency_breakdown ?? {};
  const voice = lb.kind === "voice_turn";
  const tz = me.clinic.timezone;

  return (
    <div className="flex flex-col gap-4">
      <Link
        href="/calls"
        className="text-muted-foreground flex items-center gap-1 text-sm hover:underline"
      >
        <ArrowLeft className="size-4" aria-hidden /> {t("back")}
      </Link>
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-2xl font-semibold">{call.patient_name ?? call.caller ?? "–"}</h1>
        <OutcomeBadge outcome={call.outcome} />
        <span className="text-muted-foreground text-sm">
          {fmtDateTime(call.started_at, locale, tz)} · {tch(call.channel)} ·{" "}
          {call.language.toUpperCase()}
        </span>
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <div className="flex flex-col gap-4 lg:col-span-2">
          <Card>
            <CardHeader>
              <CardTitle>{t("summary")}</CardTitle>
            </CardHeader>
            <CardContent className="flex flex-col gap-2 text-sm">
              <p>{call.summary ?? "–"}</p>
              {call.forced_transfer && (
                <p className="text-muted-foreground flex items-center gap-1">
                  <ShieldAlert className="size-4" aria-hidden /> {t("forced")}
                </p>
              )}
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>{t("transcript")}</CardTitle>
            </CardHeader>
            <CardContent>
              <ol className="flex flex-col gap-3">
                {call.transcript.map((e, i) =>
                  e.role === "tool" ? (
                    <li key={i} className="text-muted-foreground flex items-center gap-2 text-xs">
                      <Wrench className="size-3" aria-hidden />
                      {t("tool")}: <code>{e.name}</code>
                      {e.ok === false && (
                        <span className="text-destructive">({t("toolFailed")})</span>
                      )}
                    </li>
                  ) : (
                    <li
                      key={i}
                      className={cn("flex flex-col gap-0.5", e.role === "user" && "items-end")}
                    >
                      <span className="text-muted-foreground text-xs">
                        {e.role === "user" ? t("caller") : t("agent")} · {e.t.toFixed(1)}s
                      </span>
                      <span
                        className={cn(
                          "max-w-[80%] rounded-lg px-3 py-2 text-sm",
                          e.role === "user" ? "bg-primary text-primary-foreground" : "bg-muted",
                        )}
                      >
                        {e.text}
                      </span>
                    </li>
                  ),
                )}
              </ol>
              <p className="text-muted-foreground mt-4 text-xs">{t("audited")}</p>
            </CardContent>
          </Card>
        </div>
        <div className="flex flex-col gap-4">
          <Card>
            <CardHeader>
              <CardTitle>{t("appointment")}</CardTitle>
            </CardHeader>
            <CardContent>
              {call.appointment ? (
                <>
                  <Row label={t("service")} value={call.appointment.service_code} />
                  <Row label={t("start")} value={fmtDateTime(call.appointment.start, locale, tz)} />
                  <Row label={t("practitioner")} value={call.appointment.practitioner ?? "–"} />
                  <Row label={t("status")} value={call.appointment.status} />
                  <Row label={t("calendar")} value={call.appointment.calendar} />
                </>
              ) : (
                <p className="text-muted-foreground text-sm">{t("noAppointment")}</p>
              )}
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>{t("metrics")}</CardTitle>
            </CardHeader>
            <CardContent>
              <Row label={t("duration")} value={fmtDuration(call.duration_seconds)} />
              <Row label={t("turns")} value={call.turn_count} />
              <Row label={t("latencyP50")} value={fmtMs(call.latency_p50_ms)} />
              <Row label={t("latencyP95")} value={fmtMs(call.latency_p95_ms)} />
              {voice && typeof lb.modelLatencyAverage === "number" && (
                <Row label={t("modelAvg")} value={fmtMs(lb.modelLatencyAverage)} />
              )}
              {voice && typeof lb.voiceLatencyAverage === "number" && (
                <Row label={t("voiceAvg")} value={fmtMs(lb.voiceLatencyAverage)} />
              )}
              {voice && typeof lb.transcriberLatencyAverage === "number" && (
                <Row label={t("transcriberAvg")} value={fmtMs(lb.transcriberLatencyAverage)} />
              )}
              <Row label={t("cost")} value={fmtMoney(call.cost_usd, 4)} />
              {call.transfer_reason && (
                <Row
                  label={t("transferReason")}
                  value={
                    tr.has(call.transfer_reason) ? tr(call.transfer_reason) : call.transfer_reason
                  }
                />
              )}
              <Row label={t("endedReason")} value={call.ended_reason ?? "–"} />
              <Row label={t("agentVersion")} value={call.agent_version} />
              <p className="text-muted-foreground mt-2 text-xs">
                {voice ? t("latencyKindVoice") : t("latencyKindText")}
              </p>
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
