"use client";

import { useQueryClient } from "@tanstack/react-query";
import { AlertTriangle } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import { useCurrentUser } from "@/components/me-context";
import { NativeSelect } from "@/components/native-select";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Link } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";
import { useCallbacks } from "@/lib/queries";

export default function CallbacksPage() {
  const t = useTranslations("Callbacks");
  const tr = useTranslations("Reasons");
  const tc = useTranslations("Common");
  const locale = useLocale();
  const me = useCurrentUser();
  const qc = useQueryClient();
  const [status, setStatus] = useState("open");
  const { data, isPending } = useCallbacks(status);

  async function resolve(id: string) {
    await api(`/callbacks/${id}/resolve`, { method: "POST" });
    await qc.invalidateQueries({ queryKey: ["callbacks"] });
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold">{t("title")}</h1>
          <p className="text-muted-foreground text-sm">{t("subtitle")}</p>
        </div>
        <NativeSelect
          aria-label={t("title")}
          value={status}
          onChange={setStatus}
          options={[
            { value: "open", label: t("open") },
            { value: "done", label: t("done") },
            { value: "all", label: tc("all") },
          ]}
        />
      </div>
      {isPending && <p className="text-muted-foreground text-sm">{tc("loading")}</p>}
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead />
            <TableHead>{t("title")}</TableHead>
            <TableHead />
            <TableHead />
          </TableRow>
        </TableHeader>
        <TableBody>
          {data?.items.map((cb) => (
            <TableRow key={cb.id}>
              <TableCell className="w-24">
                {cb.urgent && (
                  <Badge variant="destructive">
                    <AlertTriangle aria-hidden /> {t("urgent")}
                  </Badge>
                )}
              </TableCell>
              <TableCell>
                <div className="font-medium">
                  {cb.caller_name || "–"}{" "}
                  <span className="text-muted-foreground tabular-nums">{cb.caller_phone}</span>
                </div>
                <div className="text-muted-foreground text-sm">
                  {tr.has(cb.reason) ? tr(cb.reason) : cb.reason} ·{" "}
                  {fmtDateTime(cb.created_at, locale, me.clinic.timezone)}
                </div>
                {cb.summary && <div className="text-sm">{cb.summary}</div>}
              </TableCell>
              <TableCell>
                {cb.call_id && (
                  <Link className="text-sm underline" href={`/calls/${cb.call_id}`}>
                    {t("viewCall")}
                  </Link>
                )}
              </TableCell>
              <TableCell className="text-right">
                {cb.status === "open" ? (
                  <Button size="sm" variant="outline" onClick={() => resolve(cb.id)}>
                    {t("markDone")}
                  </Button>
                ) : (
                  <Badge variant="outline">{t("done")}</Badge>
                )}
              </TableCell>
            </TableRow>
          ))}
          {data && data.items.length === 0 && (
            <TableRow>
              <TableCell colSpan={4} className="text-muted-foreground text-center">
                {t("empty")}
              </TableCell>
            </TableRow>
          )}
        </TableBody>
      </Table>
    </div>
  );
}
