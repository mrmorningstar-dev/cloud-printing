import { expect, test } from "@playwright/test";
import { linkFromEmail, PASSWORD, signIn, signUp, startPrinterPc, twoPages } from "./helpers";

test("from a new account to a printed page", async ({ page, isMobile }) => {
  test.slow();
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await signUp(page);
  await expect(page.getByRole("heading", { name: "Drop a file to print" })).toBeVisible();

  // Connect a PC. Its setup opens this address.
  const pc = await startPrinterPc();
  try {
    await page.goto(pc.url);
    await expect(page.getByRole("heading", { name: "Connect Fake PC?" })).toBeVisible();
    await page.getByRole("button", { name: "Connect this PC" }).click();
    await expect(page.getByRole("heading", { name: "Which printers should be online?" })).toBeVisible({ timeout: 20_000 });
    await page.getByRole("switch", { name: "Fake Colour Laser online" }).click();
    await expect(page.getByText("Test page sent")).toBeVisible({ timeout: 20_000 });
    expect(pc.printed()).toBe(1);
    await page.getByRole("link", { name: "Done" }).click();
    await expect(page.getByRole("heading", { name: "Fake PC" })).toBeVisible();

    // Choose a file and settings.
    await page.getByRole("link", { name: "Print", exact: true }).click();
    await page.locator("input[type=file]").setInputFiles(await twoPages(page));
    await expect(page.getByText("Page 1 of 2")).toBeVisible();
    await expect(page.locator(".preview img")).toHaveCount(1);
    await page.getByRole("button", { name: "More", exact: true }).first().click();
    await page.getByRole("radio", { name: "Black and white" }).click();
    await page.getByRole("radio", { name: "Both sides" }).click();
    if (isMobile) await page.getByRole("button", { name: /Scale and more/ }).click();
    else await page.getByRole("button", { name: "More settings" }).click();
    await page.getByRole("radio", { name: "2", exact: true }).click();
    await page.getByLabel("Paper size").selectOption("A3");
    await page.getByLabel("Pages", { exact: true }).fill("5");
    await expect(page.getByText("Write pages like 1-3, 5. This file has 2 pages.")).toBeVisible();
    await page.getByLabel("Pages", { exact: true }).fill("1-2");
    if (isMobile) await page.getByRole("button", { name: "Done" }).click();
    await expect(page.locator(".preview img")).toHaveCount(2);

    const created = page.waitForRequest((r) => r.url().endsWith("/v1/jobs") && r.method() === "POST");
    await page.getByRole("button", { name: "Print 2 copies" }).click();
    expect((await created).postDataJSON().settings).toMatchObject({
      copies: 2, color: false, duplex: "long_edge", pages_per_sheet: 2, paper_size: "A3", page_range: "1-2",
    });

    await expect(page.getByRole("heading", { name: "Printing now" })).toBeVisible({ timeout: 20_000 });
    await expect(page.getByRole("heading", { name: "Ready to pick up" })).toBeVisible({ timeout: 20_000 });
    expect(pc.printed()).toBe(2);

    await page.getByRole("link", { name: "See all jobs" }).click();
    await expect(page.getByRole("listitem").filter({ hasText: "Two pages.pdf" })).toContainText("Sent to printer");
    await expect(page.getByRole("listitem").filter({ hasText: "Test page" })).toBeVisible();

    // Rename, share and limit the printer.
    await page.getByRole("link", { name: "Printers", exact: true }).click();
    await page.getByRole("link", { name: "Fake Colour Laser" }).click();
    await page.getByRole("button", { name: "Rename" }).click();
    await page.getByLabel("Name", { exact: true }).fill("Front desk");
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Front desk" })).toBeVisible();
    await page.getByLabel("Email").fill("friend@example.com");
    await page.getByRole("button", { name: "Share" }).click();
    await expect(page.getByText("Can print", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Remove friend@example.com" }).click();
    await expect(page.getByText("friend@example.com")).toBeHidden();
    await page.getByLabel("Pages per job").fill("50");
    await page.getByRole("button", { name: "Save limits" }).click();
    await expect(page.getByText("Saved")).toBeVisible();

    await page.getByRole("link", { name: "Printers", exact: true }).last().click();
    await page.getByRole("button", { name: "Disconnect" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Disconnect" }).click();
    await expect(page.getByRole("heading", { name: "Connect your first printer" })).toBeVisible();
  } finally {
    pc.stop();
  }
  expect(errors).toEqual([]);
});

test("a forgotten password, and signing in on the page that was asked for", async ({ page }) => {
  const email = await signUp(page);
  await page.getByRole("link", { name: "Account", exact: true }).click();
  await expect(page.getByText("This device")).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("heading", { name: "Welcome back" })).toBeVisible();

  await signIn(page, email, "not-my-password");
  await expect(page.getByRole("alert").first()).toContainText("The email or password is not correct.");
  await page.getByRole("link", { name: "Forgot your password?" }).click();
  await expect(page.getByRole("heading", { name: "Reset your password" })).toBeVisible();
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Send reset link" }).click();
  await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
  await page.goto(await linkFromEmail(page.request, email, "reset-password"));
  await page.getByLabel("New password").fill(`${PASSWORD}-2`);
  await page.getByRole("button", { name: "Save password" }).click();
  await expect(page.getByRole("heading", { name: "Welcome back" })).toBeVisible();

  await page.goto("/jobs");
  await expect(page).toHaveURL(/\/login\?next=%2Fjobs$/);
  await signIn(page, email, `${PASSWORD}-2`);
  await expect(page.getByRole("heading", { name: "Nothing printed yet" })).toBeVisible();
});

test("files that cannot be printed", async ({ page }) => {
  await signUp(page);
  const choose = (name: string, text: string) =>
    page.locator("input[type=file]").setInputFiles({ name, mimeType: "", buffer: Buffer.from(text) });
  await choose("notes.docx", "x");
  await expect(page.getByText("Only PDF, JPG and PNG files can be printed.")).toBeVisible();
  await choose("broken.pdf", "this is not a PDF");
  await expect(page.getByText("This PDF is damaged and can't be opened.")).toBeVisible();
  await choose("broken.png", "this is not a picture");
  await expect(page.getByText("This picture is damaged and can't be opened.")).toBeVisible();
});
