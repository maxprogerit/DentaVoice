import { defineRouting } from "next-intl/routing";

// The three tested languages. Adding one = a locale here + messages/<locale>.json.

export const routing = defineRouting({
  locales: ["en", "es", "ru"],
  defaultLocale: "en",
});
