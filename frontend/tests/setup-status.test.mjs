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
  App, CandidateCard, HistoricalResidentCard, PossiblePastResidentCard, StructureLossesSection, IntelligenceApp, CorporationIdentity,
  ReadyApp, HeaderUpdateStatus, RecentInteractionsSection, ResidencyActivityTimeline, ResultGrid, SolarSystemMap, SystemIdentity, activityTimelineStatuses, projectCelestialLayout,
  AboutModal, SiteFooter, startRecentFeedPolling, relativeTime,
  TranquilityStatusBadge, fetchTranquilityStatus, internalAppDestination,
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

function candidate(overrides = {}) {
  return {
    corporation_id: 98648714, corporation_name: "The Order of Omerta", score: 88,
    confidence: .91, alliance: null, disposition: "resident_candidate",
    active_days: 8, active_weeks: 5, unique_pilots: 12, local_losses: 4, coverage: .95,
    persistence: { active_days_required: 6, active_weeks_required: 5, last_active_day: "2026-11-14", days_since_last_active: 1, max_inactive_gap_days: 7, active_days_last_14: 4 },
    last_active_at: null,
    resident_conflict: { opposing_events: 0, opposing_days: 0, conflict_share: 0, filter_applied: false },
    eviction_assessment: { status: null, confidence: null, last_assessed_at: null },
    limitations: { coverage_below_recommended: false, absence_is_not_evidence_of_absence: true },
    computed_at: "2026-11-15T12:00:00Z", activity_window: null,
    ...overrides,
  };
}

test("occupancy shows only residency even when a legacy assessment is present", () => {
  const html = renderToStaticMarkup(React.createElement(CandidateCard, {
    candidate: candidate({ eviction_assessment: { status: "possible_eviction", confidence: .6, last_assessed_at: "2026-11-16" } }),
    kind: "resident",
  }));
  assert.match(html, /candidate-kicker">Resident<\/p>/);
  assert.doesNotMatch(html, /Eviction|Evicted|eviction/);
});

test("returned residents do not show a historical eviction as today's assessment", () => {
  const html = renderToStaticMarkup(React.createElement(CandidateCard, {
    candidate: candidate({ eviction_assessment: { status: "likely_evicted", confidence: .8, last_assessed_at: "2026-11-16" } }),
    kind: "resident",
  }));
  assert.match(html, /Resident/);
  assert.doesNotMatch(html, /Likely Evicted/);
});

test("unclassified timeline corporations remain represented by their activity", () => {
  const html = renderToStaticMarkup(React.createElement(ResidencyActivityTimeline, {
    timeline: {start_day:"2025-11-17",end_day:"2026-11-16",corporations:[
      {corporation_id:1,corporation_name:"Unknown tower owner",active_days:[],structure_loss_days:["2026-01-05"]},
    ]}, statuses:new Map(),
  }));
  assert.match(html, /Unknown tower owner/);
  assert.match(html, /structure loss observed/);
});

test("recent kill times retain minute precision", () => {
  const now = Date.parse("2026-11-15T12:00:00Z");
  assert.equal(relativeTime("2026-11-15T11:13:00Z", now), "47 minutes ago");
  assert.equal(relativeTime("2026-11-15T07:13:00Z", now), "4h 47m ago");
});

test("first installation hides search while database setup runs", () => {
  const html = renderToStaticMarkup(React.createElement(App));
  assert.match(html, /Preparing database/);
  assert.doesNotMatch(html, /entity-search/);
});

test("live catch-up progress identifies global feed checks", () => {
  const html = renderToStaticMarkup(React.createElement(HeaderUpdateStatus, {
    setup: { candidate_ruleset: null, total_checkpoints: 0, completed_checkpoints: 0 },
    status: { live_phase: "updating", archive_phase: "current",
              live_completed: 100, live_total: 1000 },
  }));
  assert.match(html, /Checking live feed/);
  assert.match(html, /100 \/ 1000 feed events checked/);
});

test("footer shows status, EVE identity, and About in that order", async () => {
  const footerHtml = renderToStaticMarkup(React.createElement(SiteFooter));
  assert.match(footerHtml, /Tranquility/);
  assert.match(footerHtml, /Checking status/);
  assert.match(footerHtml, /Wormhole Intel for/);
  assert.match(footerHtml, /src="\/eve-online-logo\.svg" alt="EVE Online"/);
  assert.match(footerHtml, />About<\/button>/);
  assert.ok(footerHtml.indexOf("Tranquility") < footerHtml.indexOf("Wormhole Intel for"));
  assert.ok(footerHtml.indexOf("Wormhole Intel for") < footerHtml.indexOf(">About</button>"));

  const logo = await readFile(new URL("../public/eve-online-logo.svg", import.meta.url), "utf8");
  assert.match(logo, /<svg /);
});

test("About opens the existing explanation and source links", () => {
  const html = renderToStaticMarkup(React.createElement(AboutModal, { onClose() {} }));
  assert.match(html, /role="dialog"/);
  assert.match(html, /How Liminal works/);
  assert.match(html, /EVE Ref/);
  assert.match(html, /Anoik\.is/);
  assert.match(html, /No official affiliation or endorsement/);
});

test("footer status distinguishes online, VIP, offline, and unavailable results", () => {
  const online = renderToStaticMarkup(React.createElement(TranquilityStatusBadge, {
    status: { status: "online", players: 12345 },
  }));
  const onlineWithoutCount = renderToStaticMarkup(React.createElement(TranquilityStatusBadge, {
    status: { status: "online", players: null },
  }));
  const vip = renderToStaticMarkup(React.createElement(TranquilityStatusBadge, {
    status: { status: "vip", players: 4 },
  }));
  const offline = renderToStaticMarkup(React.createElement(TranquilityStatusBadge, {
    status: { status: "offline", players: null },
  }));
  const unavailable = renderToStaticMarkup(React.createElement(TranquilityStatusBadge, {
    status: { status: "unavailable", players: null },
  }));

  assert.match(online, /Online - 12,345 players/);
  assert.match(onlineWithoutCount, />Online</);
  assert.doesNotMatch(onlineWithoutCount, /0 players/);
  assert.ok(online.indexOf("Tranquility") < online.indexOf("tranquility-dot"));
  assert.ok(online.indexOf("tranquility-dot") < online.indexOf("Online -"));
  assert.match(vip, /VIP mode - 4 players/);
  assert.match(offline, /Offline/);
  assert.match(offline, /is-offline/);
  assert.match(unavailable, /Status unavailable/);
  assert.doesNotMatch(unavailable, /Offline/);
});

test("footer status loading treats a failed request as unavailable", async () => {
  const available = await fetchTranquilityStatus(async () => ({
    ok: true,
    json: async () => ({ status: "online", players: 12345 }),
  }));
  const unavailable = await fetchTranquilityStatus(async () => { throw new Error("ESI unreachable"); });
  const offline = await fetchTranquilityStatus(async () => ({
    ok: true,
    json: async () => ({ status: "offline", players: null }),
  }));
  const onlineWithoutCount = await fetchTranquilityStatus(async () => ({
    ok: true,
    json: async () => ({ status: "online", players: null }),
  }));
  assert.deepEqual(available, { status: "online", players: 12345 });
  assert.deepEqual(onlineWithoutCount, { status: "online", players: null });
  assert.deepEqual(offline, { status: "offline", players: null });
  assert.deepEqual(unavailable, { status: "unavailable", players: null });
});

test("browser tab uses the PNG supplied in the design folder", async () => {
  const index = await readFile(new URL("../index.html", import.meta.url), "utf8");
  assert.match(index, /<link rel="icon" type="image\/png" sizes="50x50" href="\/favicon\.png\?v=4"/);
  assert.doesNotMatch(index, /image\/svg\+xml/);

  const sourceFavicon = await readFile(new URL("../../design/favicon.png", import.meta.url));
  const publicFavicon = await readFile(new URL("../public/favicon.png", import.meta.url));
  assert.deepEqual(publicFavicon, sourceFavicon);
});

test("a later history replay keeps ready reports and search usable", () => {
  const setup = {
    phase: "ready", message: "Database ready", completed_days: 365,
    required_days: 365, active_ruleset: "legacy",
    candidate_ruleset: "history-next", history_phase: "running",
    completed_checkpoints: 12, total_checkpoints: 53, history_error: null,
  };
  const html = renderToStaticMarkup(React.createElement(ReadyApp, {
    setup, status: { phase: "current", live_phase: "current", archive_phase: "current",
      live_completed: 0, live_total: 0, archive_completed: 0, archive_total: 0 },
    routeSearch: "?live=1",
  }));
  assert.match(html, /Recent combat across J-space/);
  assert.match(html, /masthead-search/);
  assert.match(html, /Rebuilding residency history/);
  assert.match(html, /12 \/ 53/);
  assert.match(html, /<progress/);
});

test("header distinguishes live catch-up, archive work, delay and current state", () => {
  const setup = { candidate_ruleset: null };
  const base = { phase: "current", live_phase: "current", archive_phase: "current",
    live_completed: 0, live_total: 0, archive_completed: 0, archive_total: 0 };
  const html = (status) => renderToStaticMarkup(React.createElement(HeaderUpdateStatus, { setup, status }));
  assert.match(html(null), /Checking live updates/);
  assert.equal(html(base), "");
  assert.match(html({ ...base, phase: "updating", live_phase: "updating", live_completed: 50, live_total: 100 }), /Checking live feed[\s\S]*<progress[^>]*value="50"[^>]*max="100"/);
  assert.match(html({ ...base, phase: "updating", archive_phase: "updating", archive_completed: 2, archive_total: 7 }), /Reconciling daily archives[\s\S]*2 \/ 7/);
  assert.match(html({ ...base, phase: "delayed", live_phase: "delayed" }), /Live updates delayed/);
});

test("ready search view does not render an empty-state filler section", () => {
  const html = renderToStaticMarkup(React.createElement(IntelligenceApp, {
    setup: {
      phase: "ready", message: "Database ready", completed_days: 365,
      required_days: 365, active_ruleset: "history-current",
      candidate_ruleset: null, history_phase: "ready",
      completed_checkpoints: 53, total_checkpoints: 53, history_error: null,
    },
  }));

  assert.match(html, /entity-search/);
  assert.doesNotMatch(html, /empty-state|AWAITING TARGET|Enter a wormhole system/);
});

test("ready search view uses a centered landing search", () => {
  const html = renderToStaticMarkup(React.createElement(IntelligenceApp, {
    setup: {
      phase: "ready", message: "Database ready", completed_days: 365,
      required_days: 365, active_ruleset: "history-current",
      candidate_ruleset: null, history_phase: "ready",
      completed_checkpoints: 53, total_checkpoints: 53, history_error: null,
    },
  }));

  assert.match(html, /alt="Liminal"/);
  assert.match(html, /aria-label="Search systems, corporations, and characters"/);
  assert.match(html, /liminal-crosshair\.svg[^>]*\/>SEARCH/);
  assert.match(html, /class="landing-search"/);
  assert.match(html, /class="brand landing-brand"/);
  assert.match(html, /class="landing-search-form"/);
  assert.doesNotMatch(html, /class="masthead"/);
  assert.doesNotMatch(html, /J-SPACE · PUBLIC COMBAT INTELLIGENCE|LIVE · OBSERVATION|SYSTEM · RESIDENCY SCAN|J-CODE \/ NAMED SYSTEM|QUICK·SCAN/);

  const setupHtml = renderToStaticMarkup(React.createElement(App));
  assert.doesNotMatch(setupHtml, /J-SPACE · PUBLIC COMBAT INTELLIGENCE|BUILDING DATABASE/);
});

test("a direct system link starts with the report masthead while its data loads", () => {
  const oldWindow = globalThis.window;
  globalThis.window = { location: { search: "?system=Thera" } };
  try {
    const html = renderToStaticMarkup(React.createElement(IntelligenceApp, {
      setup: {
        phase: "ready", message: "Database ready", completed_days: 365,
        required_days: 365, active_ruleset: "history-current",
        candidate_ruleset: null, history_phase: "ready",
        completed_checkpoints: 53, total_checkpoints: 53, history_error: null,
      },
    }));
    assert.match(html, /class="masthead"/);
    assert.match(html, /id="entity-search"[^>]*value="Thera"/);
    assert.doesNotMatch(html, /landing-shell|landing-search/);
  } finally {
    globalThis.window = oldWindow;
  }
});

test("client-side navigation selects the new system route before its report loads", () => {
  const oldWindow = globalThis.window;
  globalThis.window = { location: { search: "?corporation=98807291" } };
  try {
    const html = renderToStaticMarkup(React.createElement(IntelligenceApp, {
      setup: {
        phase: "ready", message: "Database ready", completed_days: 365,
        required_days: 365, active_ruleset: "history-current",
        candidate_ruleset: null, history_phase: "ready",
        completed_checkpoints: 53, total_checkpoints: 53, history_error: null,
      },
      routeSearch: "?system=J211908",
    }));
    assert.match(html, /class="masthead"/);
    assert.match(html, /id="entity-search"[^>]*value="J211908"/);
    assert.doesNotMatch(html, /landing-shell|landing-search|Corporation · public profile/);
  } finally {
    globalThis.window = oldWindow;
  }
});

test("client-side navigation selects the new corporation route before its report loads", () => {
  const oldWindow = globalThis.window;
  globalThis.window = { location: { search: "?system=J211908" } };
  try {
    const html = renderToStaticMarkup(React.createElement(IntelligenceApp, {
      setup: {
        phase: "ready", message: "Database ready", completed_days: 365,
        required_days: 365, active_ruleset: "history-current",
        candidate_ruleset: null, history_phase: "ready",
        completed_checkpoints: 53, total_checkpoints: 53, history_error: null,
      },
      routeSearch: "?corporation=98807291",
    }));
    assert.match(html, /class="corporation-hero"/);
    assert.match(html, /ID 98807291/);
    assert.doesNotMatch(html, /landing-shell|landing-search|setup-panel/);
  } finally {
    globalThis.window = oldWindow;
  }
});

test("internal navigation accepts every report kind through the shared app route", () => {
  const current = "http://localhost:3000/?system=J211908";
  assert.equal(internalAppDestination("/?corporation=98807291", current),
    "http://localhost:3000/?corporation=98807291");
  assert.equal(internalAppDestination("/?character=12345678", current),
    "http://localhost:3000/?character=12345678");
  assert.equal(internalAppDestination("/", current), "http://localhost:3000/");
  assert.equal(internalAppDestination("https://zkillboard.com/kill/1/", current), null);
  assert.equal(internalAppDestination("/api/v1/setup-status", current), null);
});

test("system reports omit the extended system reference section", () => {
  assert.doesNotMatch(source, /<ReferenceSection reference=\{report\.reference\} \/>/);
});

test("landing search centers the logo above the search controls", () => {
  const html = renderToStaticMarkup(React.createElement(IntelligenceApp, {
    setup: {
      phase: "ready", message: "Database ready", completed_days: 365,
      required_days: 365, active_ruleset: "history-current",
      candidate_ruleset: null, history_phase: "ready",
      completed_checkpoints: 53, total_checkpoints: 53, history_error: null,
    },
  }));
  const landingStart = html.indexOf('class="landing-search"');
  const brand = html.indexOf('class="brand landing-brand"');
  const searchControl = html.indexOf('id="entity-search"');

  assert.ok(landingStart < brand && brand < searchControl);
  assert.doesNotMatch(html, /class="search-hero"/);
});

test("landing search centers the form without changing reported-page masthead alignment", () => {
  assert.match(styles, /\.landing-search {[^}]*place-items: center/s);
  assert.match(styles, /\.landing-search-form {[^}]*width: min\(100%, 680px\)/s);
  assert.match(styles, /\.landing-search-form button \{ display: inline-flex;/);
  assert.match(styles, /\.masthead-search \{ margin-left: auto;/);
});

test("system reports omit the telemetry readout strip", () => {
  assert.doesNotMatch(source, /className="system-readout"/);
});

test("occupancy combines resident confidence levels before past residents", () => {
  assert.match(source, /<h2>Occupancy<\/h2>/);
  assert.match(source, /<h2>Past residents<\/h2>/);
  assert.doesNotMatch(source, /<h2>Likely residents<\/h2>|<h2>Recorded residents<\/h2>|<h2>Potential residents<\/h2>/);
  assert.ok(source.indexOf("<h2>Occupancy</h2>") < source.indexOf("<h2>Past residents</h2>"));
  assert.match(source, /const pastResidents = report\?\.past_residents \?\? \[\]/);
  assert.match(source, /const displayedResidents = report\?\.current_likely_residents \?\? \[\];/);
  assert.match(source, /const displayedPotentialResidents = report\?\.potential_residents \?\? \[\];/);
  assert.doesNotMatch(source, /RESIDENT_LIMIT|VISITOR_LIMIT|current_likely_residents\.slice|potential_residents\.slice/);
});

test("system design places the timeline beside the system overview and keeps all residency categories", () => {
  assert.match(source, /className="system-overview"[\s\S]*?<SystemIdentity[\s\S]*?<ResidencyActivityTimeline/);
  assert.match(source, /<div className="report-layout system-results-layout">/);
  assert.match(source, /<div className="report-main">[\s\S]*?<h2>Occupancy<\/h2>[\s\S]*?<h2>Past residents<\/h2>[\s\S]*?<h2>Possible past residents<\/h2>/);
  assert.match(source, /<h2>Previously resided<\/h2>[\s\S]*?possible_past_resident_systems[\s\S]*?<CorporationTopPilotsSection[\s\S]*?<CorporationActivityTimeline/s);
  assert.match(source, /<aside className="report-sidebar" aria-label="Activity feeds">[\s\S]*?<RecentInteractionsSection[\s\S]*?<StructureLossesSection[\s\S]*?<\/aside>/);
  assert.match(styles, /\.report-layout \{[^}]*grid-template-columns: minmax\(0, 2fr\) minmax\(280px, 1fr\)/);
  assert.match(styles, /\.report-sidebar \{[^}]*position: absolute[^}]*inset: 0 0 0 auto[^}]*height: auto[^}]*overflow: hidden/s);
  assert.match(styles, /\.report-sidebar \{[^}]*width: calc\(\(100% - 24px\) \/ 3\)/s);
  assert.match(styles, /\.report-sidebar \.live-feed-list \{[^}]*grid-template-columns: 1fr/);
  assert.match(styles, /\.report-sidebar \.live-kill \{[^}]*min-height: 96px/);
});

test("sidebar activity feeds use available height before scrolling", () => {
  assert.match(source, /<aside className="report-sidebar" aria-label="Activity feeds">/g);
  assert.match(styles, /\.report-sidebar \{[^}]*display: flex;[^}]*flex-direction: column;/);
  assert.match(styles, /\.report-sidebar \.section-block \{[^}]*flex: 0 0 auto;/);
  assert.match(styles, /\.report-sidebar \.section-block:has\(\.live-feed-list\.is-scrollable\) \{ flex: 0 1 auto; \}/);
  assert.match(styles, /\.report-sidebar \.live-feed-list \{[^}]*flex: 0 1 auto;/);
  assert.doesNotMatch(styles, /\.report-sidebar\.activity-feeds-flow \.visitors \.live-feed-list\.is-scrollable \{ max-height:/);
});

test("activity timeline uses corporation residency labels", () => {
  const statuses = activityTimelineStatuses({
    possible_past_residents: [{ corporation_id: 1 }],
    past_residents: [
      { corporation_id: 2, status: "likely_moved_out" },
      { corporation_id: 3, status: "likely_evicted" },
    ],
    eviction_events: [{ affected_corporation_id: 5, status: "likely_evicted" }],
    potential_residents: [candidate({ corporation_id: 6 })],
    current_likely_residents: [candidate({ corporation_id: 7 })],
  });

  assert.deepEqual([...statuses.entries()], [
    [1, "Possible Past Resident"], [2, "Likely Moved Out"], [3, "Past Resident"],
    [6, "Potential Resident"], [7, "Resident"],
  ]);
});

test("activity timeline omits the status column while retaining corporation activity", () => {
  const html = renderToStaticMarkup(React.createElement(ResidencyActivityTimeline, {
    timeline: {
      start_day: "2026-11-10", end_day: "2026-11-16",
      corporations: [{ corporation_id: 1, corporation_name: "Resident Corp", active_days: ["2026-11-12"], structure_loss_days: [] }],
    },
    statuses: new Map([[1, "Resident"]]),
  }));

  assert.match(html, /Corporation/);
  assert.match(html, /Resident Corp/);
  assert.match(html, /href="https:\/\/zkillboard\.com\/corporation\/1\/"/);
  assert.doesNotMatch(html, /role="columnheader">Status|class="activity-status"|>Resident</);
});

function cardStatus(Component, props) {
  const html = renderToStaticMarkup(React.createElement(Component, props));
  return html.match(/class="candidate-kicker">(.*?)<\/p>/s)[1].replace(/<[^>]*>/g, "");
}

test("occupancy cards and timeline share their complete current labels", () => {
  for (const [kind, eviction, expected] of [
    ["resident", null, "Resident"],
    ["potential", null, "Potential Resident"],
    ["resident", "possible_eviction", "Resident"],
    ["potential", "possible_eviction", "Potential Resident"],
    ["resident", "likely_evicted", "Resident"],
  ]) {
    const row = candidate({ eviction_assessment: { status: eviction } });
    const statuses = activityTimelineStatuses({
      possible_past_residents: [], past_residents: [], eviction_events: [],
      current_likely_residents: kind === "resident" ? [row] : [],
      potential_residents: kind === "potential" ? [row] : [],
    });
    assert.equal(cardStatus(CandidateCard, { candidate: row, kind }), expected);
    assert.equal(statuses.get(row.corporation_id), expected);
  }
});

test("potential residents retain the resident card anatomy and show precise recent activity", () => {
  const lastActiveAt = new Date(Date.now() - (2 * 60 + 5) * 60 * 1000).toISOString();
  const html = renderToStaticMarkup(React.createElement(CandidateCard, {
    candidate: candidate({
      activity_window: null,
      last_active_at: lastActiveAt,
      persistence: { active_days_required: 6, active_weeks_required: 4, last_active_day: "2026-11-16", days_since_last_active: 0, max_inactive_gap_days: 0, active_days_last_14: 1 },
    }),
    kind: "potential",
  }));

  assert.match(html, /candidate-kicker">Potential Resident/);
  assert.match(html, /<dt>Timezone<\/dt><dd>Not yet available<\/dd>/);
  assert.match(html, /<dt>Typical activity<\/dt><dd>Not yet available<\/dd>/);
  assert.match(html, /<dt>Last active in system<\/dt><dd>2h 5m ago<\/dd>/);
  assert.doesNotMatch(styles, /\.candidate-card\.potential::before|\.candidate-card\.potential \.status-square/);
});

test("past cards and timeline agree even when an older eviction event exists", () => {
  for (const [status, expected] of [
    ["likely_moved_out", "Likely Moved Out"],
    ["likely_evicted", "Past Resident"],
    ["historical_last_observed", "Recorded"],
  ]) {
    const row = { corporation_id: 1, corporation_name: "Former local", status,
      confidence: .8, valid_from: "2026-01-01", valid_to: "2026-02-01" };
    const statuses = activityTimelineStatuses({
      possible_past_residents: [], past_residents: [row],
      eviction_events: [{ affected_corporation_id: 1, status: "likely_evicted" }],
      current_likely_residents: [], potential_residents: [],
    });
    assert.equal(cardStatus(HistoricalResidentCard, { resident: row }), expected);
    assert.equal(statuses.get(1), expected);
  }
  const possible = { corporation_id: 2, corporation_name: "Uncertain owner", structure_loss_count: 1,
    tier_1_losses: 1, tier_2_losses: 0, first_loss_at: "2026-01-01", last_loss_at: "2026-01-01" };
  const statuses = activityTimelineStatuses({ possible_past_residents: [possible], past_residents: [],
    eviction_events: [], current_likely_residents: [], potential_residents: [] });
  assert.equal(cardStatus(PossiblePastResidentCard, { resident: possible }), "Possible Past Resident");
  assert.equal(statuses.get(2), "Possible Past Resident");
});

test("past resident cards retain the resident-card anatomy and show their last active date", () => {
  const html = renderToStaticMarkup(React.createElement(HistoricalResidentCard, {
    resident: {
      corporation_id: 1, corporation_name: "Former local", status: "likely_moved_out",
      confidence: .8, valid_from: "2026-01-01", valid_to: "2026-02-01", last_active_at: "2026-02-03",
    },
  }));

  assert.match(html, /class="candidate-card historical-resident result-card"/);
  assert.match(html, /<dt>Resident until<\/dt><dd>3 Feb 2026<\/dd>/);
  assert.match(html, /class="result-card-image corporation-logo"/);
  assert.match(styles, /\.historical-resident \.evidence-grid \{ grid-template-columns: minmax\(0, 1fr\); \}/);
  assert.doesNotMatch(html, /class="status-square"|class="confidence"|First confirmed|Last confirmed/);
});

test("past resident cards fall back to their final episode date when no last activity timestamp is available", () => {
  const html = renderToStaticMarkup(React.createElement(HistoricalResidentCard, {
    resident: {
      corporation_id: 1, corporation_name: "Older local", status: "likely_moved_out",
      confidence: .8, valid_from: "2026-01-01", valid_to: "2026-02-01", evidence: { window_limited: true },
    },
  }));

  assert.match(html, /<dt>Resident until<\/dt><dd>1 Feb 2026<\/dd>/);
});

test("possible past resident cards use the shared residency-card anatomy", () => {
  const html = renderToStaticMarkup(React.createElement(PossiblePastResidentCard, {
    resident: {
      corporation_id: 2, corporation_name: "Uncertain owner", structure_loss_count: 1,
      tier_1_losses: 1, tier_2_losses: 0, first_loss_at: "2026-01-01", last_loss_at: "2026-01-01",
    },
  }));

  assert.match(html, /class="candidate-card possible-past-resident result-card"/);
  assert.match(html, /class="result-card-layout"/);
  assert.match(html, /class="result-card-image corporation-logo"/);
  assert.doesNotMatch(html, /class="status-square"/);
});

test("residents under possible eviction retain resident-first timeline ordering", () => {
  const html = renderToStaticMarkup(React.createElement(ResidencyActivityTimeline, {
    timeline: { start_day: "2026-11-01", end_day: "2026-11-16", corporations: [
      { corporation_id: 1, corporation_name: "Visitor", active_days: ["2026-11-01", "2026-11-02"], structure_loss_days: [] },
      { corporation_id: 2, corporation_name: "Defender", active_days: ["2026-11-01"], structure_loss_days: [] },
    ] }, statuses: new Map([[2, "Resident"]]),
  }));
  assert.ok(html.indexOf("Defender") < html.indexOf("Visitor"));
  assert.doesNotMatch(html, /Resident - Potentially Evicted/);
});

test("timeline ends with today's seven-day window and keeps a partial oldest week", () => {
  const html = renderToStaticMarkup(React.createElement(ResidencyActivityTimeline, {
    timeline: { start_day: "2026-10-31", end_day: "2026-11-16", corporations: [
      { corporation_id: 1, corporation_name: "Recent defender", active_days: ["2026-10-30", "2026-10-31", "2026-11-09", "2026-11-10", "2026-11-16", "2026-11-17"], structure_loss_days: ["2026-11-15"] },
    ] }, statuses: new Map(),
  }));
  const cells = [...html.matchAll(/class="activity-week[^"]*" aria-label="([^"]+)"/g)];
  assert.deepEqual(cells.map((cell) => cell[1]), [
    "31 Oct 2026 — 2 Nov 2026: 1 active day",
    "3 Nov 2026 — 9 Nov 2026: 1 active day",
    "10 Nov 2026 — 16 Nov 2026: 2 active days; structure loss observed: owned by this corporation",
  ]);
  assert.match(cells[2][0], /activity-week structure-loss/);
  assert.match(html, /class="activity-archive-today" dateTime="2026-11-16"/);
});

test("a short timeline clips its only week to the available start", () => {
  const html = renderToStaticMarkup(React.createElement(ResidencyActivityTimeline, {
    timeline: { start_day: "2026-11-14", end_day: "2026-11-16", corporations: [
      { corporation_id: 1, corporation_name: "New archive", active_days: ["2026-11-13", "2026-11-14"], structure_loss_days: ["2026-11-13"] },
    ] }, statuses: new Map(),
  }));
  assert.match(html, /aria-label="14 Nov 2026 — 16 Nov 2026: 1 active day"/);
  assert.doesNotMatch(html, /activity-week structure-loss/);
});

test("residency activity timeline maps weekly activity and structure losses by corporation", () => {
  const html = renderToStaticMarkup(React.createElement(ResidencyActivityTimeline, {
    timeline: {
      start_day: "2025-11-17", end_day: "2026-11-16",
      corporations: [
        { corporation_id: 2, corporation_name: "Aurora Industries", active_days: ["2026-01-01"], structure_loss_days: [], owned_structure_loss_days: [] },
        { corporation_id: 1, corporation_name: "Void Cartography", active_days: ["2025-12-17", "2026-11-16"], structure_loss_days: [] },
      ],
    },
    statuses: new Map([[1, "Likely Evicted"], [2, "Resident"]]),
  }));

  assert.match(html, /Activity timeline/);
  assert.doesNotMatch(html, /365-DAY ARCHIVE|2025-11-17 — 2026-11-16/);
  assert.match(html, /17 Nov 2025/);
  assert.doesNotMatch(html, />Today</);
  assert.match(html, /Archive/);
  assert.match(html, /class="activity-archive-today" dateTime="\d{4}-\d{2}-\d{2}"/);
  assert.match(html, /Active/);
  assert.match(html, /Structure losses/);
  assert.doesNotMatch(html, /supporting link/);
  assert.match(html, /Void Cartography/);
  assert.match(html, /Aurora Industries/);
  assert.ok(html.indexOf("Aurora Industries") < html.indexOf("Void Cartography"));
  assert.doesNotMatch(html, /role="columnheader">Status|class="activity-status"/);
  assert.match(html, /activity-week active/);
  assert.doesNotMatch(html, /activity-week structure-loss/);
  assert.match(html, /data-tooltip="17 Nov 2025 — 17 Nov 2025\n0 active days"/);
  assert.match(html, /data-tooltip="27 Jan 2026 — 2 Feb 2026\n0 active days"/);
  assert.equal((html.match(/class="activity-week(?: |")/g) ?? []).length, 106);
  assert.match(styles, /\.activity-timeline \{[^}]*overflow: visible/s);
  assert.match(styles, /\.activity-timeline-table \{[^}]*overflow: visible/s);
});

test("activity timeline uses the available viewport height for every corporation row", () => {
  const corporations = Array.from({ length: 20 }, (_, index) => ({
    corporation_id: index + 1, corporation_name: `Corporation ${index + 1}`,
    active_days: [], structure_loss_days: [],
  }));
  const html = renderToStaticMarkup(React.createElement(ResidencyActivityTimeline, {
    timeline: { start_day: "2026-11-10", end_day: "2026-11-16", corporations }, statuses: new Map(),
  }));

  assert.match(html, /class="activity-timeline-rows(?: activity-timeline-rows-virtualized)?"/);
  assert.match(html, /role="rowgroup" tabindex="0" aria-label="Corporation activity rows"/);
  assert.match(styles, /\.activity-timeline-rows \{ max-height: max\(132px, calc\(100dvh - 108px\)\); overflow-x: hidden; overflow-y: auto;/);
});

test("activity timeline virtualizes offscreen corporation rows while preserving their scroll range", () => {
  const corporations = Array.from({ length: 100 }, (_, index) => ({
    corporation_id: index + 1, corporation_name: `Corporation ${index + 1}`,
    active_days: [], structure_loss_days: [],
  }));
  const html = renderToStaticMarkup(React.createElement(ResidencyActivityTimeline, {
    timeline: { start_day: "2026-11-10", end_day: "2026-11-16", corporations }, statuses: new Map(),
  }));

  assert.match(html, /class="activity-timeline-rows activity-timeline-rows-virtualized"/);
  assert.match(html, /style="height:0" aria-hidden="true"/);
  assert.match(html, /style="height:3608px" aria-hidden="true"/);
  assert.ok((html.match(/class="activity-timeline-row"/g) ?? []).length < corporations.length);
});

test("resolved corporations show names without numeric ID subtitles", () => {
  const html = renderToStaticMarkup(React.createElement(CorporationIdentity, {
    corporationId: 98648714, name: "The Order of Omerta", alliance: null,
  }));
  assert.match(html, /The Order of Omerta/);
  assert.doesNotMatch(html, /CORP·\d+/);
});

test("result grid exposes long collections as labeled potential scroll regions", () => {
  const html = renderToStaticMarkup(React.createElement(ResultGrid, {
    count: 7, label: "Likely residents", className: "test-grid",
    children: Array.from({ length: 7 }, (_, index) => React.createElement("article", { key: index }, `Card ${index + 1}`)),
  }));

  assert.match(html, /class="result-grid test-grid is-scrollable"/);
  assert.match(html, /role="region"/);
  assert.match(html, /aria-label="Likely residents"/);
  assert.match(html, /tabindex="0"/);
});

test("result grid keeps short collections out of scroll-region semantics", () => {
  const html = renderToStaticMarkup(React.createElement(ResultGrid, {
    count: 2, label: "Potential residents",
    children: [React.createElement("article", { key: 1 }, "One"), React.createElement("article", { key: 2 }, "Two")],
  }));

  assert.match(html, /class="result-grid"/);
  assert.doesNotMatch(html, /is-scrollable|role="region"|aria-label=|tabindex=/);
});

test("result card places corporation picture in the right-side media rail", () => {
  const html = renderToStaticMarkup(React.createElement(CandidateCard, {
    candidate: candidate(), kind: "resident",
  }));

  assert.match(html, /class="candidate-card resident result-card"/);
  assert.match(html, /class="result-card-content"[\s\S]*The Order of Omerta[\s\S]*class="result-card-media"[\s\S]*class="result-card-image corporation-logo"/);
  assert.match(html, /class="result-card-image corporation-logo"[^>]*alt=""/);
  assert.doesNotMatch(html, /<aside/);
  assert.match(html, />Resident<\/p>/);
  assert.match(html, /Last active in system/);
  assert.doesNotMatch(html, /class="status-square"|class="confidence"/);
  assert.match(styles, /\.candidate-card \.result-card-media\s*\{[^}]*border-left:\s*0[^}]*padding-left:\s*0/s);
  assert.match(styles, /\.report-main \.residency-results\s*\{[^}]*grid-auto-rows:\s*var\(--residency-card-height\)/s);
  assert.doesNotMatch(styles, /\.report-sidebar \.section-heading h2\s*\{/);
});

test("report media defers image work until a card is near its viewport", () => {
  assert.match(source, /<img className="result-card-image corporation-logo"[^>]*loading="lazy" decoding="async"/);
  assert.match(source, /<img className="result-card-image live-kill-image"[^>]*loading="lazy" decoding="async"/);
});

test("dense result cards retain every evidence field with compact focus-safe styling", () => {
  const html = renderToStaticMarkup(React.createElement(CandidateCard, {
    candidate: candidate({
      activity_window: { timezone: "EUTZ", start_hour_utc: 17, end_hour_utc: 23, observed_events: 12 },
      resident_conflict: { opposing_events: 4, opposing_days: 2, conflict_share: .2, filter_applied: true },
      eviction_assessment: { status: "structure_lost", confidence: .7, last_assessed_at: "2026-11-15T12:00:00Z" },
    }),
    kind: "resident",
  }));

  for (const label of ["Timezone", "Typical activity", "Last active in system", "Resident conflict"]) {
    assert.match(html, new RegExp(label));
  }
  assert.equal((html.match(/<dt>/g) ?? []).length, 4);
  assert.match(styles, /\.evidence-grid\s*\{[^}]*grid-template-columns:\s*repeat\(3,\s*minmax\(0,\s*1fr\)\)/s);
  assert.match(styles, /\.result-card a:focus-visible,\s*\.result-card button:focus-visible\s*\{[^}]*outline-offset:\s*-2px/s);
  assert.match(styles, /@media\s*\(max-width:\s*760px\)[\s\S]*?\.evidence-grid\s*\{[^}]*grid-template-columns:\s*repeat\(2,\s*minmax\(0,\s*1fr\)\)/);
});

test("residency result windows expose two and a half cards before scrolling", () => {
  assert.match(styles, /--result-card-height:\s*184px/);
  assert.match(styles, /--residency-card-height:\s*128px/);
  assert.match(styles, /--residency-window-height:\s*calc\(var\(--residency-card-height\)\s*\*\s*2\.5\s*\+\s*var\(--result-gap\)\s*\*\s*2\)/);
  assert.match(styles, /\.result-grid\s*\{[^}]*grid-template-columns:\s*repeat\(3,\s*minmax\(0,\s*1fr\)\)/s);
  assert.match(styles, /\.result-grid\.is-scrollable\s*\{[^}]*max-height:\s*var\(--residency-window-height\)[^}]*overflow-x:\s*hidden[^}]*overflow-y:\s*auto[^}]*scrollbar-color:\s*var\(--hud-accent\)\s*var\(--hud-bg-deep\)/s);
  assert.match(styles, /\.report-main \.residency-results\s*\{[^}]*grid-auto-rows:\s*var\(--residency-card-height\)/);
  assert.match(styles, /\.report-main \.residency-results\.is-scrollable\s*\{\s*max-height:\s*var\(--residency-window-height\);\s*\}/);
  for (const label of ["Occupancy", "Past residents", "Possible past residents"]) {
    assert.match(source, new RegExp(`label="${label}" className="residency-results"`));
  }
  assert.match(styles, /\.result-card\s*\{[^}]*height:\s*100%[^}]*overflow:\s*hidden/s);
  assert.match(styles, /\.result-card-layout\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)\s+84px/s);
  assert.match(styles, /\.result-card-media\s*\{[^}]*display:\s*flex/s);
  assert.match(styles, /\.result-card-media\s*\{[^}]*border-left:/s);
  assert.match(styles, /\.result-card-content\s*>\s*p[^}]*-webkit-line-clamp:\s*3/s);
  assert.match(styles, /\.report\s*>\s*\*\s*\{[^}]*min-width:\s*0/s);
  assert.match(styles, /@media\s*\(max-width:\s*1100px\)[\s\S]*?\.result-grid\s*\{[^}]*grid-template-columns:\s*repeat\(2,\s*minmax\(0,\s*1fr\)\)/);
  assert.match(styles, /@media\s*\(max-width:\s*760px\)[\s\S]*?\.report-main \.result-grid, \.result-grid, \.report-sidebar\s*\{[^}]*grid-template-columns:\s*1fr/);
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

test("system profile groups identity and sorted class information without embedding the map", () => {
  const html = renderToStaticMarkup(React.createElement(SystemIdentity, {
    system: {
      solar_system_id: 31002317, j_name: "J231710", wormhole_class: 4,
      effect: "Magnetar", statics: [
        { wormhole_code: "H900", destination_class: "c5" },
        { wormhole_code: "J244", destination_class: "c1" },
        { wormhole_code: "N110", destination_class: "hs" },
        { wormhole_code: "C247", destination_class: "c3" },
      ],
      is_shattered: false, can_anchor_structures: true, has_npc_stations: false,
      residency_inference_allowed: true,
      celestial_layout: [
        celestial({ celestial_id: 60, type_name: "Sun A0" }),
        celestial({ celestial_id: 61, kind: "planet", celestial_index: 1, orbit_id: 60, position_x: AU_METERS }),
      ],
    },
  }));

  const systemIndex = html.indexOf("<h1>J231710</h1>");
  const detailsIndex = html.indexOf("C4 · Magnetar · C1 / C3 / C5 / HS Statics");

  assert.ok(systemIndex < detailsIndex);
  assert.match(html, /system-profile-identity/);
  assert.match(source, /<details className="system-map-details"><summary>Solar system &amp; D-scan<\/summary><SolarSystemMap/);
  assert.match(html, /C4 · Magnetar · C1 \/ C3 \/ C5 \/ HS Statics/);
  assert.doesNotMatch(html, /C5 \/ C1/);
  assert.doesNotMatch(html, /SYSTEM·LOCK/);
  assert.doesNotMatch(html, /aria-label="Solar system layout"/);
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
  assert.match(html, /VANILLA/);
  assert.match(html, /NO STATIC DATA/);
  assert.doesNotMatch(html, /NO EFFECT/);
  assert.doesNotMatch(html, /aria-label="Solar system layout"/);
});

test("recent interactions section shows a rolling 24-hour window", () => {
  const html = renderToStaticMarkup(React.createElement(RecentInteractionsSection, {
    interactions: [], asOf: "2026-10-30T18:00:00Z",
  }));
  assert.match(html, /Recent activity/);
  assert.match(html, /LAST 24 HOURS/);
  assert.match(html, /No recent activity recorded in the last 24h\./);
  assert.doesNotMatch(html, /LIVE KILL FEED/);
  assert.doesNotMatch(html, /90-day window/);
});

test("right-side media keeps individual public kill pictures after their content", () => {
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
  assert.doesNotMatch(html, /LIVE KILL FEED/);
  assert.match(html, /Killmail 88009993/);
  assert.match(html, /Resident Pilot/);
  assert.match(html, /Visitor Corp/);
  assert.match(html, /Resident Pilot \(Home Corp\) \| Drake \| Killmail/);
  assert.match(html, /lost their Drake in J135703 \(B-R00005\)/);
  assert.match(html, /Final blow by Visitor Pilot \(Visitor Corp\) flying a Loki/);
  assert.match(html, /Total value: ISK 240,681,764/);
  assert.match(html, /class="result-grid live-feed-list"/);
  assert.match(html, /class="killmail-preview-copy result-card-content"[\s\S]*class="result-card-media"[\s\S]*class="result-card-image live-kill-image"/);
  assert.doesNotMatch(html, /View by corporation|Recent interactions by corporation/);
  assert.doesNotMatch(source, /interaction-groups|RecentInteractionCard|KillmailPreviewModal/);
});

test("structure losses use the live killmail card format without eviction assessments", () => {
  const html = renderToStaticMarkup(React.createElement(StructureLossesSection, {
    report: {
      observed_facts: { structure_losses: [{
        killmail_id: 99001, occurred_at: "2026-11-10T22:42:42Z",
        owner_corporation_id: 98615900, owner_corporation_name: "Structure Owner",
        structure_type_id: 35835, structure_name: "Athanor", structure_tier: "high_residency",
        affected_corporation_id: 98648714, affected_corporation_name: "The Order of Omerta",
        correlation_kind: "direct_owner", eligible_for_assessment: true,
        victim_name: null, victim_corporation_name: "Structure Owner",
        ship_name: "Athanor", ship_type_id: 35835,
        final_blow_name: "Attacking Pilot", final_blow_corporation_name: "Attack Corp",
        final_blow_ship_name: "Loki", total_value: 240681763.95,
      }] },
      eviction_events: [{
        event_id: "event-1", affected_corporation_id: 98648714,
        affected_corporation_name: "The Order of Omerta", first_loss_at: "2026-11-10T22:42:42Z",
        last_loss_at: "2026-11-10T22:42:42Z", status: "possible_eviction",
        confidence: .7, structure_loss_count: 1, last_assessed_at: "2026-11-15T12:00:00Z",
      }],
    },
  }));

  assert.match(html, /<h2>Structure losses<\/h2>/);
  assert.match(html, /class="result-grid live-feed-list"/);
  assert.match(html, /class="killmail-preview live-kill result-card"/);
  assert.match(html, /Structure Owner \(Structure Owner\) \| Athanor \| Killmail/);
  assert.match(html, /Final blow by Attacking Pilot \(Attack Corp\) flying a Loki/);
  assert.match(html, /Total value: ISK 240,681,764/);
  assert.match(html, /types\/35835\/render/);
  assert.doesNotMatch(html, /Eviction assessment|ASSESSMENT|The Order of Omerta/);
});

test("sidebar kill lists use their full allocated panel height", () => {
  assert.match(styles, /\.report-sidebar \.live-feed-list\.is-scrollable \{ max-height: none; \}/);
});

test("section headings omit eyebrow labels and use the requested empty-state copy", () => {
  const structureLossHtml = renderToStaticMarkup(React.createElement(StructureLossesSection, {
    report: { observed_facts: { structure_losses: [] }, eviction_events: [] },
  }));

  assert.match(structureLossHtml, /<h2>Structure losses<\/h2>/);
  assert.match(structureLossHtml, /No structure loses records in this system\./);
  assert.doesNotMatch(structureLossHtml, /OBSERVED STRUCTURE KILLMAILS/);
  assert.match(source, /<h2>Occupancy<\/h2><\/div><span>\{occupancyCount\} OBSERVED<\/span><\/div>\{occupancyCandidates\.length \?[^:]+: <p className="section-empty">Likely unoccupied or Farm\.<\/p>\}/);
  assert.match(source, /<h2>Past residents<\/h2><\/div><span>\{pastResidents\.length\} RECORDED<\/span><\/div>\{pastResidents\.length \? <ResultGrid[\s\S]*?: <p className="section-empty">No past residents records in this system\.<\/p>\}/);
  assert.doesNotMatch(source, /01 · RESIDENCY INFERENCE|RESIDENCY TIMELINE|STRUCTURE EVIDENCE/);
});

test("structure loss cards keep a right-side placeholder when media IDs are missing", () => {
  const html = renderToStaticMarkup(React.createElement(StructureLossesSection, {
    report: {
      observed_facts: { structure_losses: [{
        killmail_id: 99002, occurred_at: "2026-11-10T22:42:42Z",
        owner_corporation_id: null, owner_corporation_name: null,
        structure_type_id: null, structure_name: null, structure_tier: "medium_utility",
        affected_corporation_id: null, affected_corporation_name: null,
        correlation_kind: null, eligible_for_assessment: false,
      }] },
      eviction_events: [],
    },
  }));

  assert.equal((html.match(/class="result-card-placeholder live-kill-image-placeholder"/g) ?? []).length, 1);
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
