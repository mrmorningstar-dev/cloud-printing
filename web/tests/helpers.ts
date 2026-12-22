import { type ChildProcess, spawn } from "node:child_process";
import { mkdtempSync, readdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { type APIRequestContext, expect, type Page } from "@playwright/test";

export const PASSWORD = "a-long-password";

/** The link in the newest email to this address. The local backend sends its mail to Mailpit. */
export async function linkFromEmail(request: APIRequestContext, email: string, page: string): Promise<string> {
  let link = "";
  await expect(async () => {
    const found = await (await request.get(`http://localhost:8025/api/v1/search?query=to:${email}`)).json();
    const mail = await (await request.get(`http://localhost:8025/api/v1/message/${found.messages[0].ID}`)).json();
    link = new RegExp(`https?://\\S+/${page}\\?token=\\S+`).exec(mail.Text)![0];
  }).toPass({ timeout: 10_000 });
  return link;
}

export async function signUp(page: Page): Promise<string> {
  const email = `asha-${Date.now()}-${Math.floor(Math.random() * 1e6)}@example.com`;
  await page.goto("/signup");
  await page.getByLabel("Your name").fill("Asha Verma");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
  await page.goto(await linkFromEmail(page.request, email, "verify-email"));
  await page.getByRole("button", { name: "Confirm" }).click();
  await signIn(page, email);
  return email;
}

export async function signIn(page: Page, email: string, password = PASSWORD) {
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
}

/** A pretend printer PC. It gives the address of the page that connects it. */
export async function startPrinterPc(seconds = 2) {
  const folder = mkdtempSync(join(tmpdir(), "printer-pc-"));
  const agent: ChildProcess = spawn(
    "uv", ["run", "python", "-m", "tools.fake_agent", "--folder", folder, "--seconds", String(seconds)],
    { cwd: "../backend", stdio: ["ignore", "pipe", "ignore"], detached: true },
  );
  const url = await new Promise<string>((resolve, reject) => {
    agent.once("exit", () => reject(new Error("The pretend printer PC stopped.")));
    agent.stdout!.on("data", (text: Buffer) => {
      const match = /https?:\/\/\S+/.exec(text.toString());
      if (match) resolve(match[0]);
    });
  });
  return {
    url,
    printed: () => readdirSync(folder).filter((name) => name.endsWith(".pdf")).length,
    // It has already stopped by itself when a test disconnected it.
    stop: () => agent.exitCode === null && process.kill(-agent.pid!),
  };
}

/** A PDF with two pages. */
export async function twoPages(page: Page): Promise<{ name: string; mimeType: string; buffer: Buffer }> {
  const other = await page.context().newPage();
  await other.setContent(
    '<h1 style="font-size:60px">First page</h1><div style="height:300px;background:#00aeef"></div><h1 style="break-before:page;font-size:60px">Second page</h1>',
  );
  const buffer = await other.pdf({ format: "A4", printBackground: true });
  await other.close();
  return { name: "Two pages.pdf", mimeType: "application/pdf", buffer };
}
