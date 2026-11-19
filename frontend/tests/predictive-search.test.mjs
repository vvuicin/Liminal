import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import test from "node:test";

import esbuild from "esbuild";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";

const require = createRequire(import.meta.url);
const source = await readFile(new URL("../src/App.tsx", import.meta.url), "utf8");
const compiled = await esbuild.transform(source, { loader: "tsx", format: "cjs", jsx: "automatic" });
const module = { exports: {} };
new Function("require", "module", "exports", compiled.code)(require, module, module.exports);
const { CorporationSearchView, CharacterReportSections, CharacterSearchView, IntelligenceApp, PredictiveSearchForm, RecentInteractionsSection, SearchSuggestionList, SearchResultsView, SystemSearchView, UnifiedSearchResults, resolveSubmittedSearch, internalAppDestination } = module.exports;

test("submitting an exact system or corporation name opens its report", async () => {
  const matches = [
    { kind: "system", id: 31000005, label: "Thera", detail: "ID 31000005", href: "/?system=Thera" },
    { kind: "corporation", id: 98780037, label: "K162 Agency", detail: "ID 98780037", href: "/?corporation=98780037" },
  ];
  const search = async () => ({ ok: true, json: async () => ({ matches, has_more: false }) });
  assert.equal(await resolveSubmittedSearch(" tHeRa ", search), "/?system=Thera");
  assert.equal(await resolveSubmittedSearch("k162 agency", search), "/?corporation=98780037");
});

test("submitting an exact character name or ID opens its report", async () => {
  const match = { kind: "character", id: 90001234, label: "Quiet Pilot", detail: "ID 90001234", href: "/?character=90001234" };
  const search = async () => ({ ok: true, json: async () => ({ matches: [match], has_more: false }) });
  assert.equal(await resolveSubmittedSearch("quiet pilot", search), match.href);
  assert.equal(await resolveSubmittedSearch("90001234", search), match.href);
  const sameName = async () => ({ ok: true, json: async () => ({
    matches: [{ kind: "corporation", id: 98780037, label: "Quiet Pilot", href: "/?corporation=98780037" }, match],
    has_more: false,
  }) });
  assert.equal(await resolveSubmittedSearch("Quiet Pilot", sameName), match.href);
});

test("submitting a unique partial match opens its report and ambiguous input keeps results", async () => {
  const match = { kind: "corporation", id: 98780037, label: "K162 Agency", detail: "ID 98780037", href: "/?corporation=98780037" };
  const unique = async () => ({ ok: true, json: async () => ({ matches: [match], has_more: false }) });
  const ambiguous = async () => ({ ok: true, json: async () => ({ matches: [match, { ...match, id: 2, label: "K162'S", href: "/?corporation=2" }], has_more: false }) });
  assert.equal(await resolveSubmittedSearch("K162 Ag", unique), match.href);
  assert.equal(await resolveSubmittedSearch("k1", ambiguous), "/?q=k1");
});

test("submitting a six-digit J-code without J opens its system report", async () => {
  const system = { kind: "system", id: 31002119, label: "J211908", detail: "ID 31002119", href: "/?system=J211908" };
  const corporation = { kind: "corporation", id: 29990001, label: "211908 Trading", detail: "ID 29990001", href: "/?corporation=29990001" };
  const search = async () => ({ ok: true, json: async () => ({ matches: [system, corporation], has_more: false }) });
  assert.equal(await resolveSubmittedSearch("211908", search), system.href);
});

test("corporation suggestions show selectable prefix results and a narrowing hint", () => {
  const html = renderToStaticMarkup(React.createElement(SearchSuggestionList, {
    id: "entity-search-suggestions", label: "Search suggestions", activeIndex: 0,
    suggestions: [
      { kind: "corporation", id: 98780037, label: "K162 Agency", detail: "ID 98780037", href: "/?corporation=98780037" },
      { kind: "corporation", id: 98466542, label: "K162'S", detail: "[KI62] · ID 98466542", href: "/?corporation=98466542" },
    ], hasMore: true, onActivate() {}, onSelect() {},
  }));
  assert.match(html, /role="listbox"/);
  assert.match(html, /role="option"[^>]*aria-selected="true"/);
  assert.match(html, /href="\/\?corporation=98780037"/);
  assert.match(html, /K162 Agency/);
  assert.match(html, /K162&#x27;S/);
  assert.match(html, /Keep typing to narrow results/);
});

test("clicking a suggestion keeps it mounted through blur and selects it", () => {
  const suggestion = { kind: "corporation", id: 98780037, label: "K162 Agency", detail: "ID 98780037", href: "/?corporation=98780037" };
  let selected = null;
  const list = SearchSuggestionList({ id: "corporation-suggestions", label: "Corporation suggestions",
    suggestions: [suggestion], activeIndex: -1, hasMore: false, onActivate() {}, onSelect(value) { selected = value; } });
  const option = list.props.children[0][0];
  let mouseDownPrevented = false;
  option.props.onMouseDown({ preventDefault() { mouseDownPrevented = true; } });
  assert.equal(mouseDownPrevented, true);
  let clickPrevented = false;
  option.props.onClick({ preventDefault() { clickPrevented = true; } });
  assert.equal(clickPrevented, true);
  assert.deepEqual(selected, suggestion);
});

test("one keyboard-accessible field appears on both report types without tabs", () => {
  for (const view of [CorporationSearchView, CharacterSearchView, SearchResultsView, SystemSearchView]) {
    const html = renderToStaticMarkup(React.createElement(view, { setup: { candidate_ruleset: null } }));
    assert.match(html, /id="entity-search"/);
    assert.match(html, /aria-label="Search systems, corporations, and characters"/);
    assert.match(html, /aria-autocomplete="list"/);
    assert.doesNotMatch(html, /search-mode-link/);
  }
});

test("mixed search results identify their type and link to each report", () => {
  const html = renderToStaticMarkup(React.createElement(UnifiedSearchResults, {
    matches: [
      { kind: "system", id: 31000005, label: "Thera", detail: "ID 31000005", href: "/?system=Thera" },
      { kind: "corporation", id: 29990001, label: "The Wanderers", detail: "[THW] · ID 29990001", href: "/?corporation=29990001" },
    ], hasMore: false, lookupStatus: "local",
  }));
  assert.match(html, /System/);
  assert.match(html, /Corporation/);
  assert.match(html, /href="\/\?system=Thera"/);
  assert.match(html, /href="\/\?corporation=29990001"/);
});

test("a selected corporation name fills its search field", () => {
  const html = renderToStaticMarkup(React.createElement(CorporationSearchView, {
    setup: { candidate_ruleset: null },
    initialCorporationId: 98780037,
    initialReport: { corporation_name: "K162 Agency", current_resident_systems: [], potential_resident_systems: [],
      past_resident_systems: [], possible_past_resident_systems: [], history: [] },
    initialProfile: { name: "K162 Agency", ticker: "K162", status: "fresh" },
  }));
  assert.match(html, /id="entity-search"[^>]*value="K162 Agency"/);
});

test("character report shows public identity, employment provenance, direct residency and losses", () => {
  const episode = { solar_system_id: 31009991, j_name: "J900001", system_url: "/?system=J900001",
    status: "current_resident", valid_from: "2026-01-01T00:00:00Z", valid_to: null,
    last_observed_at: "2026-11-18T20:00:00Z", confidence: 0.8, config_version: "character-history-v1", evidence: {} };
  const report = { character_id: 90009991, character_name: "Quiet Pilot", history_cutoff: "2025-11-19",
    residency_rule: "character-history-v1", current_resident_systems: [episode], past_resident_systems: [], history: [episode],
    activity_profile: { lookback_days: 90, last_active_at: "2026-11-18T20:00:00Z", last_active_day: "2026-11-18",
      activity_window: { timezone: "EUTZ", start_hour_utc: 17, end_hour_utc: 23, observed_events: 22 },
      top_ships: [], friends: [] },
    activity_timeline: { start_day: "2025-11-19", end_day: "2026-11-19", systems: [
      { solar_system_id: 31009991, j_name: "J900001", system_url: "/?system=J900001", status: "current_resident", active_days: ["2026-11-18"], structure_loss_days: [] }] },
    recent_activity: [{ killmail_id: 1234, occurred_at: "2026-11-19T10:00:00Z", system_name: "J900001",
      victim_name: "Quiet Pilot", victim_corporation_name: "Current Corp", ship_name: "Ship", ship_type_id: 9001,
      final_blow_name: "Other Pilot", final_blow_corporation_name: "Enemy", final_blow_ship_name: "Ship", total_value: null, is_loss: true }],
    recent_activity_total: 1, recent_activity_as_of: "2026-11-19T12:00:00Z" };
  const profile = { character_id: 90009991, name: "Quiet Pilot", birthday: "2020-01-01T00:00:00Z",
    corporation_id: 29999991, corporation_name: "Current Corp", alliance_id: null, alliance_name: null,
    is_ceo: true, status: "fresh", source: "CCP ESI" };
  const employment = { character_id: 90009991, status: "fresh", history_cutoff: "2025-11-19",
    source: "CCP ESI corporation history", entries: [{ corporation_id: 29999991, corporation_name: "Current Corp",
      valid_from: "2026-06-01T00:00:00Z", valid_to: null, source: "CCP ESI corporation history", window_limited: false, is_deleted: false }] };
  const html = renderToStaticMarkup(React.createElement(CharacterSearchView, { setup: { candidate_ruleset: null },
    initialCharacterId: 90009991, initialReport: report, initialProfile: profile, initialEmployment: employment }));
  assert.match(html, /Quiet Pilot/);
  assert.match(html, /CEO/);
  assert.match(html, /CCP ESI corporation history/);
  assert.match(html, /J900001/);
  assert.match(html, /Loss ·/);
  assert.doesNotMatch(html, /structure loss observed: owned by this corporation/);
});

test("character routes stay inside the mounted app and Back can restore the prior search", () => {
  assert.equal(internalAppDestination("/?character=90009991", "http://localhost:3000/?q=quiet"),
    "http://localhost:3000/?character=90009991");
  const html = renderToStaticMarkup(React.createElement(IntelligenceApp,
    { setup: { candidate_ruleset: null }, routeSearch: "?character=90009991" }));
  assert.match(html, /Character · public profile/);
  assert.match(html, /id="entity-search"/);
});

test("character Friends shows pilots beside Top ships with matching report cards", () => {
  const report = {
    current_resident_systems: [], past_resident_systems: [],
    activity_profile: { lookback_days: 90,
      top_ships: [{ ship_type_id: 9001, name: "Test Ship", killmail_count: 12,
        active_days: 4, last_active_at: "2026-11-19T10:00:00Z" }],
      friends: [{ character_id: 90009997, name: "Shared Pilot", shared_killmail_count: 11,
        last_shared_at: "2026-11-19T10:00:00Z" }],
    },
  };
  const html = renderToStaticMarkup(React.createElement(CharacterReportSections, { report, employment: null }));
  const paired = html.slice(html.indexOf('class="corporation-top-activity"'));
  assert.match(paired, /<h2>Friends<\/h2>[\s\S]*?<h2>Top ships<\/h2>/);
  assert.match(paired, /href="\/\?character=90009997"/);
  assert.match(paired, /images\.evetech\.net\/characters\/90009997\/portrait/);
  assert.match(paired, /11 shared killmails/);
  assert.match(paired, /1 PILOT/);
  assert.doesNotMatch(paired, /1 CORPORATION/);
});

test("NPC corporations are omitted from character employment and killmail display", () => {
  const profile = { character_id: 90009991, name: "Academy Pilot", birthday: null,
    corporation_id: 1000175, corporation_name: "Federal Navy Academy", alliance_id: null,
    alliance_name: null, is_ceo: false, status: "fresh", source: "CCP ESI" };
  const hero = renderToStaticMarkup(React.createElement(CharacterSearchView,
    { setup: { candidate_ruleset: null }, initialCharacterId: 90009991, initialProfile: profile }));
  assert.match(hero, /Current corporation<\/dt><dd>NPC Corporation<\/dd>/);
  assert.doesNotMatch(hero, /Federal Navy Academy/);
  const report = { current_resident_systems: [], past_resident_systems: [],
    activity_profile: { lookback_days: 90, top_ships: [], friends: [] } };
  const employment = { status: "fresh", entries: [
    { corporation_id: 1000175, corporation_name: "Federal Navy Academy",
      valid_from: "2026-01-01T00:00:00Z", valid_to: "2026-06-01T00:00:00Z",
      source: "CCP ESI corporation history", window_limited: false, is_deleted: false },
    { corporation_id: 29999991, corporation_name: "Player Corp",
      valid_from: "2026-06-01T00:00:00Z", valid_to: null,
      source: "CCP ESI corporation history", window_limited: false, is_deleted: false },
  ] };
  const history = renderToStaticMarkup(React.createElement(CharacterReportSections, { report, employment }));
  assert.match(history, /Player Corp/);
  assert.match(history, /1 RECORDED/);
  assert.doesNotMatch(history, /Federal Navy Academy/);
  assert.doesNotMatch(history, /\?corporation=1000175/);
  const feed = renderToStaticMarkup(React.createElement(RecentInteractionsSection, {
    interactions: [{ killmails: [{ killmail_id: 1, occurred_at: "2026-11-19T10:00:00Z",
      victim_name: "Academy Pilot", victim_corporation_name: "Federal Navy Academy", victim_corporation_id: 1000175,
      ship_name: "Shuttle", ship_type_id: null, final_blow_name: "Other Pilot",
      final_blow_corporation_name: "Player Corp", final_blow_corporation_id: 29999991,
      final_blow_ship_name: "Ship", total_value: null },
      { killmail_id: 2, occurred_at: "2026-11-19T11:00:00Z",
        victim_name: "Player Pilot", victim_corporation_name: "Player Corp", victim_corporation_id: 29999991,
        ship_name: "Shuttle", ship_type_id: null, final_blow_name: "Academy Pilot",
        final_blow_corporation_name: "Federal Navy Academy", final_blow_corporation_id: 1000175,
        final_blow_ship_name: "Ship", total_value: null }] }], asOf: "2026-11-19T12:00:00Z",
  }));
  assert.match(feed, /Killmail 1/);
  assert.match(feed, /Killmail 2/);
  assert.match(feed, /Player Corp/);
  assert.doesNotMatch(feed, /Federal Navy Academy|NPC Corp/);
});
