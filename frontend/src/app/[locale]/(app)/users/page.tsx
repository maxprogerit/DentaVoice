"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { toast } from "sonner";

import { NativeSelect } from "@/components/native-select";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { api, ApiError } from "@/lib/api";
import { useUsers } from "@/lib/queries";

export default function UsersPage() {
  const t = useTranslations("Users");
  const tn = useTranslations("Nav");
  const qc = useQueryClient();
  const { data } = useUsers();
  const [draft, setDraft] = useState({
    email: "",
    full_name: "",
    role: "front_desk",
    password: "",
  });

  async function create(e: React.FormEvent) {
    e.preventDefault();
    try {
      await api("/users", { method: "POST", body: draft });
      toast.success(t("created"));
      setDraft({ email: "", full_name: "", role: "front_desk", password: "" });
      await qc.invalidateQueries({ queryKey: ["users"] });
    } catch (err) {
      toast.error(
        err instanceof ApiError
          ? String(typeof err.detail === "string" ? err.detail : "invalid input")
          : "error",
      );
    }
  }

  async function patch(id: string, body: Record<string, unknown>) {
    try {
      await api(`/users/${id}`, { method: "PATCH", body });
      await qc.invalidateQueries({ queryKey: ["users"] });
    } catch (err) {
      toast.error(err instanceof ApiError && typeof err.detail === "string" ? err.detail : "error");
    }
  }

  return (
    <div className="flex max-w-4xl flex-col gap-4">
      <h1 className="text-2xl font-semibold">{t("title")}</h1>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>{t("email")}</TableHead>
            <TableHead>{t("name")}</TableHead>
            <TableHead>{t("role")}</TableHead>
            <TableHead />
          </TableRow>
        </TableHeader>
        <TableBody>
          {data?.items.map((u) => (
            <TableRow key={u.id} className={u.is_active ? "" : "opacity-50"}>
              <TableCell>{u.email}</TableCell>
              <TableCell>{u.full_name}</TableCell>
              <TableCell>
                <NativeSelect
                  aria-label={t("role")}
                  value={u.role}
                  onChange={(role) => patch(u.id, { role })}
                  options={[
                    { value: "admin", label: tn("roles.admin") },
                    { value: "front_desk", label: tn("roles.front_desk") },
                  ]}
                />
              </TableCell>
              <TableCell className="text-right">
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => patch(u.id, { is_active: !u.is_active })}
                >
                  {u.is_active ? t("deactivate") : t("activate")}
                </Button>
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      <Card>
        <CardHeader>
          <CardTitle>{t("addUser")}</CardTitle>
        </CardHeader>
        <CardContent>
          <form onSubmit={create} className="grid gap-3 md:grid-cols-2">
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="u-email">{t("email")}</Label>
              <Input
                id="u-email"
                type="email"
                required
                value={draft.email}
                onChange={(e) => setDraft({ ...draft, email: e.target.value })}
              />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="u-name">{t("name")}</Label>
              <Input
                id="u-name"
                value={draft.full_name}
                onChange={(e) => setDraft({ ...draft, full_name: e.target.value })}
              />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="u-role">{t("role")}</Label>
              <NativeSelect
                id="u-role"
                value={draft.role}
                onChange={(role) => setDraft({ ...draft, role })}
                options={[
                  { value: "front_desk", label: tn("roles.front_desk") },
                  { value: "admin", label: tn("roles.admin") },
                ]}
              />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="u-pass">{t("password")}</Label>
              <Input
                id="u-pass"
                type="password"
                minLength={12}
                required
                autoComplete="new-password"
                value={draft.password}
                onChange={(e) => setDraft({ ...draft, password: e.target.value })}
              />
            </div>
            <Button type="submit" className="self-end md:col-span-2 md:justify-self-start">
              {t("addUser")}
            </Button>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
