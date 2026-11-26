"use client";

import { createContext, useContext } from "react";

import type { Me } from "@/lib/api";

export const MeContext = createContext<Me | null>(null);

/** The signed-in user; only use inside the (app) layout, which guarantees it is loaded. */
export function useCurrentUser(): Me {
  const me = useContext(MeContext);
  if (!me) throw new Error("useCurrentUser outside the app layout");
  return me;
}
