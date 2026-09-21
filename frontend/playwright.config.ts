import { defineConfig } from "@playwright/test";
import { fileURLToPath } from "node:url";

// Real speech as the microphone, so ASR has something deterministic to transcribe.
const fixtureWav = fileURLToPath(new URL("../tests/fixtures/speech_gaps.wav", import.meta.url));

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
      // These are Chromium's real switch names. A misspelt one is ignored without a word,
      // and the tests then record from the machine's actual microphone.
      args: [
        "--use-fake-device-for-media-stream",
        "--use-fake-ui-for-media-stream",
        `--use-file-for-fake-audio-capture=${fixtureWav}`,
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
