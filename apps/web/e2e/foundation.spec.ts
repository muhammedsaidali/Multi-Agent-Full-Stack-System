import { expect, test } from "@playwright/test";

test("renders the accessible authentication entry point", async ({ page }) => {
  await page.goto("/");

  await expect(
    page.getByRole("heading", { name: "Evidence you can inspect. Answers you can trust." }),
  ).toBeVisible();
  await expect(page.getByRole("tab", { name: "Sign in" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(page.getByLabel("Email address")).toBeVisible();
  await expect(page.getByLabel("Password")).toBeVisible();
});
