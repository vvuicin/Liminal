import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import test from "node:test";

import esbuild from "esbuild";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";

const require = createRequire(import.meta.url);
const source = await readFile(new URL("../src/App.tsx", import.meta.url), "utf8");
const styles = await readFile(new URL("../src/styles.css", import.meta.url), "utf8");
const compiled = await esbuild.transform(source, { loader: "tsx", format: "cjs", jsx: "automatic" });
const module = { exports: {} };
new Function("require", "module", "exports", compiled.code)(require, module, module.exports);
const { IntelligenceApp, LiveActivityContent, startLiveActivityPolling, setupAfterPoll } = module.exports;

const setup = {
  phase: "ready", message: "Ready", completed_days: 365, required_days: 365,
  active_ruleset: "history-current", candidate_ruleset: null, history_phase: "ready",
  completed_checkpoints: 53, total_checkpoints: 53, history_error: null,
};
const unknownKill = (id, time) => ({
  killmail_id: id, occurred_at: time, victim_name: null, victim_corporation_name: null,
  victim_corporation_id: null, ship_name: null, ship_type_id: null,
  final_blow_name: null, final_blow_corporation_name: null,
  final_blow_corporation_id: null, final_blow_ship_name: null, total_value: null,
});

test("Live route is reachable from the ready header", () => {
  const html = renderToStaticMarkup(React.createElement(IntelligenceApp, { setup, routeSearch: "?live=1" }));
  assert.match(html, /Recent combat across J-space/);
  assert.match(html, /href="\/\?live=1"[^>]*>Live<\/a>/);
  assert.doesNotMatch(html, /Search results/);
});

test("a failed setup poll retains the last ready page but a real setup transition replaces it", () => {
  assert.equal(setupAfterPoll(setup, null), setup);
  const rebuilding = { ...setup, phase: "building_history" };
  assert.equal(setupAfterPoll(setup, rebuilding), rebuilding);
  assert.equal(setupAfterPoll(null, null), null);
});

test("Live page shows system counts and all killmail cards in the first expanded system", () => {
  const feed = { as_of: "2026-11-25T12:00:00Z", window_minutes: 60, minimum_killmails: 10,
    systems: [{ solar_system_id: 31009981, j_name: "J999981", killmail_count: 10,
      latest_kill_at: "2026-11-25T11:59:00Z",
      killmails: Array.from({ length: 10 }, (_, index) => unknownKill(9900 + index, `2026-11-25T11:${String(59 - index).padStart(2, "0")}:00Z`)) },
      { solar_system_id: 31009982, j_name: "J999982", killmail_count: 11,
        latest_kill_at: "2026-11-25T11:40:00Z", killmails: [unknownKill(9800, "2026-11-25T11:40:00Z")] }],
  };
  const html = renderToStaticMarkup(React.createElement(LiveActivityContent, {
    feed, stale: false, clock: Date.parse("2026-11-25T12:00:00Z"),
  }));
  assert.ok(html.indexOf("J999981") < html.indexOf("J999982"));
  assert.match(html, /href="\/\?system=J999981"/);
  assert.match(html, /10 killmails/);
  assert.match(html, /<details open=""/);
  assert.equal((html.match(/class="killmail-preview live-kill result-card"/g) ?? []).length, 11);
  assert.match(html, /Unknown pilot/);
  assert.match(html, /Unknown ship/);
  assert.match(html, /Value unavailable/);
});

test("Live page distinguishes empty, unavailable, and stale data", () => {
  const empty = renderToStaticMarkup(React.createElement(LiveActivityContent, {
    feed: { as_of: "2026-11-25T12:00:00Z", window_minutes: 60,
      minimum_killmails: 10, systems: [] }, stale: false, clock: Date.parse("2026-11-25T12:00:00Z"),
  }));
  assert.match(empty, /No systems recorded 10 or more public killmails/);
  const unavailable = renderToStaticMarkup(React.createElement(LiveActivityContent, {
    feed: null, stale: true, clock: Date.parse("2026-11-25T12:00:00Z"),
  }));
  assert.match(unavailable, /Live activity is temporarily unavailable/);
  const stale = renderToStaticMarkup(React.createElement(LiveActivityContent, {
    feed: { as_of: "2026-11-25T12:00:00Z", window_minutes: 60,
      minimum_killmails: 10, systems: [] }, stale: true, clock: Date.parse("2026-11-25T12:01:00Z"),
  }));
  assert.match(stale, /showing the last successful check/);
});

test("Live page polls immediately, every ten seconds, and reports failed refreshes", async () => {
  const oldWindow = globalThis.window;
  const oldDocument = globalThis.document;
  const oldFetch = globalThis.fetch;
  let timer;
  let visible;
  let interval;
  const updates = [];
  let failures = 0;
  let requests = 0;
  globalThis.window = {
    setInterval(callback, milliseconds) { timer = callback; interval = milliseconds; return 9; },
    clearInterval(id) { assert.equal(id, 9); },
  };
  globalThis.document = {
    hidden: false,
    addEventListener(event, callback) { if (event === "visibilitychange") visible = callback; },
    removeEventListener() {},
  };
  globalThis.fetch = async (url, options) => {
    assert.equal(url, "/api/v1/live-activity");
    assert.deepEqual(options, { cache: "no-store" });
    requests += 1;
    if (requests === 2) return { ok: false };
    return { ok: true, json: async () => ({ as_of: "2026-11-25T12:00:00Z", systems: [] }) };
  };
  try {
    const stop = startLiveActivityPolling((feed) => updates.push(feed), () => { failures += 1; });
    await new Promise(setImmediate);
    assert.equal(requests, 1);
    assert.equal(interval, 10000);
    await timer();
    assert.equal(failures, 1);
    assert.equal(updates.length, 1);
    visible();
    await new Promise(setImmediate);
    assert.equal(updates.length, 2);
    stop();
  } finally {
    globalThis.window = oldWindow;
    globalThis.document = oldDocument;
    globalThis.fetch = oldFetch;
  }
});

test("Live cards use two columns on wide screens and one on narrow screens", () => {
  assert.match(styles, /\.live-activity-system \.result-grid \{[^}]*grid-template-columns: repeat\(2, minmax\(0, 1fr\)\)/);
  assert.match(styles, /@media \(max-width: 760px\) \{[^}]*\.live-activity-system \.result-grid \{[^}]*grid-template-columns: 1fr/);
});
