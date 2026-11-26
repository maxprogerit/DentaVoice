// Same-origin API client. /api/* is rewritten to the backend (next.config.ts), so the httpOnly
// session cookie is sent automatically. Every request carries the CSRF header the backend expects.

export class ApiError extends Error {
  constructor(
    public status: number,
    public detail: unknown,
  ) {
    super(typeof detail === "string" ? detail : `HTTP ${status}`);
  }
}

export async function api<T>(
  path: string,
  init: { method?: string; body?: unknown } = {},
): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method: init.method ?? "GET",
    credentials: "same-origin",
    headers: {
      "x-requested-with": "dentavoice",
      ...(init.body !== undefined ? { "content-type": "application/json" } : {}),
    },
    body: init.body !== undefined ? JSON.stringify(init.body) : undefined,
  });
  if (!res.ok) {
    let detail: unknown = res.statusText;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, detail);
  }
  return res.json() as Promise<T>;
}

export type Outcome = "booked" | "rescheduled" | "cancelled" | "transferred" | "no_action";

export type Me = {
  id: string;
  email: string;
  full_name: string;
  role: "admin" | "front_desk";
  clinic: { id: string; name: string; slug: string; timezone: string; default_language: string };
};

export type CallItem = {
  id: string;
  started_at: string;
  channel: "phone" | "web" | "simulator";
  status: string;
  language: string;
  outcome: Outcome | null;
  transfer_reason: string | null;
  forced_transfer: boolean;
  needs_callback: boolean;
  duration_seconds: number | null;
  cost_usd: number | null;
  latency_p50_ms: number | null;
  caller: string;
  patient_name: string | null;
  summary: string | null;
};

export type TranscriptEntry = {
  role: "user" | "assistant" | "tool";
  text?: string;
  name?: string;
  ok?: boolean;
  t: number;
};

export type CallDetail = CallItem & {
  ended_at: string | null;
  ended_reason: string | null;
  agent_version: number;
  turn_count: number;
  latency_p95_ms: number | null;
  latency_breakdown: Record<string, unknown> | null;
  cost_breakdown: Record<string, unknown> | null;
  transcript: TranscriptEntry[];
  appointment: {
    id: string;
    service_code: string;
    start: string | null;
    end: string | null;
    status: string;
    practitioner: string | null;
    calendar: string;
    external_id: string | null;
  } | null;
};

export type Overview = {
  days: number;
  total_calls: number;
  booking_rate: number | null;
  transfer_rate: number | null;
  avg_duration_seconds: number | null;
  avg_cost_usd: number | null;
  total_cost_usd: number;
  latency_p50_ms: number | null;
  open_callbacks: number;
  per_day: { date: string; total: number; booked: number; transferred: number }[];
  outcomes: Record<string, number>;
  languages: Record<string, number>;
};

export type Callback = {
  id: string;
  call_id: string | null;
  created_at: string;
  reason: string;
  urgent: boolean;
  status: "open" | "done";
  caller_name: string | null;
  caller_phone: string | null;
  summary: string | null;
};

export type Service = { code: string; name: string; duration_min: number };

export type ClinicSettings = {
  id: string;
  slug: string;
  name: string;
  timezone: string;
  default_language: string;
  address: string;
  public_phone: string;
  transfer_number: string;
  emergency_number: string;
  hours: Record<string, [string, string][]>;
  services: Service[];
  insurance_accepted: string[];
  agent_overrides: string[];
  scheduling_provider: "in_memory" | "google" | "open_dental";
  languages: string[];
  practitioners: {
    id: string;
    name: string;
    active: boolean;
    external_provider_id: string | null;
    external_calendar_id: string | null;
  }[];
  integrations: Record<string, { connected: boolean; config: Record<string, unknown> }>;
};

export type UserRow = {
  id: string;
  email: string;
  full_name: string;
  role: "admin" | "front_desk";
  is_active: boolean;
};

export type Turn = {
  reply: string;
  tool_calls: { name: string; ok: boolean; forced?: boolean }[];
  ended: boolean;
  transferred: boolean;
  forced_by_rule: string | null;
  latency_ms: number;
  error: string | null;
};
