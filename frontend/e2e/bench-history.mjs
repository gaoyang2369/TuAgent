// Run from frontend after npm run build and the opt-in Python benchmark.
import { readFileSync } from "node:fs";
import { chromium } from "@playwright/test";
import { preview } from "vite";

const mode = process.argv[2];
if (!["full", "paged"].includes(mode)) throw new Error("Expected full or paged");
const user = { id: "fixture", role: "engineer", display_name: "fixture", permissions: [], stats: {}, username: "fixture", allowed_sources: ["sim_f30002_overvoltage"] };
let body, id;
const server = await preview({
  configFile: false,
  preview: { host: "127.0.0.1", port: 4173, strictPort: true },
  plugins: [{
    name: "offline-fixture",
    configurePreviewServer({ middlewares }) {
      middlewares.use("/api/v1", (request, response) => {
        const path = request.url.split("?")[0];
        response.setHeader("Content-Type", "application/json");
        if (path === "/sessions/" + id) return response.end(body);
        response.end(JSON.stringify(path === "/users/me" ? user : { items: [], total: 0 }));
      });
    },
  }],
});
const browser = await chromium.launch({ executablePath: process.env.HISTORY_CHROME });
try {
  for (const count of [10, 100, 1000, "100-interrupted"]) {
    body = readFileSync(`../build/${mode}/${count}-open.json`);
    id = JSON.parse(body).id;
    const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
    await page.addInitScript((user) => {
      window.composerReady = new Promise((resolve) => {
        function check() {
          if (document.querySelector(".chat-column textarea:enabled")?.offsetWidth) {
            requestAnimationFrame(() => resolve(performance.now()));
          } else requestAnimationFrame(check);
        }
        requestAnimationFrame(check);
      });
      sessionStorage.setItem("tuagent-auth", JSON.stringify({
        state: { accessToken: "fixture", refreshToken: "fixture", user }, version: 0,
      }));
    }, user);
    for (let sample = 0; sample <= 5; sample++) {
      await page.goto("http://127.0.0.1:4173/workspace?session=" + id);
      await page.waitForFunction(() => document.querySelector(".chat-column textarea:enabled"));
      const ms = await page.evaluate(() => window.composerReady);
      await page.locator(".chat-column textarea").fill("补充");
      const rows = await page.locator(".message.user").count();
      const expected = mode === "paged" ? 10 : parseInt(count);
      if (rows !== expected) throw new Error(`Expected ${expected} turns, got ${rows}`);
      console.log(JSON.stringify({ count, sample, ms, rows, browser: browser.version() }));
    }
    await page.close();
  }
} finally {
  await browser.close();
  await server.close();
}
