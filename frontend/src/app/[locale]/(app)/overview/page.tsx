"use client";

import { useTranslations } from "next-intl";
import { useState } from "react";
import { Bar, BarChart, CartesianGrid, XAxis, YAxis } from "recharts";

import { NativeSelect } from "@/components/native-select";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  ChartContainer,
  ChartLegend,
  ChartLegendContent,
  ChartTooltip,
  ChartTooltipContent,
  type ChartConfig,
} from "@/components/ui/chart";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { fmtDuration, fmtMoney, fmtMs, fmtPct } from "@/lib/format";
import { useOverview } from "@/lib/queries";

// Categorical slots 1-3 of the dataviz reference palette, validated light + dark
// (validate_palette.js: all checks pass; light slot 3 is under 3:1 so a table view is provided).
const SERIES = {
  booked: { light: "#2a78d6", dark: "#3987e5" },
  transferred: { light: "#eb6834", dark: "#d95926" },
  other: { light: "#1baf7a", dark: "#199e70" },
};

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <Card size="sm">
      <CardHeader>
        <CardDescription>{label}</CardDescription>
        <div className="text-2xl font-semibold tabular-nums">{value}</div>
      </CardHeader>
      {hint && <CardContent className="text-muted-foreground text-xs">{hint}</CardContent>}
    </Card>
  );
}

export default function OverviewPage() {
  const t = useTranslations("Overview");
  const tc = useTranslations("Common");
  const to = useTranslations("Outcome");
  const tl = useTranslations("Languages");
  const [days, setDays] = useState(30);
  const [asTable, setAsTable] = useState(false);
  const { data, isPending, isError } = useOverview(days);

  const config = {
    booked: { label: to("booked"), theme: SERIES.booked },
    transferred: { label: to("transferred"), theme: SERIES.transferred },
    other: { label: t("other"), theme: SERIES.other },
  } satisfies ChartConfig;

  const rows = (data?.per_day ?? []).map((d) => ({
    date: d.date,
    label: d.date.slice(5),
    booked: d.booked,
    transferred: d.transferred,
    other: d.total - d.booked - d.transferred,
    total: d.total,
  }));

  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-center justify-between gap-4">
        <h1 className="text-2xl font-semibold">{t("title")}</h1>
        <NativeSelect
          aria-label={t("range", { days })}
          value={String(days)}
          onChange={(v) => setDays(Number(v))}
          options={[7, 30, 90].map((d) => ({ value: String(d), label: t("range", { days: d }) }))}
        />
      </div>
      {isPending && <p className="text-muted-foreground text-sm">{tc("loading")}</p>}
      {isError && <p className="text-destructive text-sm">{tc("error")}</p>}
      {data && (
        <>
          <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-7">
            <Stat label={t("totalCalls")} value={String(data.total_calls)} />
            <Stat label={t("bookingRate")} value={fmtPct(data.booking_rate)} />
            <Stat label={t("transferRate")} value={fmtPct(data.transfer_rate)} />
            <Stat label={t("avgDuration")} value={fmtDuration(data.avg_duration_seconds)} />
            <Stat label={t("avgCost")} value={fmtMoney(data.avg_cost_usd)} />
            <Stat label={t("latency")} value={fmtMs(data.latency_p50_ms)} hint={t("latencyHint")} />
            <Stat label={t("openCallbacks")} value={String(data.open_callbacks)} />
          </div>

          <Card>
            <CardHeader className="flex flex-row items-start justify-between">
              <div>
                <CardTitle>{t("callsPerDay")}</CardTitle>
                <CardDescription>{t("callsPerDayHint")}</CardDescription>
              </div>
              <Button variant="outline" size="sm" onClick={() => setAsTable((v) => !v)}>
                {asTable ? t("showChart") : t("showTable")}
              </Button>
            </CardHeader>
            <CardContent>
              {data.total_calls === 0 ? (
                <p className="text-muted-foreground text-sm">{t("empty")}</p>
              ) : asTable ? (
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>{t("date")}</TableHead>
                      <TableHead className="text-right">{to("booked")}</TableHead>
                      <TableHead className="text-right">{to("transferred")}</TableHead>
                      <TableHead className="text-right">{t("other")}</TableHead>
                      <TableHead className="text-right">{t("total")}</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {rows.map((r) => (
                      <TableRow key={r.date}>
                        <TableCell>{r.date}</TableCell>
                        <TableCell className="text-right tabular-nums">{r.booked}</TableCell>
                        <TableCell className="text-right tabular-nums">{r.transferred}</TableCell>
                        <TableCell className="text-right tabular-nums">{r.other}</TableCell>
                        <TableCell className="text-right tabular-nums">{r.total}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              ) : (
                <ChartContainer config={config} className="h-72 w-full">
                  <BarChart data={rows} barCategoryGap={4}>
                    <CartesianGrid vertical={false} strokeOpacity={0.4} />
                    <XAxis
                      dataKey="label"
                      tickLine={false}
                      axisLine={false}
                      interval="preserveStartEnd"
                      minTickGap={16}
                    />
                    <YAxis allowDecimals={false} tickLine={false} axisLine={false} width={28} />
                    <ChartTooltip
                      cursor={{ fillOpacity: 0.08 }}
                      content={<ChartTooltipContent />}
                    />
                    <ChartLegend content={<ChartLegendContent />} />
                    {/* 2px surface gaps between stacked segments; rounded data-end on the top segment */}
                    <Bar
                      dataKey="booked"
                      stackId="a"
                      fill="var(--color-booked)"
                      stroke="var(--background)"
                      strokeWidth={2}
                    />
                    <Bar
                      dataKey="transferred"
                      stackId="a"
                      fill="var(--color-transferred)"
                      stroke="var(--background)"
                      strokeWidth={2}
                    />
                    <Bar
                      dataKey="other"
                      stackId="a"
                      fill="var(--color-other)"
                      stroke="var(--background)"
                      strokeWidth={2}
                      radius={[4, 4, 0, 0]}
                    />
                  </BarChart>
                </ChartContainer>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>{t("byLanguage")}</CardTitle>
            </CardHeader>
            <CardContent>
              <Table>
                <TableBody>
                  {Object.entries(data.languages)
                    .sort((a, b) => b[1] - a[1])
                    .map(([lang, n]) => (
                      <TableRow key={lang}>
                        <TableCell>{tl.has(lang) ? tl(lang) : lang}</TableCell>
                        <TableCell className="text-right tabular-nums">{n}</TableCell>
                        <TableCell className="w-1/2">
                          <div className="bg-muted h-2 rounded-full" aria-hidden>
                            <div
                              className="bg-primary/70 h-2 rounded-full"
                              style={{ width: `${(n / data.total_calls) * 100}%` }}
                            />
                          </div>
                        </TableCell>
                      </TableRow>
                    ))}
                </TableBody>
              </Table>
            </CardContent>
          </Card>
        </>
      )}
    </div>
  );
}
