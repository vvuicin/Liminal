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
const { CorporationSearchView, PredictiveSearchForm, SearchSuggestionList, SearchResultsView, SystemSearchView, UnifiedSearchResults, resolveSubmittedSearch } = module.exports;

test("submitting an exact system or corporation name opens its report", async () => {
  const matches = [
    { kind: "system", id: 31000005, label: "Thera", detail: "ID 31000005", href: "/?system=Thera" },
    { kind: "corporation", id: 98780037, label: "K162 Agency", detail: "ID 98780037", href: "/?corporation=98780037" },
  ];
  const search = async () => ({ ok: true, json: async () => ({ matches, has_more: false }) });
  assert.equal(await resolveSubmittedSearch(" tHeRa ", search), "/?system=Thera");
  assert.equal(await resolveSubmittedSearch("k162 agency", search), "/?corporation=98780037");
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
  for (const view of [CorporationSearchView, SearchResultsView, SystemSearchView]) {
    const html = renderToStaticMarkup(React.createElement(view, { setup: { candidate_ruleset: null } }));
    assert.match(html, /id="entity-search"/);
    assert.match(html, /aria-label="Search systems and corporations"/);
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
