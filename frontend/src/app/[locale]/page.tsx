"use client";

import { useTranslations } from "next-intl";
import { useEffect } from "react";

import { useRouter } from "@/i18n/navigation";
import { useMe } from "@/lib/queries";

export default function HomePage() {
  const t = useTranslations("Common");
  const router = useRouter();
  const { data, isError } = useMe();
  useEffect(() => {
    if (data) router.replace("/overview");
    else if (isError) router.replace("/login");
  }, [data, isError, router]);
  return (
    <div className="text-muted-foreground flex flex-1 items-center justify-center text-sm">
      {t("loading")}
    </div>
  );
}
