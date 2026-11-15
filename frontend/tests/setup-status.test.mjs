import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import test from "node:test";

import esbuild from "esbuild";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";

const require = createRequire(import.meta.url);
const source = await readFile(new URL("../src/App.tsx", import.meta.url), "utf8");
const compiled = await esbuild.transform(source, {
  loader: "tsx", format: "cjs", jsx: "automatic",
});
const componentModule = { exports: {} };
new Function("require", "module", "exports", compiled.code)(
  require, componentModule, componentModule.exports
);
const { App, IntelligenceApp, CorporationIdentity, RecentInteractionsSection, startRecentFeedPolling } = componentModule.exports;

test("first installation hides search while database setup runs", () => {
  const html = renderToStaticMarkup(React.createElement(App));
  assert.match(html, /Preparing database/);
  assert.doesNotMatch(html, /system-search/);
});

test("a later rebuild shows progress and keeps search available", () => {
  const html = renderToStaticMarkup(React.createElement(IntelligenceApp, {
    setup: {
      phase: "ready", message: "Database ready", completed_days: 365,
      required_days: 365, active_ruleset: "legacy",
      candidate_ruleset: "history-next", history_phase: "running",
      completed_checkpoints: 12, total_checkpoints: 53, history_error: null,
    },
  }));
  assert.match(html, /Updating history/);
  assert.match(html, /12 of 53 history checkpoints complete/);
  assert.match(html, /system-search/);
});

test("resolved corporations show names without numeric ID subtitles", () => {
  const html = renderToStaticMarkup(React.createElement(CorporationIdentity, {
    corporationId: 98648714, name: "The Order of Omerta", alliance: null,
  }));
  assert.match(html, /The Order of Omerta/);
  assert.doesNotMatch(html, /CORP·\d+/);
});

test("recent interactions section shows a rolling 24-hour window", () => {
  const html = renderToStaticMarkup(React.createElement(RecentInteractionsSection, {
    interactions: [], asOf: "2026-10-30T18:00:00Z",
  }));
  assert.match(html, /Recent interactions/);
  assert.match(html, /LAST 24 HOURS/);
  assert.match(html, /No opposing interactions with likely residents were observed in the last 24 hours/);
  assert.doesNotMatch(html, /90-day window/);
});

test("recent interactions render individual public kills as a live feed", () => {
  const html = renderToStaticMarkup(React.createElement(RecentInteractionsSection, {
    asOf: "2026-10-30T18:00:00Z",
    interactions: [{
      corporation_id: 21009993, corporation_name: "Visitor Corp", alliance: null,
      opposing_killmails: 1, interaction_days: 1,
      latest_interaction_at: "2026-10-30T17:59:00Z", killmail_ids: [88009993],
      killmails: [{
        killmail_id: 88009993, occurred_at: "2026-10-30T17:59:00Z",
        victim_name: "Resident Pilot", victim_corporation_name: "Home Corp",
        ship_name: "Drake", ship_type_id: 24698,
        final_blow_name: "Visitor Pilot", final_blow_corporation_name: "Visitor Corp",
        final_blow_ship_name: "Loki", total_value: null,
      }],
    }],
  }));
  assert.match(html, /LIVE KILL FEED/);
  assert.match(html, /Killmail 88009993/);
  assert.match(html, /Resident Pilot/);
  assert.match(html, /Visitor Corp/);
});

test("an open system polls its kill feed every ten seconds", async () => {
  const oldWindow = globalThis.window;
  const oldDocument = globalThis.document;
  const oldFetch = globalThis.fetch;
  let timer;
  let interval;
  let cleared = false;
  const requests = [];
  const updates = [];
  globalThis.window = {
    setInterval(callback, milliseconds) { timer = callback; interval = milliseconds; return 7; },
    clearInterval(id) { assert.equal(id, 7); cleared = true; },
  };
  globalThis.document = {
    hidden: false,
    addEventListener() {},
    removeEventListener() {},
  };
  globalThis.fetch = async (url, options) => {
    requests.push({ url, options });
    return { ok: true, json: async () => ({ recent_interactions: [], recent_interactions_as_of: "2026-10-30T18:00:00Z" }) };
  };
  try {
    const stop = startRecentFeedPolling("J123456", (update) => updates.push(update));
    assert.equal(interval, 10000);
    await timer();
    assert.deepEqual(requests, [{ url: "/api/v1/systems/J123456/recent-interactions", options: { cache: "no-store" } }]);
    assert.equal(updates[0].recent_interactions_as_of, "2026-10-30T18:00:00Z");
    stop();
    assert.equal(cleared, true);
  } finally {
    globalThis.window = oldWindow;
    globalThis.document = oldDocument;
    globalThis.fetch = oldFetch;
  }
});
