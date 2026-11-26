"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { useCurrentUser } from "@/components/me-context";
import { NativeSelect } from "@/components/native-select";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { api, ApiError, type ClinicSettings, type Service } from "@/lib/api";
import { useClinic } from "@/lib/queries";

const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"] as const;
type Form = Omit<
  ClinicSettings,
  "practitioners" | "integrations" | "languages" | "id" | "slug" | "scheduling_provider"
>;

function errorText(err: unknown): string {
  if (err instanceof ApiError && Array.isArray(err.detail)) {
    return (err.detail as { loc: string[]; msg: string }[])
      .map((d) => `${d.loc.slice(1).join(".")}: ${d.msg}`)
      .join("; ");
  }
  return err instanceof Error ? err.message : String(err);
}

function toForm(d: ClinicSettings): Form {
  return {
    name: d.name,
    timezone: d.timezone,
    default_language: d.default_language,
    address: d.address,
    public_phone: d.public_phone,
    transfer_number: d.transfer_number,
    emergency_number: d.emergency_number,
    hours: d.hours,
    services: d.services,
    insurance_accepted: d.insurance_accepted,
    agent_overrides: d.agent_overrides,
  };
}

export default function SettingsPage() {
  const tc = useTranslations("Common");
  const { data } = useClinic();
  if (!data) return <p className="text-muted-foreground text-sm">{tc("loading")}</p>;
  return <SettingsForm data={data} />;
}

function SettingsForm({ data }: { data: ClinicSettings }) {
  const t = useTranslations("Settings");
  const tc = useTranslations("Common");
  const tl = useTranslations("Languages");
  const me = useCurrentUser();
  const isAdmin = me.role === "admin";
  const qc = useQueryClient();
  const [form, setForm] = useState<Form>(() => toForm(data));
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (
      typeof window !== "undefined" &&
      new URLSearchParams(window.location.search).get("google") === "connected"
    ) {
      toast.success(t("googleConnected"));
    }
  }, [t]);

  const set = (patch: Partial<Form>) => setForm({ ...form, ...patch });

  async function save() {
    setSaving(true);
    try {
      await api("/clinic", { method: "PUT", body: form });
      await qc.invalidateQueries({ queryKey: ["clinic"] });
      await qc.invalidateQueries({ queryKey: ["me"] });
      toast.success(tc("saved"));
    } catch (err) {
      toast.error(errorText(err));
    } finally {
      setSaving(false);
    }
  }

  async function connectGoogle() {
    try {
      const { url } = await api<{ url: string }>("/integrations/google/start");
      window.location.href = url;
    } catch (err) {
      toast.error(errorText(err));
    }
  }

  async function setProvider(provider: string) {
    try {
      await api("/clinic/scheduling-provider", { method: "PUT", body: { provider } });
      await qc.invalidateQueries({ queryKey: ["clinic"] });
    } catch (err) {
      toast.error(errorText(err));
    }
  }

  async function disconnectGoogle() {
    await api("/integrations/google", { method: "DELETE" });
    await qc.invalidateQueries({ queryKey: ["clinic"] });
  }

  const field = (id: keyof Form, label: string, type = "text") => (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      <Input
        id={id}
        type={type}
        disabled={!isAdmin}
        value={String(form[id] ?? "")}
        onChange={(e) => set({ [id]: e.target.value } as Partial<Form>)}
      />
    </div>
  );
  const updateService = (i: number, patch: Partial<Service>) =>
    set({ services: form.services.map((s, j) => (i === j ? { ...s, ...patch } : s)) });

  return (
    <div className="flex max-w-4xl flex-col gap-4">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-semibold">{t("title")}</h1>
        {isAdmin ? (
          <Button onClick={save} disabled={saving}>
            {tc("save")}
          </Button>
        ) : (
          <p className="text-muted-foreground text-sm">{t("readOnly")}</p>
        )}
      </div>

      <Card>
        <CardHeader>
          <CardTitle>{t("general")}</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-4 md:grid-cols-2">
          {field("name", t("name"))}
          {field("timezone", t("timezone"))}
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="default_language">{t("defaultLanguage")}</Label>
            <NativeSelect
              id="default_language"
              value={form.default_language}
              onChange={(v) => isAdmin && set({ default_language: v })}
              options={data.languages.map((l) => ({ value: l, label: tl(l) }))}
            />
          </div>
          {field("address", t("address"))}
          {field("public_phone", t("publicPhone"), "tel")}
          {field("transfer_number", t("transferNumber"), "tel")}
          {field("emergency_number", t("emergencyNumber"))}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>{t("hours")}</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-2">
          {DAYS.map((d) => {
            const span = form.hours[d]?.[0];
            return (
              <div key={d} className="flex items-center gap-3">
                <span className="w-28 text-sm">{t(`days.${d}`)}</span>
                <Switch
                  aria-label={`${t(`days.${d}`)} ${t("open")}`}
                  disabled={!isAdmin}
                  checked={!!span}
                  onCheckedChange={(on) => {
                    const hours = { ...form.hours };
                    if (on) hours[d] = [["09:00", "17:00"]];
                    else delete hours[d];
                    set({ hours });
                  }}
                />
                {span ? (
                  <>
                    <Input
                      type="time"
                      className="h-8 w-32"
                      disabled={!isAdmin}
                      value={span[0]}
                      aria-label={`${t(`days.${d}`)} ${t("open")}`}
                      onChange={(e) =>
                        set({ hours: { ...form.hours, [d]: [[e.target.value, span[1]]] } })
                      }
                    />
                    <span>–</span>
                    <Input
                      type="time"
                      className="h-8 w-32"
                      disabled={!isAdmin}
                      value={span[1]}
                      aria-label={`${t(`days.${d}`)} ${t("closed")}`}
                      onChange={(e) =>
                        set({ hours: { ...form.hours, [d]: [[span[0], e.target.value]] } })
                      }
                    />
                  </>
                ) : (
                  <span className="text-muted-foreground text-sm">{t("closed")}</span>
                )}
              </div>
            );
          })}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>{t("services")}</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-2">
          <div className="text-muted-foreground grid grid-cols-[10rem_1fr_6rem_auto] gap-2 text-xs">
            <span>{t("code")}</span>
            <span>{t("serviceName")}</span>
            <span>{t("durationMin")}</span>
            <span />
          </div>
          {form.services.map((s, i) => (
            <div key={i} className="grid grid-cols-[10rem_1fr_6rem_auto] gap-2">
              <Input
                className="h-8"
                disabled={!isAdmin}
                aria-label={t("code")}
                value={s.code}
                onChange={(e) => updateService(i, { code: e.target.value })}
              />
              <Input
                className="h-8"
                disabled={!isAdmin}
                aria-label={t("serviceName")}
                value={s.name}
                onChange={(e) => updateService(i, { name: e.target.value })}
              />
              <Input
                className="h-8"
                type="number"
                min={10}
                max={240}
                disabled={!isAdmin}
                aria-label={t("durationMin")}
                value={s.duration_min}
                onChange={(e) => updateService(i, { duration_min: Number(e.target.value) })}
              />
              <Button
                variant="ghost"
                size="sm"
                disabled={!isAdmin || form.services.length <= 1}
                onClick={() => set({ services: form.services.filter((_, j) => j !== i) })}
              >
                {tc("remove")}
              </Button>
            </div>
          ))}
          {isAdmin && (
            <Button
              variant="outline"
              size="sm"
              className="self-start"
              onClick={() =>
                set({
                  services: [
                    ...form.services,
                    { code: "new_service", name: "New service", duration_min: 30 },
                  ],
                })
              }
            >
              {t("addService")}
            </Button>
          )}
        </CardContent>
      </Card>

      <div className="grid gap-4 md:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>{t("insurance")}</CardTitle>
            <CardDescription>{t("insuranceHint")}</CardDescription>
          </CardHeader>
          <CardContent>
            <Textarea
              rows={6}
              disabled={!isAdmin}
              aria-label={t("insurance")}
              value={form.insurance_accepted.join("\n")}
              onChange={(e) =>
                set({
                  insurance_accepted: e.target.value
                    .split("\n")
                    .map((s) => s.trim())
                    .filter(Boolean),
                })
              }
            />
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>{t("overrides")}</CardTitle>
            <CardDescription>{t("overridesHint")}</CardDescription>
          </CardHeader>
          <CardContent>
            <Textarea
              rows={6}
              disabled={!isAdmin}
              aria-label={t("overrides")}
              value={form.agent_overrides.join("\n")}
              onChange={(e) => set({ agent_overrides: e.target.value.split("\n").slice(0, 10) })}
            />
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>{t("calendar")}</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          <div className="flex items-center gap-3">
            <Label htmlFor="provider">{t("provider")}</Label>
            <NativeSelect
              id="provider"
              value={data.scheduling_provider}
              onChange={(v) => isAdmin && setProvider(v)}
              options={(["in_memory", "google", "open_dental"] as const).map((p) => ({
                value: p,
                label: t(`providers.${p}`),
              }))}
            />
          </div>
          {isAdmin && (
            <div className="flex gap-2">
              {data.integrations.google_calendar ? (
                <Button variant="outline" size="sm" onClick={disconnectGoogle}>
                  {t("disconnectGoogle")}
                </Button>
              ) : (
                <Button size="sm" onClick={connectGoogle}>
                  {t("connectGoogle")}
                </Button>
              )}
            </div>
          )}
          {isAdmin && <OpenDentalConnect connected={!!data.integrations.open_dental} />}
          <Practitioners data={data} isAdmin={isAdmin} />
        </CardContent>
      </Card>
    </div>
  );
}

function OpenDentalConnect({ connected }: { connected: boolean }) {
  const t = useTranslations("Settings");
  const qc = useQueryClient();
  const [customerKey, setCustomerKey] = useState("");
  const [opNum, setOpNum] = useState("1");

  async function connect(e: React.FormEvent) {
    e.preventDefault();
    try {
      await api("/integrations/open-dental", {
        method: "PUT",
        body: { customer_key: customerKey, op_num: Number(opNum) },
      });
      setCustomerKey("");
      toast.success(t("openDentalConnected"));
      await qc.invalidateQueries({ queryKey: ["clinic"] });
    } catch (err) {
      toast.error(errorText(err));
    }
  }

  async function disconnect() {
    await api("/integrations/open-dental", { method: "DELETE" });
    await qc.invalidateQueries({ queryKey: ["clinic"] });
  }

  if (connected) {
    return (
      <div className="flex items-center gap-3 text-sm">
        <span>{t("openDentalConnected")}</span>
        <Button variant="outline" size="sm" onClick={disconnect}>
          {t("disconnectGoogle")}
        </Button>
      </div>
    );
  }
  return (
    <form onSubmit={connect} className="flex flex-wrap items-end gap-2">
      <div className="flex flex-col gap-1">
        <Label htmlFor="od-key">{t("openDentalKey")}</Label>
        <Input
          id="od-key"
          type="password"
          autoComplete="off"
          className="h-8 w-64"
          required
          minLength={8}
          value={customerKey}
          onChange={(e) => setCustomerKey(e.target.value)}
        />
      </div>
      <div className="flex flex-col gap-1">
        <Label htmlFor="od-op">{t("openDentalOp")}</Label>
        <Input
          id="od-op"
          type="number"
          min={1}
          className="h-8 w-24"
          value={opNum}
          onChange={(e) => setOpNum(e.target.value)}
        />
      </div>
      <Button type="submit" size="sm">
        {t("connectOpenDental")}
      </Button>
    </form>
  );
}

function Practitioners({ data, isAdmin }: { data: ClinicSettings; isAdmin: boolean }) {
  const t = useTranslations("Settings");
  const qc = useQueryClient();
  const [rows, setRows] = useState(() => data.practitioners);

  async function save(i: number) {
    const p = rows[i];
    try {
      await api(`/clinic/practitioners/${p.id}`, {
        method: "PUT",
        body: {
          name: p.name,
          active: p.active,
          external_provider_id: p.external_provider_id || null,
          external_calendar_id: p.external_calendar_id || null,
        },
      });
      toast.success(t("practitionerSaved"));
      await qc.invalidateQueries({ queryKey: ["clinic"] });
    } catch (err) {
      toast.error(errorText(err));
    }
  }

  const update = (i: number, patch: Partial<ClinicSettings["practitioners"][number]>) =>
    setRows(rows.map((r, j) => (i === j ? { ...r, ...patch } : r)));

  return (
    <div className="flex flex-col gap-2">
      <span className="text-sm font-medium">{t("practitioners")}</span>
      <div className="text-muted-foreground grid grid-cols-[1fr_8rem_14rem_auto] gap-2 text-xs">
        <span>{t("serviceName")}</span>
        <span>{t("provNum")}</span>
        <span>{t("calendarId")}</span>
        <span />
      </div>
      {rows.map((p, i) => (
        <div key={p.id} className="grid grid-cols-[1fr_8rem_14rem_auto] items-center gap-2">
          <Input
            className="h-8"
            aria-label={t("serviceName")}
            disabled={!isAdmin}
            value={p.name}
            onChange={(e) => update(i, { name: e.target.value })}
          />
          <Input
            className="h-8"
            aria-label={t("provNum")}
            inputMode="numeric"
            disabled={!isAdmin}
            value={p.external_provider_id ?? ""}
            onChange={(e) => update(i, { external_provider_id: e.target.value })}
          />
          <Input
            className="h-8"
            aria-label={t("calendarId")}
            disabled={!isAdmin}
            placeholder="primary"
            value={p.external_calendar_id ?? ""}
            onChange={(e) => update(i, { external_calendar_id: e.target.value })}
          />
          {isAdmin && (
            <Button size="sm" variant="outline" onClick={() => save(i)}>
              {t("save")}
            </Button>
          )}
        </div>
      ))}
    </div>
  );
}
