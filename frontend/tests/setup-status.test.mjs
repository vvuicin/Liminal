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
const { App, IntelligenceApp, CorporationIdentity, RecentInteractionsSection } = componentModule.exports;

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
