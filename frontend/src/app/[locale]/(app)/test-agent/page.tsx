"use client";

import { useQueryClient } from "@tanstack/react-query";
import { Mic, PhoneOff, ShieldAlert, Wrench } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";

import { useCurrentUser } from "@/components/me-context";
import { NativeSelect } from "@/components/native-select";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Link } from "@/i18n/navigation";
import { api, ApiError, type Turn } from "@/lib/api";
import { fmtMs } from "@/lib/format";
import { cn } from "@/lib/utils";

type Line =
  | { kind: "agent" | "user"; text: string; latency?: number }
  | { kind: "tool"; name: string; ok: boolean; forced?: boolean }
  | { kind: "note"; text: string };

export default function TestAgentPage() {
  const t = useTranslations("TestAgent");
  const tl = useTranslations("Languages");
  const me = useCurrentUser();
  const qc = useQueryClient();
  const [language, setLanguage] = useState(me.clinic.default_language);
  const [callId, setCallId] = useState<string | null>(null);
  const [ended, setEnded] = useState(false);
  const [lines, setLines] = useState<Line[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [lines]);

  async function start() {
    const res = await api<{ call_id: string; greeting: string }>("/agent/sessions", {
      method: "POST",
      body: { language },
    });
    setCallId(res.call_id);
    setEnded(false);
    setLines([{ kind: "agent", text: res.greeting }]);
  }

  async function send(e: React.FormEvent) {
    e.preventDefault();
    if (!callId || !input.trim() || busy) return;
    const text = input.trim();
    setInput("");
    setBusy(true);
    setLines((l) => [...l, { kind: "user", text }]);
    try {
      const turn = await api<Turn>(`/agent/sessions/${callId}/messages`, {
        method: "POST",
        body: { text },
      });
      const next: Line[] = turn.tool_calls.map((tc) => ({
        kind: "tool" as const,
        name: tc.name,
        ok: tc.ok,
        forced: tc.forced,
      }));
      if (turn.forced_by_rule)
        next.push({ kind: "note", text: t("forcedBy", { rule: turn.forced_by_rule }) });
      if (turn.error) next.push({ kind: "note", text: t("llmError", { error: turn.error }) });
      next.push({ kind: "agent", text: turn.reply, latency: turn.latency_ms });
      setLines((l) => [...l, ...next]);
      if (turn.ended) finish();
    } finally {
      setBusy(false);
    }
  }

  function finish() {
    setEnded(true);
    void qc.invalidateQueries({ queryKey: ["calls"] });
  }

  async function end() {
    if (callId) await api(`/agent/sessions/${callId}/end`, { method: "POST" });
    finish();
  }

  return (
    <div className="flex max-w-4xl flex-col gap-4">
      <div>
        <h1 className="text-2xl font-semibold">{t("title")}</h1>
        <p className="text-muted-foreground text-sm">{t("subtitle")}</p>
      </div>
      <Card>
        <CardContent className="flex flex-col gap-3">
          <div className="flex items-center gap-2">
            <NativeSelect
              aria-label={t("language")}
              value={language}
              onChange={setLanguage}
              options={["en", "es", "ru"].map((l) => ({ value: l, label: tl(l) }))}
            />
            <Button onClick={start} variant={callId && !ended ? "outline" : "default"}>
              {t("start")}
            </Button>
            {callId && !ended && (
              <Button variant="ghost" onClick={end}>
                {t("end")}
              </Button>
            )}
          </div>
          <div
            className="bg-muted/20 flex min-h-72 flex-col gap-2 rounded-lg border p-3"
            aria-live="polite"
          >
            {lines.map((line, i) => {
              if (line.kind === "tool")
                return (
                  <div key={i} className="text-muted-foreground flex items-center gap-1 text-xs">
                    <Wrench className="size-3" aria-hidden /> <code>{line.name}</code>{" "}
                    {line.ok ? "✓" : "✗"} {line.forced && "(forced)"}
                  </div>
                );
              if (line.kind === "note")
                return (
                  <div key={i} className="text-muted-foreground flex items-center gap-1 text-xs">
                    <ShieldAlert className="size-3" aria-hidden /> {line.text}
                  </div>
                );
              return (
                <div
                  key={i}
                  className={cn("flex flex-col gap-0.5", line.kind === "user" && "items-end")}
                >
                  <span
                    className={cn(
                      "max-w-[80%] rounded-lg px-3 py-2 text-sm",
                      line.kind === "user" ? "bg-primary text-primary-foreground" : "bg-background",
                    )}
                  >
                    {line.text}
                  </span>
                  {line.latency !== undefined && (
                    <span className="text-muted-foreground text-xs tabular-nums">
                      {fmtMs(line.latency)}
                    </span>
                  )}
                </div>
              );
            })}
            {ended && callId && (
              <p className="text-muted-foreground text-sm">
                {t("ended")}{" "}
                <Link className="underline" href={`/calls/${callId}`}>
                  {t("viewCall")}
                </Link>
              </p>
            )}
            <div ref={endRef} />
          </div>
          <form onSubmit={send} className="flex gap-2">
            <Input
              aria-label={t("placeholder")}
              placeholder={t("placeholder")}
              value={input}
              disabled={!callId || ended || busy}
              onChange={(e) => setInput(e.target.value)}
            />
            <Button type="submit" disabled={!callId || ended || busy}>
              {t("send")}
            </Button>
          </form>
        </CardContent>
      </Card>
      <VoiceCall />
    </div>
  );
}

function VoiceCall() {
  const t = useTranslations("TestAgent");
  const [state, setState] = useState<"idle" | "connecting" | "live">("idle");
  const [error, setError] = useState<string | null>(null);
  const vapiRef = useRef<{ stop: () => Promise<void> } | null>(null);

  async function startCall() {
    setError(null);
    setState("connecting");
    try {
      const cfg = await api<{
        public_key: string;
        assistant_id: string;
        assistant_overrides: Record<string, unknown>;
      }>("/agent/web-call", {
        method: "POST",
      });
      const { default: Vapi } = await import("@vapi-ai/web");
      const vapi = new Vapi(cfg.public_key);
      vapiRef.current = vapi;
      vapi.on("call-start", () => setState("live"));
      vapi.on("call-end", () => setState("idle"));
      vapi.on("error", () => {
        setError("call error");
        setState("idle");
      });
      await vapi.start(cfg.assistant_id, cfg.assistant_overrides);
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 503
          ? t("voiceNotConfigured")
          : String(err instanceof Error ? err.message : err),
      );
      setState("idle");
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("voiceTitle")}</CardTitle>
        <CardDescription>{t("voiceSubtitle")}</CardDescription>
      </CardHeader>
      <CardContent className="flex items-center gap-3">
        {state === "idle" ? (
          <Button onClick={startCall}>
            <Mic aria-hidden /> {t("startCall")}
          </Button>
        ) : (
          <Button variant="destructive" onClick={() => vapiRef.current?.stop()}>
            <PhoneOff aria-hidden /> {t("stopCall")}
          </Button>
        )}
        {state !== "idle" && (
          <span className="text-muted-foreground text-sm">
            {state === "live" ? t("inCall") : t("connecting")}
          </span>
        )}
        {error && <span className="text-destructive text-sm">{error}</span>}
      </CardContent>
    </Card>
  );
}
