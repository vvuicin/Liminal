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
const { UnifiedSearchResults, CorporationReportSections, CorporationSearchView, CorporationIdentity } = module.exports;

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

test("corporation residency keeps current homes prominent and links every status to System Search", () => {
  const current = {
    corporation_id: 29992001, solar_system_id: 31009801, j_name: "J998001", system_url: "/?system=J998001",
    disposition: "resident_candidate", score: 80, confidence: .8,
    active_days: 0, active_weeks: 0, unique_pilots: 0, local_losses: 0, coverage: 1,
    persistence: { last_active_day: null }, last_active_at: null,
    eviction_assessment: { status: "possible_eviction", confidence: .6, last_assessed_at: "2026-11-16" },
    residency_evidence: { structure_supported: true, last_supporting_evidence: "2026-11-15" },
  };
  const html = renderToStaticMarkup(React.createElement(CorporationReportSections, {
    report: {
      corporation_id: 29992001, current_resident_systems: [current],
      potential_resident_systems: [{ ...current, solar_system_id: 31009802, j_name: "J998002", system_url: "/?system=J998002", disposition: "potential_resident", eviction_assessment: { status: null } }],
      past_resident_systems: [{ solar_system_id: 31009803, j_name: "J998003", system_url: "/?system=J998003", status: "likely_evicted", last_observed_at: "2026-05-01", confidence: .7, departure_reason: "eligible_structure_loss_and_inactivity", departure_evidence: { detected_at: "2026-05-09" } }],
      possible_past_resident_systems: [{ solar_system_id: 31009804, j_name: "J998004", system_url: "/?system=J998004", status: "possible_past_resident", structure_loss_count: 1, last_loss_at: "2026-07-01" }],
      history: [{ j_name: "J998001", system_url: "/?system=J998001", status: "likely_moved_out", valid_from: "2026-01-01", valid_to: "2026-03-01", departure_reason: "no_activity_after_covered_window" }],
    },
  }));
  assert.match(html, /Current resident systems/);
  assert.match(html, /Resident/);
  assert.doesNotMatch(html, /Evicted|Eviction/);
  assert.match(html, /Potential Resident/);
  assert.match(html, /Past Resident/);
  assert.match(html, /Possible Past Resident/);
  assert.match(html, /80%/);
  assert.match(html, /15 Nov 2026/);
  for (const name of ["J998001", "J998002", "J998003", "J998004"]) {
    assert.match(html, new RegExp(`\\?system=${name}`));
  }
  assert.match(html, /Residency history/);
  assert.doesNotMatch(html, /Eligible structure loss followed by covered inactivity/);
  assert.match(html, /No supporting activity after a covered observation window/);
  assert.doesNotMatch(html, /Ships|Fittings/);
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
  assert.match(html, /No current resident systems/);
  assert.match(html, /No potential resident systems/);
  assert.match(html, /Observed J-space combat may be absent/);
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
            status: "observed_activity", active_days: [], structure_loss_days: ["2026-11-15"],
            owned_structure_loss_days: [] },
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
  assert.match(html, /supporting link, owned by another corporation/);
  assert.match(html, /Likely Moved Out/);
  assert.match(html, /Observed activity/);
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
  assert.match(html, /No public J-space activity recorded/);
});

test("system corporation cards open the corporation report", () => {
  const html = renderToStaticMarkup(React.createElement(CorporationIdentity, {
    corporationId: 98648714, name: "The Order of Omerta", alliance: null,
  }));
  assert.match(html, /\?corporation=98648714/);
});
