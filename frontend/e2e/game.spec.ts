import { expect, test, type Page } from "@playwright/test";

// The game view against a fully mocked API. Audio "plays" instantly: what is under test is
// the turn loop on screen, and that nothing said in the scene is shown until it is over.

const scenario = {
  id: 1,
  title: "The harbour permit",
  language: "en",
  setting: "A cramped harbour office, late on a rainy night.",
  player_role: "A courier with a sealed crate.",
  goal: "Get the export permit stamped tonight.",
  characters: [
    { id: "clerk", name: "Maren", description: "Tired and exact.", voice_slot: "female_1" },
  ],
  max_player_turns: 14,
  is_seed: true,
};

const reply = (turnIndex: number, used: number, status = "ongoing") => ({
  session_id: 7,
  result: "reply",
  game_status: status,
  player_turns_used: used,
  max_player_turns: 14,
  turn: {
    turn_index: turnIndex,
    scene_status: status === "ongoing" ? "ongoing" : "resolved",
    segments: [
      { id: turnIndex * 10, speaker: "narrator", name: null, audio_url: `/api/game/segments/${turnIndex * 10}/audio` },
      { id: turnIndex * 10 + 1, speaker: "clerk", name: "Maren", audio_url: `/api/game/segments/${turnIndex * 10 + 1}/audio` },
    ],
  },
  capture_verification: { ok: true, problems: [] },
});

const report = {
  session_id: 7,
  game_status: "resolved",
  scenario: { title: "The harbour permit", goal: "Get the export permit stamped tonight." },
  game_master: "scripted",
  tts_engine: "espeak-ng",
  player_turns_used: 2,
  max_player_turns: 14,
  analysis: { done: 2, pending: 0, failed: 0, skipped: 1 },
  partial: false,
  threshold_ms: 250,
  language: "en",
  language_caveat: null,
  metrics: {
    turn_count: 2, total_window_ms: 9000, total_phonation_ms: 7000, total_syllables: 30,
    speech_rate: 3.33, articulation_rate_text: 4.29, articulation_rate_acoustic: 4.1,
    phonation_time_ratio: 0.78, mean_length_of_run: 5.5, short_turn_count: 0,
    pause_count: 3, mean_pause_ms: 410, pauses_per_minute: 20,
    mid_clause_pauses: 2, end_clause_pauses: 1, mid_clause_pauses_per_minute: 13.3,
    end_clause_pauses_per_minute: 6.7, filled_pauses: 1, repetitions: 0, false_starts: 0,
    syllable_fallback_rate: 0,
    latency: { median_ms: 1250, mean_ms: 1300, measured: 2, flagged: 0, caveat: "Includes the tap." },
    low_data: true,
  },
  script: [
    { kind: "gm", turn_index: 0, scene_status: "ongoing", segments: [
      { id: 0, speaker: "narrator", name: null, text: "Rain hammers the tin roof.", audio_url: "/api/game/segments/0/audio" },
      { id: 1, speaker: "clerk", name: "Maren", text: "We close in ten minutes.", audio_url: "/api/game/segments/1/audio" },
    ] },
    { kind: "player", turn_index: 1, outcome: "spoken", text: "I need a <b>stamp</b> please",
      recording_id: 3, audio_url: "/api/recordings/3/audio", analysis_status: "done",
      analysis_error: null, pre_record_gap_ms: 800, replay_count: 0, duration_ms: 3000,
      intervals: [{ kind: "silence", start_ms: 0, end_ms: 450 }, { kind: "speech", start_ms: 450, end_ms: 1400 },
                  { kind: "silence", start_ms: 1400, end_ms: 1800 }, { kind: "speech", start_ms: 1800, end_ms: 3000 }],
      pause_locations: [{ start_ms: 1400, end_ms: 1800, location: "mid_clause" }],
      latency: { latency_ms: 1250, flags: [] } },
  ],
};

const dialogueTrends = {
  mode: "dialogue",
  threshold_ms: null,
  series: {
    response_latency_ms: [{ session_id: 7, created_at: "2026-09-21T10:00:00", value: 1250, low_data: true }],
    speech_rate: [{ session_id: 7, created_at: "2026-09-21T10:00:00", value: 3.33, low_data: true }],
  },
};

interface Mock {
  turnMetas: { pre_record_gap_ms: number | null; replay_count: number }[];
  calls: string[];
  created?: Record<string, unknown>;
}

async function mock(page: Page, options: { gmDown?: boolean; turns?: unknown[] } = {}): Promise<Mock> {
  const seen: Mock = { turnMetas: [], calls: [] };
  const turns = [...(options.turns ?? [])];
  await page.addInitScript(() => {
    HTMLMediaElement.prototype.play = async function () {
      Object.defineProperty(this, "ended", { configurable: true, get: () => true });
      window.setTimeout(() => this.onended?.(new Event("ended")), 0);
    };
  });
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const key = `${request.method()} ${path}`;
    seen.calls.push(key);
    const json = (data: unknown, status = 200) =>
      route.fulfill({ status, contentType: "application/json", body: JSON.stringify(data) });

    if (key === "GET /api/game/status")
      return json({
        gm: options.gmDown
          ? { available: false, reason: "No game master is configured.", name: "none" }
          : { available: true, reason: null, name: "scripted" },
        tts: { available: true, reason: null, engine: "espeak-ng" },
      });
    if (key === "GET /api/scenarios") return json(seen.created ? [scenario, seen.created] : [scenario]);
    if (key === "POST /api/scenarios") {
      seen.created = { ...JSON.parse(request.postData() ?? "{}"), id: 2, is_seed: false };
      return json({ id: 2 }, 201);
    }
    if (key === "POST /api/game") return json(reply(0, 0), 201);
    if (key === "POST /api/game/7/turns") {
      const body = request.postDataBuffer()?.toString("latin1") ?? "";
      const meta = body.match(/name="turn_meta"\r\n\r\n(\{[^\r]*\})/);
      if (meta) seen.turnMetas.push(JSON.parse(meta[1]));
      const next = turns.shift() as { status?: number; body: unknown };
      return json(next.body, next.status ?? 200);
    }
    if (key === "POST /api/game/7/advance") return json(reply(4, 2, "resolved"));
    if (key === "POST /api/game/7/end") return json({ session_id: 7, game_status: "abandoned" });
    if (key === "GET /api/game/7/report") return json(report);
    if (key === "GET /api/game/trends") return json(dialogueTrends);
    if (key === "GET /api/sessions") return json([{ id: 7, mode: "dialogue", language: "en",
      pause_threshold_ms: 250, created_at: "2026-09-21T10:00:00", recording_id: 3 }]);
    if (path.startsWith("/api/trends/")) return json({ mode: "read_aloud", threshold_ms: null, series: {} });
    return json([]); // the drill dashboard's own boot requests
  });
  return seen;
}

test("the test browser records from Chromium's fake device, never a real microphone", async ({
  page,
}) => {
  // A misspelt launch flag is ignored silently, and every recording test then captures the
  // room. This runs under both Playwright configs.
  await mock(page);
  await page.goto("/#game");
  const label = await page.evaluate(async () => {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const [track] = stream.getAudioTracks();
    track.stop();
    return track.label;
  });
  expect(label).toMatch(/^Fake /);
});

test("the game has its own view, with a briefing before play", async ({ page }) => {
  await mock(page);
  await page.goto("/#game");
  await expect(page.locator("#game")).toBeVisible();
  await expect(page.locator("#practice")).toBeHidden();
  await expect(page.locator("#scenario-brief")).toContainText("Get the export permit stamped tonight.");
  await expect(page.locator("#scenario-brief")).toContainText("Maren");
  await expect(page.locator("#game-engines")).toContainText("scripted");
  await expect(page.locator("#game-start")).toBeEnabled();

  await page.locator('nav a[href="#drills"]').click();
  await expect(page.locator("#game")).toBeHidden();
  await expect(page.locator("#practice")).toBeVisible();
});

test("without a game master the scene cannot start, and the screen says why", async ({ page }) => {
  await mock(page, { gmDown: true });
  await page.goto("/#game");
  await expect(page.locator("#game-engines")).toContainText("No game master is configured.");
  await expect(page.locator("#game-start")).toBeDisabled();
});

test("a whole scene: silence, replay, an outage and the script at the end", async ({ page }) => {
  const seen = await mock(page, {
    turns: [
      { body: { session_id: 7, result: "no_speech", game_status: "ongoing", player_turns_used: 0, max_player_turns: 14 } },
      { body: reply(2, 1) },
      { status: 503, body: { detail: { code: "gm_unavailable", message: "rate limited", retryable: true } } },
    ],
  });
  await page.goto("/#game");
  await page.locator("#game-start").click();

  // opening lines play, then it is the player's move
  await expect(page.locator("#game-speaker")).toHaveText("Your turn");
  await expect(page.locator("#game-turns")).toHaveText("Turn 0 / 14");
  await expect(page.locator("#game-setup")).toBeHidden();
  await expect(page.locator("body")).toHaveAttribute("data-game-phase", "awaiting");

  // a turn nobody could hear: try again, the story has not moved
  await page.locator("#game-record").hover();
  await page.waitForTimeout(400); // let the 0.15 s background transition settle before looking
  await expect(page.locator("#game-record")).toHaveCSS("background-color", "rgb(24, 60, 50)");
  await page.locator("#game-record").click();
  await expect(page.locator("#game-record")).toHaveText("Stop — I'm done");
  await expect(page.locator("#game-record")).toHaveCSS("background-color", "rgb(140, 47, 35)");
  await expect(page.locator("#game-replay")).toBeDisabled();
  await page.locator("#game-record").click();
  await expect(page.locator("#game-status")).toContainText("didn't catch that");
  await expect(page.locator("#game-turns")).toHaveText("Turn 0 / 14");

  // replay the line, then answer: the replay is reported with the turn
  await page.locator("#game-replay").click();
  await expect(page.locator("#game-speaker")).toHaveText("Your turn");
  await page.locator("#game-record").click();
  await page.locator("#game-record").click();
  await expect(page.locator("#game-turns")).toHaveText("Turn 1 / 14");
  await expect(page.locator("#game-speaker")).toHaveText("Your turn");
  expect(seen.turnMetas[1].replay_count).toBe(1);
  expect(seen.turnMetas[0].pre_record_gap_ms).toEqual(expect.any(Number));

  // nothing said in the scene is on screen during play
  await expect(page.locator("#game")).not.toContainText("Rain hammers");
  await expect(page.locator("#game-report")).toBeHidden();

  // the game master is down: the turn is kept, and retrying does not record again
  await page.locator("#game-record").click();
  await page.locator("#game-record").click();
  await expect(page.locator("#game-status")).toContainText("rate limited");
  await expect(page.locator("#game-record")).toBeDisabled();
  await page.locator("#game-retry").click();
  expect(seen.calls.filter((c) => c === "POST /api/game/7/turns")).toHaveLength(3);
  expect(seen.calls).toContain("POST /api/game/7/advance");

  // that reply resolved the scene: closing lines play, then the script appears
  await expect(page.locator("#game-report")).toBeVisible();
  await expect(page.locator("#game-report")).toContainText("You reached your goal");
  await expect(page.locator("#game-report")).toContainText("Rain hammers the tin roof.");
  await expect(page.locator("#game-report .line-player")).toContainText("I need a <b>stamp</b> please");
  await expect(page.locator("#game-report .line-player b")).toHaveCount(0); // escaped, not rendered
  await expect(page.locator("#game-report .analysis-done")).toHaveText("analysis done");
  await expect(page.locator("#game-stage")).toBeHidden();

  // the pooled metrics, the latency card and a per-turn timeline coloured by pause location
  const metrics = page.locator("#game-report .game-metrics");
  await expect(metrics).toContainText("pooled over 2 turns");
  await expect(metrics.locator(".summary-strip")).toContainText("Response latency");
  await expect(metrics).toContainText("Median / mean");
  await expect(metrics).toContainText("Little speech in this scene");
  await expect(page.locator("#game-report .line-player .timeline .tl-mid")).toHaveCount(1);
  await expect(page.locator("#game-report .line-player .latency")).toContainText("1.3 s");

  await page.locator("#game-again").click();
  await expect(page.locator("#game-setup")).toBeVisible();
  await expect(page.locator("#game-start")).toBeEnabled();
});

test("ending a scene early stops it and shows the script", async ({ page }) => {
  const seen = await mock(page);
  await page.goto("/#game");
  await page.locator("#game-start").click();
  await expect(page.locator("#game-speaker")).toHaveText("Your turn");
  await page.locator("#game-record").click();
  await page.locator("#game-quit").click();
  await expect(page.locator("#game-report")).toBeVisible();
  expect(seen.calls).toContain("POST /api/game/7/end");
  expect(seen.calls).not.toContain("POST /api/game/7/turns");
});

test("the game view follows the interface language", async ({ page }) => {
  await mock(page);
  await page.goto("/#game");
  await page.locator("#language-select").selectOption("fr");
  await expect(page.locator("#game-title")).toHaveText("Jouer une scène");
  await expect(page.locator("#game-start")).toHaveText("Commencer la scène");
});

test("the game is the landing view, and the drills live behind #drills", async ({ page }) => {
  await mock(page);
  await page.goto("/");
  await expect(page.locator("#game")).toBeVisible();
  await expect(page.locator("#practice")).toBeHidden();
  await page.locator('nav a[href="#drills"]').click();
  await expect(page.locator("#practice")).toBeVisible();
  await expect(page.locator("#game")).toBeHidden();
});

test("the drills' trends have a third tab for the game, on its own axis", async ({ page }) => {
  await mock(page);
  await page.goto("/#drills");
  await page.locator("#trend-c").click();
  await expect(page.locator("#trends")).toContainText("Game — dialogue (per scene)");
  await expect(page.locator("#trends")).toContainText("Response latency");
  await expect(page.locator("#trends .trend-card")).toHaveCount(2);
  await page.locator("#trend-a").click();
  await expect(page.locator("#trends")).not.toContainText("Response latency");
});

test("a past scene opens as a report from the session list", async ({ page }) => {
  await mock(page);
  await page.goto("/#drills");
  await page.locator("#sessions tbody tr").first().click();
  await expect(page).toHaveURL(/#report=7$/);
  await expect(page.locator("#game-report")).toContainText("You reached your goal");
  await expect(page.locator("#game-stage")).toBeHidden();
});

test("a scene written in the browser is saved and selected", async ({ page }) => {
  const seen = await mock(page);
  await page.goto("/#game");
  await page.locator(".scenario-editor summary").click();
  await page.fill("#scenario-title", "The lost dog");
  await page.fill("#scenario-setting", "A rainy park at dusk.");
  await page.fill("#scenario-role", "A dog walker.");
  await page.fill("#scenario-goal", "Find Étienne's dog before dark.");
  const rows = page.locator(".scenario-character");
  await rows.nth(0).locator('[name="char_name"]').fill("Étienne");
  await rows.nth(0).locator('[name="char_description"]').fill("Worried owner.");
  await rows.nth(1).locator('[name="char_name"]').fill("Park keeper");
  await page.locator("#scenario-form button[type=submit]").click();
  await expect(page.locator("#scenario-form-status")).toHaveText("Scene saved.");
  expect(seen.created).toMatchObject({
    title: "The lost dog", language: "en", max_player_turns: 12,
    characters: [
      { id: "etienne", name: "Étienne", description: "Worried owner.", voice_slot: "female_1" },
      { id: "park_keeper", name: "Park keeper", description: "Park keeper", voice_slot: "male_1" },
    ],
  });
  await expect(page.locator("#scenario-select")).toHaveValue("2");
  await expect(page.locator("#scenario-brief")).toContainText("A rainy park at dusk.");
});

test("two characters cannot share a voice", async ({ page }) => {
  await mock(page);
  await page.goto("/#game");
  await page.locator(".scenario-editor summary").click();
  await page.fill("#scenario-title", "T");
  await page.fill("#scenario-setting", "S");
  await page.fill("#scenario-role", "R");
  await page.fill("#scenario-goal", "G");
  const rows = page.locator(".scenario-character");
  await rows.nth(0).locator('[name="char_name"]').fill("A");
  await rows.nth(0).locator('[name="char_description"]').fill("a");
  await rows.nth(1).locator('[name="char_name"]').fill("B");
  await rows.nth(1).locator('[name="char_voice"]').selectOption("female_1");
  await page.locator("#scenario-form button[type=submit]").click();
  await expect(page.locator("#scenario-form-status")).toContainText("different voice");
});
