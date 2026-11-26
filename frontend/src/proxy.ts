// Next.js 16 renamed middleware.ts to proxy.ts. Redirects "/" to "/<locale>".
import createMiddleware from "next-intl/middleware";

import { routing } from "./i18n/routing";

export default createMiddleware(routing);

export const config = {
  // Skip the backend proxy paths (/api, /readyz), Next internals and files with an extension.
  matcher: "/((?!api|readyz|_next|_vercel|.*\\..*).*)",
};
