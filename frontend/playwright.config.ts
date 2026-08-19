import { defineConfig } from "@playwright/test";

// Serves the built frontend through FastAPI itself (production path), against a
// throwaway data dir so e2e runs never touch real recordings.
export default defineConfig({
  testDir: "e2e",
  use: {
    baseURL: "http://127.0.0.1:8321",
    // Full Chromium: the default headless shell has no media capture support.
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
    command:
      "rm -rf ../.e2e-data && LOQUOR_DATA_DIR=../.e2e-data uv run --project .. uvicorn loquor.main:app --port 8321",
    url: "http://127.0.0.1:8321/api/sessions",
    reuseExistingServer: false,
  },
});
