"use client";

import { useQuery } from "@tanstack/react-query";

import {
  api,
  type CallDetail,
  type CallItem,
  type Callback,
  type ClinicSettings,
  type Me,
  type Overview,
  type UserRow,
} from "./api";

export type CallFilters = {
  outcome?: string;
  language?: string;
  channel?: string;
  date_from?: string;
  date_to?: string;
  page?: number;
};

function qs(params: Record<string, string | number | undefined>): string {
  const entries = Object.entries(params).filter(([, v]) => v !== undefined && v !== "");
  return entries.length
    ? "?" + new URLSearchParams(entries.map(([k, v]) => [k, String(v)])).toString()
    : "";
}

export const useMe = () =>
  useQuery({
    queryKey: ["me"],
    queryFn: () => api<Me>("/auth/me"),
    retry: false,
    staleTime: 60_000,
  });

export const useOverview = (days: number) =>
  useQuery({
    queryKey: ["overview", days],
    queryFn: () => api<Overview>(`/overview${qs({ days })}`),
    refetchInterval: 30_000,
  });

// The list refreshes every 5 s so a finished call shows up well within the 10 s target.
export const useCalls = (f: CallFilters) =>
  useQuery({
    queryKey: ["calls", f],
    queryFn: () =>
      api<{ items: CallItem[]; total: number; page: number; page_size: number }>(`/calls${qs(f)}`),
    refetchInterval: 5_000,
  });

export const useCall = (id: string) =>
  useQuery({ queryKey: ["call", id], queryFn: () => api<CallDetail>(`/calls/${id}`) });

export const useCallbacks = (status: string) =>
  useQuery({
    queryKey: ["callbacks", status],
    queryFn: () => api<{ items: Callback[] }>(`/callbacks${qs({ status })}`),
    refetchInterval: 15_000,
  });

export const useClinic = () =>
  useQuery({ queryKey: ["clinic"], queryFn: () => api<ClinicSettings>("/clinic") });

export const useUsers = () =>
  useQuery({ queryKey: ["users"], queryFn: () => api<{ items: UserRow[] }>("/users") });
