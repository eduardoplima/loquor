import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "e2e",
  testMatch: "interface.spec.ts",
  use: {
    baseURL: "http://127.0.0.1:8322",
    channel: "chromium",
    permissions: ["microphone"],
    launchOptions: {
      args: [
        "--use-fake-device-for-media-capture",
        "--use-fake-ui-for-media-capture",
      ],
    },
  },
  webServer: {
    command: "npm run dev -- --host 127.0.0.1 --port 8322",
    url: "http://127.0.0.1:8322",
    reuseExistingServer: false,
  },
});
