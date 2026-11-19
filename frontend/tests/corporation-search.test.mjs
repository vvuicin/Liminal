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
const { UnifiedSearchResults, CorporationReportSections, CorporationSearchView, CorporationIdentity, startCorporationFeedPolling } = module.exports;

const setup = {
  phase: "ready", message: "Ready", completed_days: 365, required_days: 365,
  active_ruleset: "history-current", candidate_ruleset: null, history_phase: "ready",
  completed_checkpoints: 53, total_checkpoints: 53, history_error: null,
};

test("corporation search keeps similar local names separate and shows cached ticker", () => {
  const html = renderToStaticMarkup(React.createElement(UnifiedSearchResults, {
    matches: [
      { kind: "corporation", id: 29991001, label: "Quiet Holders", detail: "[QHLD] · ID 29991001", href: "/?corporation=29991001" },
      { kind: "corporation", id: 29991002, label: "Quiet Hunters", detail: "ID 29991002", href: "/?corporation=29991002" },
    ], lookupStatus: "local", hasMore: false,
  }));
  assert.match(html, /Quiet Holders/);
  assert.match(html, /Quiet Hunters/);
  assert.match(html, /QHLD/);
  assert.match(html, /\?corporation=29991001/);
  assert.match(html, /\?corporation=29991002/);
});

test("corporation residency labels current and former systems", () => {
  const current = {
    corporation_id: 29992001, solar_system_id: 31009801, j_name: "J998001", system_url: "/?system=J998001",
    disposition: "resident_candidate", score: 80, confidence: .8,
    active_days: 0, active_weeks: 0, unique_pilots: 0, local_losses: 0, coverage: 1,
    persistence: { last_active_day: null, days_since_last_active: 3 }, last_active_at: null,
    resident_conflict: { filter_applied: false, opposing_events: 0 },
    activity_window: { timezone: "EU", start_hour_utc: 17, end_hour_utc: 21 },
    eviction_assessment: { status: "possible_eviction", confidence: .6, last_assessed_at: "2026-11-16" },
    residency_evidence: { structure_supported: true, last_supporting_evidence: "2026-11-15" },
  };
  const html = renderToStaticMarkup(React.createElement(CorporationReportSections, {
    report: {
      corporation_id: 29992001, current_resident_systems: [current],
      potential_resident_systems: [{ ...current, solar_system_id: 31009802, j_name: "J998002", system_url: "/?system=J998002", disposition: "potential_resident", eviction_assessment: { status: null } }],
      past_resident_systems: [{ solar_system_id: 31009803, j_name: "J998003", system_url: "/?system=J998003", status: "likely_evicted", last_observed_at: "2026-05-01", confidence: .7, departure_reason: "eligible_structure_loss_and_inactivity", departure_evidence: { detected_at: "2026-05-09" } }],
      possible_past_resident_systems: [{ solar_system_id: 31009804, j_name: "J998004", system_url: "/?system=J998004", status: "possible_past_resident", structure_loss_count: 1, first_loss_at: "2026-06-01", last_loss_at: "2026-07-01", tier_1_losses: 1, tier_2_losses: 0 }],
      history: [{ j_name: "J998001", system_url: "/?system=J998001", status: "likely_moved_out", valid_from: "2026-01-01", valid_to: "2026-03-01", departure_reason: "no_activity_after_covered_window" }],
    },
  }));
  assert.match(html, /<h2>Currently resides<\/h2>/);
  assert.match(html, /<h2>Previously resided<\/h2>/);
  assert.match(html, /<h2>Possible past residents<\/h2>/);
  assert.doesNotMatch(html, /<h2>Current resident systems<\/h2>|<h2>Potential resident systems<\/h2>|<h2>Past residency<\/h2>/);
  assert.ok(html.indexOf('class="candidate-card resident') < html.indexOf('class="candidate-card potential'));
  assert.ok(html.indexOf('<h2>Currently resides</h2>') < html.indexOf('<h2>Previously resided</h2>'));
  assert.match(html, /class="report-main corporation-report-sections"/);
  assert.match(html, /<h2>Currently resides<\/h2>[\s\S]*?<div class="result-grid residency-results">[\s\S]*?class="candidate-card resident[\s\S]*?class="candidate-card potential/);
  assert.match(html, /Resident/);
  assert.doesNotMatch(html, /Evicted|Eviction/);
  assert.match(html, /Potential Resident/);
  assert.match(html, /Past Resident/);
  assert.match(html, /Possible Past Resident/);
  assert.match(html, /Timezone/);
  assert.match(html, /Typical activity/);
  assert.match(html, /Last active in system/);
  for (const name of ["J998001", "J998002", "J998003", "J998004"]) {
    assert.match(html, new RegExp(`\\?system=${name}`));
  }
  assert.doesNotMatch(html, /Residency history/);
  assert.doesNotMatch(html, /Eligible structure loss followed by covered inactivity/);
  assert.doesNotMatch(html, /Ships|Fittings/);
});

test("current and potential homes share an overflow window while past homes use their own", () => {
  const candidate = {
    corporation_id: 29992001, solar_system_id: 31009801, j_name: "J998001", system_url: "/?system=J998001",
    persistence: { days_since_last_active: 2 }, resident_conflict: { filter_applied: false },
    last_active_at: null, activity_window: null,
  };
  const past = (number) => ({
    solar_system_id: 31009810 + number, j_name: `J99801${number}`, system_url: `/?system=J99801${number}`,
    status: "likely_moved_out", last_observed_at: "2026-05-01", valid_to: "2026-05-08",
  });
  const html = renderToStaticMarkup(React.createElement(CorporationReportSections, { report: {
    current_resident_systems: [candidate, { ...candidate, solar_system_id: 31009802, j_name: "J998002", system_url: "/?system=J998002" }],
    potential_resident_systems: [{ ...candidate, solar_system_id: 31009803, j_name: "J998003", system_url: "/?system=J998003" }],
    past_resident_systems: [past(1), past(2), past(3)], possible_past_resident_systems: [],
  } }));
  assert.match(html, /<h2>Currently resides<\/h2>[\s\S]*?class="result-grid residency-results is-scrollable" role="region" aria-label="Currently resides"/);
  assert.match(html, /<h2>Previously resided<\/h2>[\s\S]*?class="result-grid residency-results is-scrollable" role="region" aria-label="Previously resided"/);
  assert.equal((html.match(/class="result-grid residency-results is-scrollable"/g) ?? []).length, 2);
});

test("unobserved identity shows profile fields and clear empty residency", () => {
  const html = renderToStaticMarkup(React.createElement(CorporationSearchView, {
    setup, initialCorporationId: 29999999,
    initialReport: {
      corporation_id: 29999999, corporation_name: "Quiet Holders", current_resident_systems: [],
      potential_resident_systems: [], past_resident_systems: [],
      possible_past_resident_systems: [], history: [],
    },
    initialProfile: {
      corporation_id: 29999999, name: "Quiet Holders", ticker: "QHLD",
      date_founded: "2020-07-02T02:16:51Z", ceo_name: "The CEO",
      alliance_name: null, member_count: 7, refreshed_at: "2026-11-17T12:00:00Z", status: "fresh",
    },
  }));
  assert.match(html, /Quiet Holders/);
  assert.match(html, /QHLD/);
  assert.match(html, /The CEO/);
  assert.match(html, /No current or potential resident systems/);
  assert.match(html, /No past resident systems/);
  assert.match(html, /class="report-layout corporation-report-layout"/);
  assert.match(html, /class="report-sidebar"/);
  assert.match(html, /<h2>Recent activity<\/h2>/);
  assert.match(html, /<h2>Structure losses<\/h2>/);
  assert.match(html, /Observed J-space combat may be absent/);
  assert.match(html, /Last active<\/dt><dd>Not yet available<\/dd>/);
});

test("corporation header shows a retained activity date when no exact time is available", () => {
  const html = renderToStaticMarkup(React.createElement(CorporationSearchView, {
    setup, initialCorporationId: 29999999,
    initialReport: {
      corporation_id: 29999999, corporation_name: "Quiet Holders",
      activity_profile: { lookback_days: 90, activity_window: null,
        last_active_at: null, last_active_day: "2026-07-02", top_pilots: [], top_ships: [] },
      current_resident_systems: [], potential_resident_systems: [],
      past_resident_systems: [], possible_past_resident_systems: [], history: [],
    },
  }));
  assert.match(html, /Last active<\/dt><dd>2 Jul 2026 \(day only\)<\/dd>/);
});

test("corporation header and paired top pilots and ships show observed J-space activity", () => {
  const topPilots = Array.from({ length: 12 }, (_, index) => ({
    character_id: 30000000 + index, name: `Pilot ${index + 1}`,
    killmail_count: 24 - index, active_days: 12 - index,
    last_active_at: "2026-11-17T12:00:00Z",
  }));
  const topShips = Array.from({ length: 12 }, (_, index) => ({
    ship_type_id: 10000 + index, name: `Ship ${index + 1}`,
    killmail_count: 30 - index, active_days: 14 - index,
    last_active_at: "2026-11-17T12:00:00Z",
  }));
  const html = renderToStaticMarkup(React.createElement(CorporationSearchView, {
    setup, initialCorporationId: 29999999,
    initialProfile: { corporation_id: 29999999, name: "Active Corp", status: "fresh" },
    initialReport: {
      corporation_id: 29999999, corporation_name: "Active Corp",
      current_resident_systems: [], potential_resident_systems: [],
      past_resident_systems: [], possible_past_resident_systems: [], history: [],
      activity_profile: { lookback_days: 90, last_active_at: "2026-11-17T12:00:00Z", last_active_day: "2026-11-17", activity_window: {
        timezone: "EUTZ", start_hour_utc: 16, end_hour_utc: 22,
        observed_events: 42,
      }, top_pilots: topPilots, top_ships: topShips },
    },
  }));
  const header = html.slice(html.indexOf('class="corporation-hero"'), html.indexOf('</section>', html.indexOf('class="corporation-hero"')));
  assert.match(header, /Timezone<\/dt><dd>EUTZ<\/dd>/);
  assert.match(header, /Typical activity<\/dt><dd>16:00–22:00<\/dd>/);
  assert.match(header, /Last active<\/dt><dd>[^<]+ UTC<\/dd>/);
  assert.match(header, /Timezone, typical activity, and last active use all retained public J-space observations/);
  assert.match(html, /<h2>Top pilots<\/h2>/);
  assert.match(html, /class="corporation-top-activity"[\s\S]*?<h2>Top pilots<\/h2>[\s\S]*?<h2>Top ships<\/h2>/);
  assert.equal((html.match(/class="top-activity-list is-scrollable"/g) ?? []).length, 2);
  assert.match(html, /Last 90 days · Public J-space/);
  assert.ok(html.indexOf("Pilot 1") < html.indexOf("Pilot 2"));
  assert.ok(html.indexOf("Ship 1") < html.indexOf("Ship 2"));
  assert.match(html, /24 killmails/);
  assert.match(html, /30 killmails/);
  assert.match(html, /<a href="\/\?character=30000000">Pilot 1<\/a>/);
  assert.doesNotMatch(html, /zkillboard\.com\/character\/30000000/);
  assert.match(html, /zkillboard\.com\/ship\/10000/);
  assert.doesNotMatch(html, /Pilot 11|Pilot 12|Ship 11|Ship 12/);
  assert.match(styles, /--top-activity-card-height:\s*74px/);
  assert.match(styles, /\.top-activity-list\.is-scrollable\s*\{[^}]*max-height:\s*var\(--top-activity-window-height\)[^}]*overflow-y:\s*auto/s);
  assert.match(styles, /\.top-activity-list li\s*\{[^}]*height:\s*var\(--top-activity-card-height\)/s);
});

test("Friends ranks up to ten shared-killmail corporations after the existing top lists", () => {
  const friends = Array.from({ length: 12 }, (_, index) => ({
    corporation_id: 29997002 + index, name: `Friend ${index + 1}`,
    shared_killmail_count: 24 - index, last_shared_at: "2026-11-17T12:00:00Z",
  }));
  const html = renderToStaticMarkup(React.createElement(CorporationReportSections, { report: {
    corporation_id: 29997001, current_resident_systems: [], potential_resident_systems: [],
    past_resident_systems: [], possible_past_resident_systems: [],
    activity_profile: { lookback_days: 90, top_pilots: [], top_ships: [], friends },
    activity_timeline: { start_day: "2026-11-10", end_day: "2026-11-18", systems: [] },
  } }));
  assert.ok(html.indexOf("<h2>Top ships</h2>") < html.indexOf("<h2>Friends</h2>"));
  assert.ok(html.indexOf("<h2>Friends</h2>") < html.indexOf("<h2>Activity timeline</h2>"));
  const section = html.slice(html.indexOf("<h2>Friends</h2>"), html.indexOf("<h2>Activity timeline</h2>"));
  assert.match(section, /Last 90 days · Public J-space/);
  assert.match(section, /At least 10 shared killmails/);
  assert.match(section, /class="top-activity-list is-scrollable"/);
  assert.match(section, /href="\/\?corporation=29997002"/);
  assert.match(section, /images\.evetech\.net\/corporations\/29997002\/logo/);
  assert.match(section, /24 shared killmails/);
  assert.match(section, /Last shared Nov 17, 2026, 12:00 PM UTC/);
  assert.ok(section.indexOf("Friend 1") < section.indexOf("Friend 2"));
  assert.doesNotMatch(section, /Friend 11|Friend 12/);
});

test("Friends shows an empty state without shared attacker killmails", () => {
  const html = renderToStaticMarkup(React.createElement(CorporationReportSections, { report: {
    corporation_id: 29997001, current_resident_systems: [], potential_resident_systems: [],
    past_resident_systems: [], possible_past_resident_systems: [],
  } }));
  assert.match(html, /<h2>Friends<\/h2>/);
  assert.match(html, /No corporations with at least 10 shared killmails in the last 90 days/);
});

test("corporation profile stays in the header and owned public losses use system feed cards", () => {
  const report = {
    corporation_id: 29992001, corporation_name: "Quiet Holders",
    current_resident_systems: [], potential_resident_systems: [],
    past_resident_systems: [], possible_past_resident_systems: [], history: [],
    recent_activity_as_of: "2026-11-17T12:00:00Z", recent_activity_total: 1,
    recent_activity: [{ killmail_id: 9988101, occurred_at: "2026-11-17T11:00:00Z",
      system_name: "J998001", victim_name: "Visitor", victim_corporation_name: "Visitors",
      ship_name: "Drake", ship_type_id: 24698, final_blow_name: "Holder",
      final_blow_corporation_name: "Quiet Holders", final_blow_ship_name: "Loki", total_value: 12345 }],
    observed_facts: { public_structure_loss_count: 1, structure_losses: [{
      killmail_id: 9988102, occurred_at: "2026-08-01T12:00:00Z",
      system_name: "J998002", owner_corporation_id: 29992001,
      owner_corporation_name: "Quiet Holders", structure_type_id: 35835,
      structure_name: "Athanor", victim_name: null,
      victim_corporation_name: "Quiet Holders", ship_name: "Athanor", ship_type_id: 35835,
      final_blow_name: "Visitor", final_blow_corporation_name: "Visitors",
      final_blow_ship_name: "Loki", total_value: 78900,
    }] },
  };
  const html = renderToStaticMarkup(React.createElement(CorporationSearchView, {
    setup, initialCorporationId: 29992001, initialReport: report,
    initialProfile: { corporation_id: 29992001, name: "Quiet Holders", ticker: "QHLD",
      date_founded: "2020-07-02T02:16:51Z", ceo_name: "The CEO", alliance_name: null,
      member_count: 7, refreshed_at: "2026-11-17T12:00:00Z", status: "fresh" },
  }));
  const header = html.slice(html.indexOf('class="corporation-hero"'), html.indexOf('</section>', html.indexOf('class="corporation-hero"')));
  assert.match(header, /Founded/);
  assert.match(header, /The CEO/);
  assert.match(header, /Public members/);
  assert.doesNotMatch(html, /<h2>Public profile<\/h2>/);
  assert.match(html, /class="report-sidebar[^"]*" aria-label="Activity feeds"/);
  assert.match(html, /LAST 24 HOURS · 1 KILL/);
  assert.match(html, /lost their Drake in J998001/);
  assert.match(html, /href="https:\/\/zkillboard\.com\/kill\/9988101\/"/);
  assert.match(html, /<h2>Structure losses<\/h2>/);
  assert.match(html, /lost their Athanor in J998002/);
  assert.match(html, /href="https:\/\/zkillboard\.com\/kill\/9988102\/"/);
});

test("corporation header shows zKillboard danger and supporting combat facts", () => {
  const html = renderToStaticMarkup(React.createElement(CorporationSearchView, {
    setup, initialCorporationId: 98648714,
    initialProfile: { name: "The Order of Omerta", ticker: "OM7A", status: "fresh" },
    initialCombatProfile: { status: "available", source: "zKillboard", corporation_id: 98648714,
      danger_ratio: 43, snuggly_ratio: 57, avg_gang_size: 17.8, gang_ratio: 91,
      solo_kills: 971, ships_destroyed: 10096, ships_lost: 6438 },
  }));
  const header = html.slice(html.indexOf('class="corporation-hero"'), html.indexOf('</section>', html.indexOf('class="corporation-hero"')));
  assert.match(header, /Dangerous[^<]*43%/);
  assert.match(header, /Snuggly[^<]*57%/);
  assert.match(header, /Average gang size/);
  assert.match(header, /17\.8/);
  assert.match(header, /Solo kills/);
  assert.match(header, /971/);
  assert.match(header, /zKillboard/);
  assert.match(header, /https:\/\/zkillboard\.com\/corporation\/98648714\//);
});

test("unavailable zKillboard stats do not invent a danger percentage", () => {
  const html = renderToStaticMarkup(React.createElement(CorporationSearchView, {
    setup, initialCorporationId: 98648714,
    initialCombatProfile: { status: "unavailable", source: "zKillboard", corporation_id: 98648714 },
  }));
  assert.match(html, /Combat profile unavailable from zKillboard/);
  assert.doesNotMatch(html, /corporation-danger-bar/);
});

test("open corporation polls its public kill feed every ten seconds", async () => {
  const oldWindow = globalThis.window;
  const oldDocument = globalThis.document;
  const oldFetch = globalThis.fetch;
  let timer;
  let interval;
  let cleared = false;
  const requests = [];
  const updates = [];
  globalThis.window = {
    setInterval(callback, milliseconds) { timer = callback; interval = milliseconds; return 9; },
    clearInterval(id) { assert.equal(id, 9); cleared = true; },
  };
  globalThis.document = { hidden: false, addEventListener() {}, removeEventListener() {} };
  globalThis.fetch = async (url, options) => {
    requests.push({ url, options });
    return { ok: true, json: async () => ({ recent_activity: [], recent_activity_total: 0,
      recent_activity_as_of: "2026-11-17T12:00:00Z" }) };
  };
  try {
    const stop = startCorporationFeedPolling(29992001, (update) => updates.push(update));
    assert.equal(interval, 10000);
    await timer();
    assert.deepEqual(requests, [{ url: "/api/v1/corporations/29992001/recent-activity", options: { cache: "no-store" } }]);
    assert.equal(updates[0].recent_activity_as_of, "2026-11-17T12:00:00Z");
    stop();
    assert.equal(cleared, true);
  } finally {
    globalThis.window = oldWindow;
    globalThis.document = oldDocument;
    globalThis.fetch = oldFetch;
  }
});

test("corporation report reuses System Search weekly cells with system links", () => {
  const html = renderToStaticMarkup(React.createElement(CorporationReportSections, {
    report: {
      corporation_id: 29992001, current_resident_systems: [], potential_resident_systems: [],
      past_resident_systems: [], possible_past_resident_systems: [], history: [],
      activity_timeline: {
        start_day: "2026-11-09", end_day: "2026-11-17", systems: [
          { solar_system_id: 31009801, j_name: "J998001", system_url: "/?system=J998001",
            status: "likely_moved_out", active_days: ["2026-11-14"], structure_loss_days: [] },
          { solar_system_id: 31009802, j_name: "J998002", system_url: "/?system=J998002",
            status: "potential_resident", active_days: [], structure_loss_days: ["2026-11-15"],
            owned_structure_loss_days: ["2026-11-15"] },
        ],
      },
    },
  }));
  assert.match(html, /Activity timeline/);
  assert.match(html, /role="columnheader">System/);
  assert.match(html, /Corporation activity by system and week/);
  assert.match(html, /href="\/\?system=J998001"/);
  assert.match(html, /href="\/\?system=J998002"/);
  assert.match(html, /11 Nov 2026 — 17 Nov 2026\n1 active day/);
  assert.match(html, /structure loss observed/);
  assert.doesNotMatch(html, /supporting link/);
  assert.match(html, /Likely Moved Out/);
  assert.match(html, /Potential Resident/);
  assert.doesNotMatch(html, /J998003/);
});

test("corporation with no public activity still shows an empty timeline", () => {
  const html = renderToStaticMarkup(React.createElement(CorporationReportSections, {
    report: {
      corporation_id: 29992002, current_resident_systems: [], potential_resident_systems: [],
      past_resident_systems: [], possible_past_resident_systems: [], history: [],
      activity_timeline: { start_day: "2026-11-09", end_day: "2026-11-17", systems: [] },
    },
  }));
  assert.match(html, /Activity timeline/);
  assert.match(html, /No resident or potential resident systems/);
});

test("system corporation cards open the corporation report", () => {
  const html = renderToStaticMarkup(React.createElement(CorporationIdentity, {
    corporationId: 98648714, name: "The Order of Omerta", alliance: null,
  }));
  assert.match(html, /\?corporation=98648714/);
});
