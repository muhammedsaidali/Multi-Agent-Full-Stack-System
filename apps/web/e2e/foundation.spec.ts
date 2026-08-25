import { expect, test } from "@playwright/test";

test("renders the accessible frontend foundation", async ({ page }) => {
  await page.goto("/");

  await expect(page.getByRole("heading", { name: "Trace every answer back to evidence." })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Primary navigation" })).toBeVisible();
  await expect(page.getByText("Foundation ready", { exact: true })).toBeVisible();
});
