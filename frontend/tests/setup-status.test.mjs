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
const compiled = await esbuild.transform(source, {
  loader: "tsx", format: "cjs", jsx: "automatic",
});
const componentModule = { exports: {} };
new Function("require", "module", "exports", compiled.code)(
  require, componentModule, componentModule.exports
);
const {
  App, IntelligenceApp, CorporationIdentity, RecentInteractionsSection,
  ReferenceSection, SolarSystemMap, SystemIdentity, projectCelestialLayout,
  startRecentFeedPolling, relativeTime,
} = componentModule.exports;

const AU_METERS = 149_597_870_700;

function celestial(overrides) {
  return {
    celestial_id: 1, kind: "star", type_name: "Sun A0", orbit_id: null,
    celestial_index: null, orbit_index: null,
    position_x: 0, position_y: 0, position_z: 0,
    ...overrides,
  };
}

test("recent kill times retain minute precision", () => {
  const now = Date.parse("2026-11-15T12:00:00Z");
  assert.equal(relativeTime("2026-11-15T11:13:00Z", now), "47 minutes ago");
  assert.equal(relativeTime("2026-11-15T07:13:00Z", now), "4h 47m ago");
});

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

test("celestial layout preserves a linear AU scale around the star", () => {
  const layout = projectCelestialLayout([
    celestial({ celestial_id: 10 }),
    celestial({
      celestial_id: 11, kind: "planet", type_name: "Planet (Barren)",
      celestial_index: 1, orbit_id: 10, position_x: AU_METERS,
    }),
  ]);

  assert.ok(layout);
  const star = layout.points.find((point) => point.body.celestial_id === 10);
  const planet = layout.points.find((point) => point.body.celestial_id === 11);
  assert.deepEqual([star.xAu, star.yAu, star.distanceAu], [0, 0, 0]);
  assert.equal(planet.xAu, 1);
  assert.equal(planet.yAu, 0);
  assert.equal(planet.distanceAu, 1);
  assert.ok(layout.extentAu > 14.3);
});

test("celestial layout stays finite for collinear bodies and includes outer planets", () => {
  const layout = projectCelestialLayout([
    celestial({ celestial_id: 20 }),
    celestial({ celestial_id: 21, kind: "planet", celestial_index: 1, position_x: AU_METERS }),
    celestial({ celestial_id: 22, kind: "planet", celestial_index: 2, position_x: AU_METERS * 15 }),
  ]);

  assert.ok(layout);
  assert.ok(layout.points.every((point) => Number.isFinite(point.xAu) && Number.isFinite(point.yAu)));
  const outer = layout.points.find((point) => point.body.celestial_id === 22);
  assert.equal(outer.withinDscan, false);
  assert.ok(layout.extentAu > 15);
});

test("celestial layout uses full 3d distance for dscan classification", () => {
  const layout = projectCelestialLayout([
    celestial({ celestial_id: 30 }),
    celestial({ celestial_id: 31, kind: "planet", celestial_index: 1, position_x: AU_METERS * 30 }),
    celestial({ celestial_id: 32, kind: "planet", celestial_index: 2, position_y: AU_METERS * 20 }),
    celestial({ celestial_id: 33, kind: "moon", orbit_id: 32, orbit_index: 1, position_z: AU_METERS * 15 }),
  ]);

  assert.ok(layout);
  const projectedAway = layout.points.find((point) => point.body.celestial_id === 33);
  assert.ok(Math.abs(projectedAway.xAu) < 1e-9);
  assert.ok(Math.abs(projectedAway.yAu) < 1e-9);
  assert.equal(projectedAway.distanceAu, 15);
  assert.equal(projectedAway.withinDscan, false);
});

test("celestial layout derives its basis from compact sub-au bodies", () => {
  const layout = projectCelestialLayout([
    celestial({ celestial_id: 34 }),
    celestial({ celestial_id: 35, kind: "planet", celestial_index: 1, position_y: AU_METERS * .8 }),
    celestial({ celestial_id: 36, kind: "planet", celestial_index: 2, position_z: AU_METERS * .6 }),
  ]);

  assert.ok(layout);
  const first = layout.points.find((point) => point.body.celestial_id === 35);
  const second = layout.points.find((point) => point.body.celestial_id === 36);
  assert.ok(Math.abs(first.xAu - .8) < 1e-9);
  assert.ok(Math.abs(second.yAu - .6) < 1e-9);
});

test("solar system map hides when a positioned star is unavailable", () => {
  const html = renderToStaticMarkup(React.createElement(SolarSystemMap, {
    bodies: [celestial({ celestial_id: 40, kind: "planet", position_x: AU_METERS })],
  }));

  assert.equal(html, "");
});

test("solar system map renders scaled bodies and sun-centered dscan coverage", () => {
  const html = renderToStaticMarkup(React.createElement(SolarSystemMap, {
    bodies: [
      celestial({ celestial_id: 50, type_name: "Sun A0 (Blue Small)" }),
      celestial({ celestial_id: 51, kind: "planet", type_name: "Planet (Barren)", celestial_index: 1, orbit_id: 50, position_x: AU_METERS }),
      celestial({ celestial_id: 52, kind: "moon", type_name: "Moon", celestial_index: 1, orbit_index: 1, orbit_id: 51, position_x: AU_METERS * 1.01 }),
      celestial({ celestial_id: 53, kind: "planet", type_name: "Planet (Storm)", celestial_index: 2, orbit_id: 50, position_x: AU_METERS * 15 }),
    ],
  }));

  assert.match(html, /aria-label="Solar system layout"/);
  assert.match(html, /<svg[^>]*role="group"/);
  assert.doesNotMatch(html, /<svg[^>]*role="img"/);
  assert.match(html, /class="celestial-point star inside"[^>]*role="img"/);
  assert.match(html, /D-SCAN · 14\.3 AU/);
  assert.match(html, /1\/2 PLANETS/);
  assert.match(html, /5 AU/);
  assert.match(html, /Sun A0 \(Blue Small\).*0\.0 AU/);
  assert.match(html, /Planet \(Barren\).*1\.0 AU.*inside D-scan/);
  assert.match(html, /Planet \(Storm\).*15\.0 AU.*outside D-scan/);
  assert.match(html, /celestial-point planet inside/);
  assert.match(html, /celestial-point planet outside/);
  assert.match(html, /celestial-point moon inside/);
});

test("solar system map gives repeated body types unique visible focus labels", () => {
  const html = renderToStaticMarkup(React.createElement(SolarSystemMap, {
    bodies: [
      celestial({ celestial_id: 54, type_name: "Sun A0" }),
      celestial({ celestial_id: 55, kind: "planet", type_name: "Planet (Barren)", celestial_index: 1, orbit_id: 54, position_x: AU_METERS }),
      celestial({ celestial_id: 56, kind: "planet", type_name: "Planet (Barren)", celestial_index: 2, orbit_id: 54, position_y: AU_METERS * 2 }),
    ],
  }));

  assert.match(html, /PLANET 1 · Planet \(Barren\)/);
  assert.match(html, /PLANET 2 · Planet \(Barren\)/);
  assert.match(html, /class="celestial-tooltip" aria-hidden="true"/);
  assert.match(styles, /\.celestial-point:hover \+ \.celestial-tooltip/);
  assert.match(styles, /\.celestial-point:focus \+ \.celestial-tooltip/);
  assert.match(html, /class="system-scale"[^>]*>[\s\S]*font-size=/);
});

test("system identity places the real system map beside the J-code when data exists", () => {
  const html = renderToStaticMarkup(React.createElement(SystemIdentity, {
    system: {
      solar_system_id: 31002317, j_name: "J231710", wormhole_class: 4,
      effect: "Magnetar", statics: [
        { wormhole_code: "C247", destination_class: "c3" },
        { wormhole_code: "H900", destination_class: "c5" },
      ],
      is_shattered: false, can_anchor_structures: true, has_npc_stations: false,
      residency_inference_allowed: true,
      celestial_layout: [
        celestial({ celestial_id: 60, type_name: "Sun A0" }),
        celestial({ celestial_id: 61, kind: "planet", celestial_index: 1, orbit_id: 60, position_x: AU_METERS }),
      ],
    },
  }));

  assert.match(html, /J231710/);
  assert.match(html, /Magnetar/);
  assert.match(html, /STATICS C3 \/ C5/);
  assert.match(html, /aria-label="Solar system layout"/);
  assert.match(styles, /\.system-inline\.has-map\s*\{[^}]*min-width:\s*398px/);
});

test("system identity keeps the J-code and hides an unavailable map", () => {
  const html = renderToStaticMarkup(React.createElement(SystemIdentity, {
    system: {
      solar_system_id: 31002317, j_name: "J231710", wormhole_class: 4,
      effect: null, statics: [], is_shattered: false, can_anchor_structures: true,
      has_npc_stations: false, residency_inference_allowed: true,
      celestial_layout: [],
    },
  }));

  assert.match(html, /J231710/);
  assert.match(html, /NO STATIC DATA/);
  assert.doesNotMatch(html, /aria-label="Solar system layout"/);
});

test("recent interactions section shows a rolling 24-hour window", () => {
  const html = renderToStaticMarkup(React.createElement(RecentInteractionsSection, {
    interactions: [], asOf: "2026-10-30T18:00:00Z",
  }));
  assert.match(html, /Recent interactions/);
  assert.match(html, /LAST 24 HOURS/);
  assert.match(html, /No public kills were observed in this system in the last 24 hours/);
  assert.doesNotMatch(html, /90-day window/);
});

test("system reference shows stable Anoik details and labels schematic information", () => {
  const html = renderToStaticMarkup(React.createElement(ReferenceSection, {
    reference: {
      system_name: "J135703", region_name: "B-R00005", constellation_name: "B-C00036",
      class_code: "c2", class_title: "Class 2", effect_name: "Pulsar",
      effect_modifiers: { "Shield Capacity": "+44%" },
      statics: [{ code: "B274", destination_class: "hs", source_classes: ["c2"], lifetime_hours: 24, max_jump_mass_kg: 375000000, total_mass_kg: 2000000000, mass_regeneration_kg: 0 }],
      possible_wanderers: [{ code: "F135", destination_class: "c1", source_classes: ["c2"], lifetime_hours: 16, max_jump_mass_kg: 375000000, total_mass_kg: 1000000000, mass_regeneration_kg: 0 }],
      wanderer_basis: "Possible type, not an observed exit.",
      star: { type_id: 3802, type_name: "Sun K3 (Yellow Small)" },
      planets: [{ orbit: 1, type_id: 2016, type_name: "Planet (Barren)", moon_count: 7 }],
      planet_count: 1, moon_count: 7, map_precision: "schematic", exact_celestials: [],
      source: { name: "anoik", version: "11", url: "https://anoik.is/static/static.json", retrieved_at: "2026-11-13T09:52:00Z", imported_at: "2026-11-15T11:00:00Z" },
    },
  }));
  for (const text of ["B-R00005", "B-C00036", "Pulsar", "+44%", "B274", "F135", "Sun K3", "7 moons", "Schematic"]) {
    assert.match(html, new RegExp(text.replaceAll("+", "\\+")));
  }
  assert.match(html, /not an observed exit/);
});

test("recent interactions render individual public kills as a live feed", () => {
  const html = renderToStaticMarkup(React.createElement(RecentInteractionsSection, {
    asOf: "2026-10-30T18:00:00Z",
    systemName: "J135703", regionName: "B-R00005",
    interactions: [{
      corporation_id: 21009993, corporation_name: "Visitor Corp", alliance: null,
      opposing_killmails: 1, interaction_days: 1,
      latest_interaction_at: "2026-10-30T17:59:00Z", killmail_ids: [88009993],
      killmails: [{
        killmail_id: 88009993, occurred_at: "2026-10-30T17:59:00Z",
        victim_name: "Resident Pilot", victim_corporation_name: "Home Corp",
        ship_name: "Drake", ship_type_id: 24698,
        final_blow_name: "Visitor Pilot", final_blow_corporation_name: "Visitor Corp",
        final_blow_ship_name: "Loki", total_value: 240681763.95,
      }],
    }],
  }));
  assert.match(html, /LIVE KILL FEED/);
  assert.match(html, /Killmail 88009993/);
  assert.match(html, /Resident Pilot/);
  assert.match(html, /Visitor Corp/);
  assert.match(html, /Resident Pilot \(Home Corp\) \| Drake \| Killmail/);
  assert.match(html, /lost their Drake in J135703 \(B-R00005\)/);
  assert.match(html, /Final blow by Visitor Pilot \(Visitor Corp\) flying a Loki/);
  assert.match(html, /Total value: ISK 240,681,764/);
  assert.match(html, /class="live-kill-image"[^>]*><div class="killmail-preview-copy"/);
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
