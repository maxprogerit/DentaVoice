"use client";

import { ShieldAlert } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import { useCurrentUser } from "@/components/me-context";
import { NativeSelect } from "@/components/native-select";
import { OutcomeBadge } from "@/components/outcome-badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useRouter } from "@/i18n/navigation";
import { api, type CallItem } from "@/lib/api";
import { fmtDateTime, fmtDuration, fmtMoney, fmtMs } from "@/lib/format";
import { useCalls, type CallFilters } from "@/lib/queries";

const PAGE_SIZE = 25;

export default function CallsPage() {
  const t = useTranslations("Calls");
  const tc = useTranslations("Common");
  const to = useTranslations("Outcome");
  const tl = useTranslations("Languages");
  const tch = useTranslations("Channel");
  const locale = useLocale();
  const me = useCurrentUser();
  const router = useRouter();

  // Filters are not PHI, but search terms are: those stay in component state and go in a POST body.
  const [filters, setFilters] = useState<CallFilters>({ page: 1 });
  const [query, setQuery] = useState("");
  const [searchResults, setSearchResults] = useState<CallItem[] | null>(null);
  const { data, isPending, isError } = useCalls(filters);

  const set = (patch: Partial<CallFilters>) =>
    setFilters((f) => ({ ...f, ...patch, page: patch.page ?? 1 }));

  async function runSearch(e: React.FormEvent) {
    e.preventDefault();
    if (query.trim().length < 2) return;
    const rest = { ...filters, page: undefined };
    const res = await api<{ items: CallItem[] }>("/calls/search", {
      method: "POST",
      body: { q: query.trim(), ...rest },
    });
    setSearchResults(res.items);
  }

  const items = searchResults ?? data?.items ?? [];
  const pages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;
  const opt = (values: string[], tr: (v: string) => string) => [
    { value: "", label: tc("all") },
    ...values.map((v) => ({ value: v, label: tr(v) })),
  ];

  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-2xl font-semibold">{t("title")}</h1>
      <Card size="sm">
        <CardContent className="flex flex-wrap items-end gap-3">
          <div className="flex flex-col gap-1">
            <Label htmlFor="f-outcome">{t("outcome")}</Label>
            <NativeSelect
              id="f-outcome"
              value={filters.outcome ?? ""}
              onChange={(v) => set({ outcome: v || undefined })}
              options={opt(
                ["booked", "rescheduled", "cancelled", "transferred", "no_action"],
                (v) => to(v),
              )}
            />
          </div>
          <div className="flex flex-col gap-1">
            <Label htmlFor="f-language">{t("language")}</Label>
            <NativeSelect
              id="f-language"
              value={filters.language ?? ""}
              onChange={(v) => set({ language: v || undefined })}
              options={opt(["en", "es", "ru"], (v) => tl(v))}
            />
          </div>
          <div className="flex flex-col gap-1">
            <Label htmlFor="f-channel">{t("channel")}</Label>
            <NativeSelect
              id="f-channel"
              value={filters.channel ?? ""}
              onChange={(v) => set({ channel: v || undefined })}
              options={opt(["phone", "web", "simulator"], (v) => tch(v))}
            />
          </div>
          <div className="flex flex-col gap-1">
            <Label htmlFor="f-from">{t("from")}</Label>
            <Input
              id="f-from"
              type="date"
              className="h-8"
              value={filters.date_from?.slice(0, 10) ?? ""}
              onChange={(e) =>
                set({
                  date_from: e.target.value ? new Date(e.target.value).toISOString() : undefined,
                })
              }
            />
          </div>
          <div className="flex flex-col gap-1">
            <Label htmlFor="f-to">{t("to")}</Label>
            <Input
              id="f-to"
              type="date"
              className="h-8"
              value={filters.date_to?.slice(0, 10) ?? ""}
              onChange={(e) =>
                set({
                  date_to: e.target.value
                    ? new Date(e.target.value + "T23:59:59").toISOString()
                    : undefined,
                })
              }
            />
          </div>
          <form onSubmit={runSearch} className="ml-auto flex items-end gap-2">
            <div className="flex flex-col gap-1">
              <Label htmlFor="f-q">{t("search")}</Label>
              <Input
                id="f-q"
                className="h-8 w-64"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                autoComplete="off"
              />
            </div>
            <Button type="submit" size="sm">
              {t("searchButton")}
            </Button>
            {searchResults && (
              <Button
                type="button"
                size="sm"
                variant="ghost"
                onClick={() => {
                  setSearchResults(null);
                  setQuery("");
                }}
              >
                {t("clearSearch")}
              </Button>
            )}
          </form>
        </CardContent>
      </Card>
      {searchResults && <p className="text-muted-foreground text-xs">{t("searchNote")}</p>}
      {isPending && <p className="text-muted-foreground text-sm">{tc("loading")}</p>}
      {isError && <p className="text-destructive text-sm">{tc("error")}</p>}

      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>{t("when")}</TableHead>
            <TableHead>{t("outcome")}</TableHead>
            <TableHead>{t("caller")}</TableHead>
            <TableHead className="w-2/5">{t("summary")}</TableHead>
            <TableHead>{t("language")}</TableHead>
            <TableHead className="text-right">{t("duration")}</TableHead>
            <TableHead className="text-right">{t("latency")}</TableHead>
            <TableHead className="text-right">{t("cost")}</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {items.map((c) => (
            <TableRow
              key={c.id}
              className="cursor-pointer"
              onClick={() => router.push(`/calls/${c.id}`)}
            >
              <TableCell className="whitespace-nowrap">
                <div>{fmtDateTime(c.started_at, locale, me.clinic.timezone)}</div>
                <div className="text-muted-foreground text-xs">{tch(c.channel)}</div>
              </TableCell>
              <TableCell>
                <div className="flex items-center gap-1">
                  <OutcomeBadge outcome={c.outcome} />
                  {c.forced_transfer && (
                    <ShieldAlert
                      className="text-muted-foreground size-4"
                      aria-label={t("forced")}
                    />
                  )}
                </div>
              </TableCell>
              <TableCell className="whitespace-nowrap">
                <div>{c.patient_name ?? "–"}</div>
                <div className="text-muted-foreground text-xs tabular-nums">{c.caller}</div>
              </TableCell>
              <TableCell className="max-w-md truncate" title={c.summary ?? ""}>
                {c.summary ?? "–"}
              </TableCell>
              <TableCell>{c.language.toUpperCase()}</TableCell>
              <TableCell className="text-right tabular-nums">
                {fmtDuration(c.duration_seconds)}
              </TableCell>
              <TableCell className="text-right tabular-nums">{fmtMs(c.latency_p50_ms)}</TableCell>
              <TableCell className="text-right tabular-nums">{fmtMoney(c.cost_usd)}</TableCell>
            </TableRow>
          ))}
          {!isPending && items.length === 0 && (
            <TableRow>
              <TableCell colSpan={8} className="text-muted-foreground text-center">
                {t("empty")}
              </TableCell>
            </TableRow>
          )}
        </TableBody>
      </Table>
      {!searchResults && data && pages > 1 && (
        <div className="flex items-center justify-end gap-2 text-sm">
          <Button
            size="sm"
            variant="outline"
            disabled={(filters.page ?? 1) <= 1}
            onClick={() => set({ page: (filters.page ?? 1) - 1 })}
          >
            {tc("previous")}
          </Button>
          <span>{tc("page", { page: filters.page ?? 1, pages })}</span>
          <Button
            size="sm"
            variant="outline"
            disabled={(filters.page ?? 1) >= pages}
            onClick={() => set({ page: (filters.page ?? 1) + 1 })}
          >
            {tc("next")}
          </Button>
        </div>
      )}
    </div>
  );
}
