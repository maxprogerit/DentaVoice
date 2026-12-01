import { expect, test, type Page } from "@playwright/test";

const PASSWORD = process.env.SEED_PASSWORD ?? "dentavoice-demo";

async function login(page: Page, email: string) {
  await page.goto("/en/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/en\/overview$/);
}

test("admin sees overview metrics and the calls-per-day chart with a table view", async ({
  page,
}) => {
  await login(page, "admin@bright-smile.demo");
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  await expect(page.getByText("Booking rate")).toBeVisible();
  await expect(page.getByText("Voice latency p50")).toBeVisible();
  await page.getByRole("button", { name: "Show table" }).click();
  await expect(page.getByRole("columnheader", { name: "Booked" })).toBeVisible();
});

test("calls list opens a call with its transcript", async ({ page }) => {
  await login(page, "admin@bright-smile.demo");
  await page.getByRole("link", { name: "Calls" }).click();
  await expect(page.getByRole("heading", { name: "Calls" })).toBeVisible();
  // Role locators skip hidden elements. With cacheComponents, Next keeps the previous route
  // (Overview, which has its own table) in the DOM but hidden, so a plain "tbody tr" can resolve
  // to an invisible row from that page.
  await page
    .getByRole("row")
    .filter({ has: page.getByRole("cell") })
    .first()
    .click();
  await expect(page.getByText("Transcript", { exact: true })).toBeVisible();
  await expect(
    page.getByText("Viewing this transcript was recorded in the audit log."),
  ).toBeVisible();
});

test("front desk does not see admin pages and settings are read-only", async ({ page }) => {
  await login(page, "frontdesk@bright-smile.demo");
  await expect(page.getByRole("link", { name: "Users" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Test agent" })).toHaveCount(0);
  await page.getByRole("link", { name: "Clinic settings" }).click();
  await expect(page.getByText("Only admins can change settings.")).toBeVisible();
  await expect(page.getByLabel("Clinic name")).toBeDisabled();
});

test("clinics are isolated and the UI switches language", async ({ page }) => {
  await login(page, "admin@sonrisa.demo");
  await expect(page.getByText("Clínica Dental Sonrisa")).toBeVisible();
  await page.getByLabel("Language").selectOption("es");
  await expect(page).toHaveURL(/\/es\/overview$/);
  await expect(page.getByRole("heading", { name: "Resumen" })).toBeVisible();
  await page.getByLabel("Idioma").selectOption("ru");
  await expect(page.getByRole("heading", { name: "Обзор" })).toBeVisible();
});

test("unauthenticated users are sent to login", async ({ page }) => {
  await page.goto("/en/calls");
  await expect(page).toHaveURL(/\/en\/login$/);
});
