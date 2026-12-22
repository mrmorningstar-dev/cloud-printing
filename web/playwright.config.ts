import { defineConfig, devices } from "@playwright/test";

// Needs the whole service: `docker compose up --build` in the backend folder.
export default defineConfig({
  testDir: "tests",
  globalSetup: "./tests/setup.ts",
  workers: 1,
  use: { baseURL: process.env.SITE ?? "http://localhost:3000", actionTimeout: 8000, trace: "retain-on-failure" },
  projects: [
    { name: "desktop", use: devices["Desktop Chrome"] },
    { name: "phone", use: devices["Pixel 7"] },
  ],
});
