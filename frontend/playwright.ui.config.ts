import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "e2e",
  testMatch: ["interface.spec.ts", "game.spec.ts", "rehearsal.spec.ts", "jurix.spec.ts", "jurixRehearsal.spec.ts"],
  use: {
    baseURL: "http://127.0.0.1:8322",
    channel: "chromium",
    permissions: ["microphone"],
    launchOptions: {
      args: [
        // Chromium's real switch names; a misspelt one is silently ignored and the tests
        // would record from the machine's actual microphone.
        "--use-fake-device-for-media-stream",
        "--use-fake-ui-for-media-stream",
      ],
    },
  },
  webServer: {
    command: "npm run dev -- --host 127.0.0.1 --port 8322",
    url: "http://127.0.0.1:8322",
    reuseExistingServer: false,
  },
});
