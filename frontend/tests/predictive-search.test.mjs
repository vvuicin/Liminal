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
const { CorporationSearchView, PredictiveSearchForm, SearchSuggestionList } = module.exports;

test("corporation suggestions show selectable prefix results and a narrowing hint", () => {
  const html = renderToStaticMarkup(React.createElement(SearchSuggestionList, {
    id: "corporation-suggestions", label: "Corporation suggestions", activeIndex: 0,
    suggestions: [
      { id: 98780037, label: "K162 Agency", detail: "ID 98780037", href: "/?corporation=98780037" },
      { id: 98466542, label: "K162'S", detail: "[KI62] · ID 98466542", href: "/?corporation=98466542" },
    ], hasMore: true, onActivate() {},
  }));
  assert.match(html, /role="listbox"/);
  assert.match(html, /role="option"[^>]*aria-selected="true"/);
  assert.match(html, /href="\/\?corporation=98780037"/);
  assert.match(html, /K162 Agency/);
  assert.match(html, /K162&#x27;S/);
  assert.match(html, /Keep typing to narrow results/);
});

test("clicking a suggestion keeps it mounted through blur and selects it", () => {
  const suggestion = { id: 98780037, label: "K162 Agency", detail: "ID 98780037", href: "/?corporation=98780037" };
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

test("both search fields expose a keyboard-accessible suggestion list", () => {
  for (const kind of ["corporation", "system"]) {
    const html = renderToStaticMarkup(React.createElement(PredictiveSearchForm, {
      kind, query: kind === "system" ? "j12" : "k1", onQueryChange() {}, onSubmit() {},
      isBusy: false, inputId: `${kind}-search`, placeholder: "SEARCH", buttonLabel: "SEARCH",
    }));
    assert.match(html, new RegExp(`aria-label="${kind === "system" ? "System" : "Corporation"} search"`));
    assert.match(html, /role="combobox"/);
    assert.match(html, /aria-autocomplete="list"/);
  }
});

test("a selected corporation name fills its search field", () => {
  const html = renderToStaticMarkup(React.createElement(CorporationSearchView, {
    setup: { candidate_ruleset: null },
    initialCorporationId: 98780037,
    initialReport: { corporation_name: "K162 Agency", current_resident_systems: [], potential_resident_systems: [],
      past_resident_systems: [], possible_past_resident_systems: [], history: [] },
    initialProfile: { name: "K162 Agency", ticker: "K162", status: "fresh" },
  }));
  assert.match(html, /id="corporation-search"[^>]*value="K162 Agency"/);
});
