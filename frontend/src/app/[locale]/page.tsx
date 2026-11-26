import { useTranslations } from "next-intl";

import { SystemStatus } from "@/components/system-status";

export default function HomePage() {
  const t = useTranslations("Home");
  return (
    <main className="flex flex-1 flex-col items-center justify-center gap-6 p-8">
      <div className="text-center">
        <h1 className="text-3xl font-semibold tracking-tight">{t("title")}</h1>
        <p className="text-muted-foreground">{t("subtitle")}</p>
      </div>
      <SystemStatus />
    </main>
  );
}
