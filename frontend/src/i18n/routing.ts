import { defineRouting } from "next-intl/routing";

// Phase 0 ships English only; es + the third tested language are added in Phase 6
// by extending this list and adding messages/<locale>.json. No code changes needed.
export const routing = defineRouting({
  locales: ["en"],
  defaultLocale: "en",
});
