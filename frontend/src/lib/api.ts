export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type HealthResponse = { status: string; database: string | null };

export async function getReadiness(): Promise<HealthResponse> {
  const res = await fetch(`${API_URL}/readyz`, { credentials: "include" });
  if (!res.ok) throw new Error(`readyz ${res.status}`);
  return res.json() as Promise<HealthResponse>;
}
