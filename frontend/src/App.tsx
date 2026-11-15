import { FormEvent, useEffect, useState } from "react";

type SetupStatus = {
  phase: "initializing_reference" | "downloading_archives" | "building_history" | "waiting_for_archive" | "needs_attention" | "ready";
  message: string;
  completed_days: number;
  required_days: number;
  active_ruleset: string | null;
  candidate_ruleset: string | null;
  history_phase: "idle" | "running" | "ready" | "failed";
  completed_checkpoints: number;
  total_checkpoints: number;
  history_error: string | null;
};

function App() {
  const [setup, setSetup] = useState<SetupStatus | null>(null);

  useEffect(() => {
    let active = true;
    async function refresh() {
      try {
        const response = await fetch("/api/v1/setup-status", { cache: "no-store" });
        if (!response.ok) throw new Error("Setup status is temporarily unavailable");
        const status = await response.json() as SetupStatus;
        if (active) setSetup(status);
      } catch {
        if (active) setSetup(null);
      }
    }
    void refresh();
    const timer = window.setInterval(() => void refresh(), 5000);
    return () => { active = false; window.clearInterval(timer); };
  }, []);

  if (setup?.phase === "ready") return <IntelligenceApp setup={setup} />;

  const completed = setup?.completed_days ?? 0;
  const required = setup?.required_days ?? 365;
  const percentComplete = Math.min(100, Math.floor(completed / required * 100));
  const heading = setup?.phase === "waiting_for_archive" ? "Filling archive gap"
    : setup?.phase === "building_history" ? "Building residency history"
    : setup?.phase === "downloading_archives" ? "Downloading combat history"
    : setup?.phase === "needs_attention" ? "Setup needs attention"
    : "Preparing database";
  const detail = setup?.message ?? "Starting database and reference data. This page will update automatically.";

  return <main className="app-shell setup-shell">
    <header className="masthead"><a className="brand" href="/" aria-label="Liminal home"><span className="brand-mark" aria-hidden="true">◫</span>LIMINAL</a><p>J-SPACE · PUBLIC COMBAT INTELLIGENCE</p><div className="live-status"><span aria-hidden="true" />BUILDING DATABASE</div></header>
    <section className="setup-panel" aria-live="polite">
      <p className="eyebrow">FIRST RUN · DATABASE FOUNDATION</p>
      <h1>{heading}</h1>
      <p className="setup-detail">{detail}</p>
      <div className="setup-progress-label"><span>Historical archive days</span><strong>{completed} / {required}</strong></div>
      <progress max={required} value={completed} aria-label="Historical archive days processed" />
      <p className="setup-footnote">{percentComplete}% of archive days processed. Residency and eviction history may take longer to build. Search will appear here when setup is complete.</p>
    </section>
  </main>;
}

type Alliance = { alliance_id: number; alliance_name: string | null };

type Candidate = {
  corporation_id: number;
  corporation_name: string | null;
  score: number;
  confidence: number;
  alliance: Alliance | null;
  disposition: "resident_candidate" | "potential_resident" | "visitor";
  active_days: number;
  active_weeks: number;
  unique_pilots: number;
  local_losses: number;
  coverage: number;
  persistence: { active_days_required: number; active_weeks_required: number; last_active_day: string | null; days_since_last_active: number; max_inactive_gap_days: number; active_days_last_14: number };
  resident_conflict: { opposing_events: number; opposing_days: number; conflict_share: number; filter_applied: boolean };
  eviction_assessment: { status: string | null; confidence: number | null; last_assessed_at: string | null };
  activity_window?: { timezone: string; start_hour_utc: number; end_hour_utc: number; observed_events: number } | null;
  limitations: { coverage_below_recommended: boolean; absence_is_not_evidence_of_absence: boolean };
  computed_at: string;
};

type RecentInteraction = {
  corporation_id: number;
  corporation_name: string | null;
  alliance: Alliance | null;
  opposing_killmails: number;
  interaction_days: number;
  latest_interaction_at: string;
  killmail_ids: number[];
  killmails: KillmailPreview[];
};

type KillmailPreview = {
  killmail_id: number;
  occurred_at: string;
  victim_name: string | null;
  victim_corporation_name: string | null;
  ship_name: string | null;
  ship_type_id: number | null;
  final_blow_name: string | null;
  final_blow_corporation_name: string | null;
  final_blow_ship_name: string | null;
  total_value: number | null;
};

type SystemReport = {
  system: { solar_system_id: number; j_name: string; wormhole_class: number | null; effect: string | null; statics: { wormhole_code: string; destination_class: string }[]; is_shattered: boolean; can_anchor_structures: boolean; has_npc_stations: boolean; residency_inference_allowed: boolean };
  current_likely_residents: Candidate[];
  potential_residents: Candidate[];
  recent_interactions: RecentInteraction[];
  recent_interactions_as_of: string;
  historical_residents: { corporation_id: number; corporation_name: string | null; valid_from: string; valid_to: string | null; status: string; confidence: number; evidence: { window_limited?: boolean } }[];
  possible_past_residents: { corporation_id: number; corporation_name: string | null; structure_loss_count: number; first_loss_at: string; last_loss_at: string; tier_1_losses: number; tier_2_losses: number }[];
  observed_facts: { public_structure_loss_count: number; structure_losses: StructureLoss[] };
  eviction_events: EvictionEvent[];
  coverage: { covered_system_days: number; first_day: string | null; last_day: string | null; everef_system_days: number; r2z2_events: number };
  as_of: string | null;
  score_version: string;
  empty_state_message: string | null;
  limitations: string[];
};

type StructureLoss = {
  killmail_id: number;
  occurred_at: string;
  owner_corporation_id: number | null;
  owner_corporation_name: string | null;
  structure_name: string | null;
  structure_tier: "high_residency" | "medium_utility";
  affected_corporation_id: number | null;
  affected_corporation_name: string | null;
  correlation_kind: string | null;
  eligible_for_assessment: boolean | null;
};

type EvictionEvent = {
  event_id: string;
  affected_corporation_id: number | null;
  affected_corporation_name: string | null;
  first_loss_at: string;
  last_loss_at: string;
  status: "structure_lost" | "assessment_pending" | "possible_eviction" | "likely_evicted" | "residency_maintained" | "uncertain";
  confidence: number;
  structure_loss_count: number;
  last_assessed_at: string | null;
};

const EXAMPLES = ["J231710", "Thera"];
const RESIDENT_LIMIT = 12;
const VISITOR_LIMIT = 12;
const LIVE_FEED_LIMIT = 24;

function normalizeSystem(value: string) {
  const trimmed = value.trim();
  if (/^thera$/i.test(trimmed)) return "Thera";
  const digits = trimmed.replace(/^j/i, "");
  return /^\d{1,6}$/.test(digits) ? `J${digits}` : trimmed.toUpperCase();
}

function staticLabel(destinationClass: string) {
  const normalized = destinationClass.toLowerCase();
  if (normalized.includes("high")) return "HS";
  if (normalized.includes("low")) return "LS";
  if (normalized.includes("null")) return "NS";
  const wormholeClass = normalized.match(/(?:class|c)[ _-]?(\d)/)?.[1];
  return wormholeClass ? `C${wormholeClass}` : destinationClass.toUpperCase();
}

function percent(value: number) { return `${Math.round(value * 100)}%`; }

function relativeTime(value: string) {
  const seconds = Math.max(0, Math.floor((Date.now() - new Date(value).getTime()) / 1000));
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  return `${Math.floor(seconds / 86400)}d ago`;
}

function eveTime(hour: number) { return `${String(hour).padStart(2, "0")}:00`; }

function formatDate(value: string | null, time = false) {
  if (!value) return "Not yet available";
  const timestamp = time || value.includes("T") ? value : `${value}T00:00:00Z`;
  return new Intl.DateTimeFormat(undefined, time ? { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" } : { dateStyle: "medium", timeZone: "UTC" }).format(new Date(timestamp));
}

function isk(value: number | null) {
  return value === null ? "Value unavailable" : `ISK ${Math.round(value).toLocaleString()}`;
}

function CorporationIdentity({ corporationId, name, alliance }: { corporationId: number; name: string | null; alliance: Alliance | null }) {
  const displayName = name ?? "Corporation name pending";
  return <div className="corporation-identity"><span className="status-square" aria-hidden="true" /><img className="corporation-logo" src={`https://images.evetech.net/corporations/${corporationId}/logo?size=64`} alt="" /><div><h3><a href={`https://zkillboard.com/corporation/${corporationId}/`} target="_blank" rel="noreferrer">{displayName}</a></h3>{alliance && <p className="alliance-name">ALLIANCE · {alliance.alliance_name ?? "Name pending"}</p>}</div></div>;
}

function CandidateCard({ candidate, kind }: { candidate: Candidate; kind: "resident" | "potential" | "visitor" }) {
  const label = kind === "potential" ? "Potential resident" : kind === "visitor" ? "Observed visitor" : "Resident candidate";
  return <article className={`candidate-card ${kind}`}>
    <div className="candidate-heading"><div><p className="candidate-kicker">{label}</p><CorporationIdentity corporationId={candidate.corporation_id} name={candidate.corporation_name} alliance={candidate.alliance} /></div><div className="confidence"><strong>{percent(candidate.confidence)}</strong><span>confidence</span></div></div>
    <dl className="evidence-grid">
      {candidate.activity_window && <><div><dt>Timezone</dt><dd>{candidate.activity_window.timezone}</dd></div><div><dt>Typical activity</dt><dd>{eveTime(candidate.activity_window.start_hour_utc)}–{eveTime(candidate.activity_window.end_hour_utc)}</dd></div></>}<div><dt>Last active in system</dt><dd>{candidate.persistence.days_since_last_active}d ago</dd></div>{candidate.resident_conflict.filter_applied && <div><dt>Resident conflict</dt><dd>{candidate.resident_conflict.opposing_events} fights</dd></div>}{candidate.eviction_assessment.status && <div><dt>Eviction assessment</dt><dd>{candidate.eviction_assessment.status.replaceAll("_", " ")}</dd></div>}
    </dl>
  </article>;
}

function HistoricalResidentCard({ resident }: { resident: SystemReport["historical_residents"][number] }) {
  const status = resident.status === "likely_evicted" ? "Likely evicted"
    : resident.status === "likely_moved_out" ? "Likely moved out"
    : "Recorded resident";
  return <article className="candidate-card historical-resident">
    <div className="candidate-heading"><div><p className="candidate-kicker">{status}</p><CorporationIdentity corporationId={resident.corporation_id} name={resident.corporation_name} alliance={null} /></div><div className="confidence"><strong>{percent(resident.confidence)}</strong><span>confidence</span></div></div>
    <dl className="evidence-grid"><div><dt>{resident.evidence?.window_limited ? "Observed since at least" : "First confirmed"}</dt><dd>{formatDate(resident.valid_from)}</dd></div><div><dt>Last confirmed</dt><dd>{resident.valid_to ? formatDate(resident.valid_to) : "Still observed"}</dd></div></dl>
  </article>;
}

function PossiblePastResidentCard({ resident }: { resident: SystemReport["possible_past_residents"][number] }) {
  return <article className="candidate-card historical-resident"><div className="candidate-heading"><div><p className="candidate-kicker">Possible past resident · structure evidence only</p><CorporationIdentity corporationId={resident.corporation_id} name={resident.corporation_name} alliance={null} /></div></div><dl className="evidence-grid"><div><dt>Home-capable losses</dt><dd>{resident.structure_loss_count} ({resident.tier_1_losses} Upwell, {resident.tier_2_losses} POS towers)</dd></div><div><dt>Losses observed</dt><dd>{formatDate(resident.first_loss_at)} – {formatDate(resident.last_loss_at)}</dd></div></dl><p className="section-empty">Structure ownership suggests possible residency. Occupancy dates and eviction are not established.</p></article>;
}

function KillmailPreviewModal({ interaction, onClose }: { interaction: RecentInteraction; onClose: () => void }) {
  const groupName = interaction.corporation_name ?? "Corporation name pending";
  return <div className="killmail-modal-backdrop" role="presentation" onMouseDown={onClose}><section className="killmail-modal" role="dialog" aria-modal="true" aria-labelledby="killmail-modal-title" onMouseDown={(event) => event.stopPropagation()}><header><div><p className="eyebrow">Recent interaction</p><h2 id="killmail-modal-title">{groupName} · opposing killmails</h2></div><button className="killmail-close" type="button" onClick={onClose} aria-label="Close killmail list">×</button></header><p className="killmail-modal-note">{interaction.opposing_killmails} public killmail{interaction.opposing_killmails === 1 ? "" : "s"} involving a likely resident in this system.</p><div className="killmail-preview-list">{interaction.killmails.map((killmail) => <a className="killmail-preview" href={`https://zkillboard.com/kill/${killmail.killmail_id}/`} target="_blank" rel="noreferrer" key={killmail.killmail_id}><div className="killmail-preview-copy"><h3>{killmail.victim_name ?? "Unknown pilot"} {killmail.ship_name ? `| ${killmail.ship_name}` : "| Killmail"}</h3><p>{killmail.victim_name ?? "An unknown pilot"}{killmail.victim_corporation_name ? ` (${killmail.victim_corporation_name})` : ""} lost their {killmail.ship_name ?? "ship"} in this system.{killmail.final_blow_name ? ` Final blow by ${killmail.final_blow_name}${killmail.final_blow_corporation_name ? ` (${killmail.final_blow_corporation_name})` : ""}${killmail.final_blow_ship_name ? ` flying a ${killmail.final_blow_ship_name}` : ""}.` : ""} Total value: {isk(killmail.total_value)}.</p><span>{formatDate(killmail.occurred_at, true)} · View on zKillboard ↗</span></div>{killmail.ship_type_id && <img src={`https://images.evetech.net/types/${killmail.ship_type_id}/render?size=128`} alt={killmail.ship_name ?? "Destroyed ship"} />}</a>)}</div></section></div>;
}

function RecentInteractionCard({ interaction }: { interaction: RecentInteraction }) {
  const [showKillmails, setShowKillmails] = useState(false);
  return <><article className="candidate-card visitor"><div className="candidate-heading"><div><CorporationIdentity corporationId={interaction.corporation_id} name={interaction.corporation_name} alliance={interaction.alliance} /></div></div><dl className="evidence-grid"><div><dt>Latest interaction</dt><dd>{relativeTime(interaction.latest_interaction_at)}</dd></div><div><dt>Interaction days in system</dt><dd>{interaction.interaction_days}</dd></div><div><dt>Opposing killmails</dt><dd><button className="killmail-toggle" type="button" onClick={() => setShowKillmails(true)} aria-haspopup="dialog">{interaction.opposing_killmails}</button></dd></div></dl></article>{showKillmails && <KillmailPreviewModal interaction={interaction} onClose={() => setShowKillmails(false)} />}</>;
}

function evictionLabel(status: EvictionEvent["status"]) {
  if (status === "possible_eviction") return "Potentially Evicted";
  if (status === "likely_evicted") return "Likely Evicted";
  return status.replaceAll("_", " ");
}

function EvictionIntelligence({ report }: { report: SystemReport }) {
  const losses = report.observed_facts.structure_losses;
  const events = report.eviction_events;
  return <section className="section-block evictions"><div className="section-heading"><div><p className="eyebrow">04 · OBSERVED FACTS + SEPARATE INFERENCE</p><h2>Structure loss & eviction assessment</h2></div><span>{losses.length} LOSS{losses.length === 1 ? "" : "ES"} OBSERVED</span></div><p className="section-empty eviction-warning"><strong>A structure loss is confirmed public evidence, not proof of an eviction.</strong> Assessments compare later public activity and coverage; they can remain pending or uncertain.</p>{losses.length > 0 && <div className="eviction-grid">{losses.map((loss) => <article className="eviction-card observed-loss" key={loss.killmail_id}><p className="eyebrow">OBSERVED STRUCTURE LOSS · {loss.structure_tier === "high_residency" ? "UPWELL" : "POS CONTROL TOWER"}</p><h3>{loss.structure_name ?? "Unknown structure"}</h3><p>{loss.owner_corporation_name ?? (loss.owner_corporation_id ? "Corporation name pending" : "Unknown owner")} · {formatDate(loss.occurred_at, true)}</p><a href={`https://zkillboard.com/kill/${loss.killmail_id}/`} target="_blank" rel="noreferrer">Killmail {loss.killmail_id} ↗</a>{loss.affected_corporation_id && <p className="correlation">Correlated resident: {loss.affected_corporation_name ?? "Corporation name pending"}</p>}{loss.eligible_for_assessment === false && <p className="correlation">Not eligible for assessment.</p>}</article>)}</div>}{events.length > 0 && <div className="eviction-events">{events.map((event) => <article className={`eviction-card assessment status-${event.status}`} key={event.event_id}><p className="eyebrow">ASSESSMENT · {event.structure_loss_count} RELATED LOSS{event.structure_loss_count === 1 ? "" : "ES"}</p><div className="assessment-heading"><h3>{event.affected_corporation_name ?? (event.affected_corporation_id ? "Corporation name pending" : "Resident correlation unavailable")}</h3><strong>{evictionLabel(event.status)}</strong></div><p>Loss window: {formatDate(event.first_loss_at)} — {formatDate(event.last_loss_at)}</p><p className="correlation">Assessment confidence: {Math.round(event.confidence * 100)}%{event.last_assessed_at ? ` · checked ${formatDate(event.last_assessed_at, true)}` : ""}</p></article>)}</div>}{losses.length === 0 && <p className="section-empty">No public Upwell or POS Control Tower losses are recorded for this system.</p>}</section>;
}

function RecentInteractionsSection({ interactions, asOf }: { interactions: RecentInteraction[]; asOf: string }) {
  const uniqueKills = new Map<number, { killmail: KillmailPreview; opponentName: string }>();
  for (const interaction of interactions) {
    for (const killmail of interaction.killmails) {
      if (!uniqueKills.has(killmail.killmail_id)) {
        uniqueKills.set(killmail.killmail_id, {
          killmail,
          opponentName: interaction.corporation_name ?? "Corporation name pending",
        });
      }
    }
  }
  const kills = [...uniqueKills.values()].sort((left, right) =>
    Date.parse(right.killmail.occurred_at) - Date.parse(left.killmail.occurred_at)
  );
  return <section className="section-block visitors">
    <div className="section-heading"><div><p className="eyebrow">03 · LIVE KILL FEED</p><h2>Recent interactions</h2></div><span>LAST 24 HOURS · {kills.length > LIVE_FEED_LIMIT ? `NEWEST ${LIVE_FEED_LIMIT} / ${kills.length}` : `${kills.length} KILLS`}</span></div>
    <p className="recent-refresh">Updated {formatDate(asOf, true)} UTC · New public kills appear automatically.</p>
    {kills.length ? <div className="killmail-preview-list live-feed-list">{kills.slice(0, LIVE_FEED_LIMIT).map(({ killmail, opponentName }) =>
      <a className="killmail-preview live-kill" href={`https://zkillboard.com/kill/${killmail.killmail_id}/`} target="_blank" rel="noreferrer" key={killmail.killmail_id}>
        <div className="killmail-preview-copy"><p className="eyebrow">OPPOSING GROUP · {opponentName}</p><h3>{killmail.victim_name ?? "Unknown pilot"} · {killmail.ship_name ?? "Killmail"}</h3><p>{killmail.victim_corporation_name ?? "Unknown corporation"} lost a ship in this system{killmail.final_blow_name ? `; final blow by ${killmail.final_blow_name}${killmail.final_blow_corporation_name ? ` (${killmail.final_blow_corporation_name})` : ""}` : ""}. {isk(killmail.total_value)}.</p><span>{formatDate(killmail.occurred_at, true)} UTC · Killmail {killmail.killmail_id} ↗</span></div>
        {killmail.ship_type_id && <img src={`https://images.evetech.net/types/${killmail.ship_type_id}/render?size=128`} alt={killmail.ship_name ?? "Destroyed ship"} />}
      </a>
    )}</div> : <p className="section-empty">No opposing interactions with likely residents were observed in the last 24 hours.</p>}
    {interactions.length > 0 && <details className="interaction-groups"><summary>View by corporation</summary><div className="candidate-list compact">{interactions.slice(0, VISITOR_LIMIT).map((interaction) => <RecentInteractionCard key={interaction.corporation_id} interaction={interaction} />)}</div></details>}
  </section>;
}

function startRecentFeedPolling(
  system: string,
  onUpdate: (update: Pick<SystemReport, "recent_interactions" | "recent_interactions_as_of">) => void,
) {
  let active = true;
  let inFlight = false;
  async function refreshFeed() {
    if (!active || inFlight) return;
    inFlight = true;
    try {
      const response = await fetch(`/api/v1/systems/${encodeURIComponent(system)}/recent-interactions`, { cache: "no-store" });
      if (!response.ok) return;
      const update = await response.json() as Pick<SystemReport, "recent_interactions" | "recent_interactions_as_of">;
      if (active) onUpdate(update);
    } catch { /* The displayed update time shows when the last successful refresh occurred. */ }
    finally { inFlight = false; }
  }
  const timer = window.setInterval(refreshFeed, 10000);
  const onVisible = () => { if (!document.hidden) void refreshFeed(); };
  document.addEventListener("visibilitychange", onVisible);
  return () => { active = false; window.clearInterval(timer); document.removeEventListener("visibilitychange", onVisible); };
}

function IntelligenceApp({ setup }: { setup: SetupStatus }) {
  const [query, setQuery] = useState("J231710");
  const [report, setReport] = useState<SystemReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(false);

  const unresolvedNames = report && ([
    ...report.current_likely_residents, ...report.potential_residents,
    ...report.recent_interactions, ...report.historical_residents,
    ...report.possible_past_residents,
  ].some((item) => !item.corporation_name)
    || report.observed_facts.structure_losses.some((loss) =>
      (loss.owner_corporation_id && !loss.owner_corporation_name)
      || (loss.affected_corporation_id && !loss.affected_corporation_name))
    || report.eviction_events.some((event) =>
      event.affected_corporation_id && !event.affected_corporation_name));

  useEffect(() => {
    if (!report || !unresolvedNames) return;
    const system = report.system.j_name;
    const timer = window.setInterval(async () => {
      try {
        const response = await fetch(`/api/v1/systems/${encodeURIComponent(system)}`, { cache: "no-store" });
        if (response.ok) {
          const next = await response.json() as SystemReport;
          setReport((current) => {
            if (current?.system.j_name !== system) return current;
            return Date.parse(current.recent_interactions_as_of) > Date.parse(next.recent_interactions_as_of)
              ? { ...next, recent_interactions: current.recent_interactions, recent_interactions_as_of: current.recent_interactions_as_of }
              : next;
          });
        }
      } catch { /* Keep the last report while names resolve. */ }
    }, 15000);
    return () => window.clearInterval(timer);
  }, [report?.system.j_name, unresolvedNames]);

  useEffect(() => {
    const system = report?.system.j_name;
    if (!system) return;
    return startRecentFeedPolling(system, (update) => {
      setReport((current) => {
        if (!current || current.system.j_name !== system) return current;
        if (Date.parse(update.recent_interactions_as_of) < Date.parse(current.recent_interactions_as_of)) return current;
        return { ...current, ...update };
      });
    });
  }, [report?.system.j_name]);

  async function search(value: string) {
    const system = normalizeSystem(value);
    if (!/^(J\d{6}|Thera)$/.test(system)) { setReport(null); setError("Enter a six-digit system number, such as 231710, or Thera."); return; }
    setQuery(system); setError(null); setIsLoading(true);
    try {
      const response = await fetch(`/api/v1/systems/${encodeURIComponent(system)}`, { cache: "no-store" });
      if (response.status === 404) throw new Error("That J-space system is not in the reference data.");
      if (!response.ok) throw new Error("The system report could not be loaded. Please try again.");
      setReport(await response.json() as SystemReport);
    } catch (reason) { setReport(null); setError(reason instanceof Error ? reason.message : "The system report could not be loaded."); }
    finally { setIsLoading(false); }
  }

  function submit(event: FormEvent<HTMLFormElement>) { event.preventDefault(); void search(query); }
  const coverageNotice = report && report.coverage.covered_system_days < 30;

  return <main className="app-shell">
    <header className="masthead"><a className="brand" href="/" aria-label="Liminal home"><span className="brand-mark" aria-hidden="true">◫</span>LIMINAL</a><p>J-SPACE · PUBLIC COMBAT INTELLIGENCE</p><div className="live-status"><span aria-hidden="true" />LIVE · OBSERVATION</div></header>
    {setup.candidate_ruleset && <section className={`history-update ${setup.history_phase === "failed" ? "history-update-error" : ""}`} role="status" aria-live="polite">
      <strong>{setup.history_phase === "failed" ? "History update needs attention" : "Updating history"}</strong>
      <span>{setup.history_phase === "failed"
        ? setup.history_error ?? "The last completed results remain available while the update retries."
        : setup.history_phase === "ready"
          ? "Checking the rebuilt history before switching to it. Search uses the last completed results."
          : `${setup.completed_checkpoints} of ${setup.total_checkpoints} history checkpoints complete. Search uses the last completed results.`}</span>
    </section>}
    <section className="search-hero">
      <p className="eyebrow">SYSTEM · RESIDENCY SCAN</p>
      <form className="search-form" onSubmit={submit}><div className="search-and-system"><div className="search-input"><label htmlFor="system-search">J-CODE / NAMED SYSTEM</label><div className="search-controls"><input id="system-search" value={query} onChange={(event) => setQuery(normalizeSystem(event.target.value))} placeholder="J231710 OR THERA" autoComplete="off" spellCheck="false" /><button type="submit" disabled={isLoading}>{isLoading ? "SCANNING…" : "▸ SCAN SYSTEM"}</button></div></div>{report && <div className="system-inline"><span>SYSTEM·LOCK</span><h1>{report.system.j_name}</h1><p>{report.system.effect ? `${report.system.effect} · ` : ""}{report.system.statics.length ? `STATICS ${report.system.statics.map((entry) => staticLabel(entry.destination_class)).join(" / ")}` : "NO STATIC DATA"}</p></div>}</div></form>
      <div className="examples"><span>QUICK·SCAN</span>{EXAMPLES.map((example) => <button type="button" key={example} onClick={() => void search(example)}>{example}</button>)}</div>
    </section>
    {error && <section className="notice error" role="alert"><strong>Search unavailable.</strong> {error}</section>}
    {!report && !error && !isLoading && <section className="empty-state"><span className="reticle" aria-hidden="true">⌖</span><p className="eyebrow">AWAITING TARGET</p><h2>Enter a wormhole system</h2><p>Search a J-code or Thera to inspect public-combat residency candidates, interactions, coverage, and evidence limitations.</p></section>}
    {report && <div className="report" aria-live="polite">
      <section className="system-readout" aria-label="System telemetry"><div><span>SYSTEM·CLASS</span><strong>{report.system.wormhole_class ? `C${report.system.wormhole_class}` : "—"}</strong></div><div><span>ANOMALY·EFFECT</span><strong>{report.system.effect ?? "NONE OBSERVED"}</strong></div><div><span>STATIC·EXITS</span><strong>{report.system.statics.length ? report.system.statics.map((entry) => staticLabel(entry.destination_class)).join(" / ") : "—"}</strong></div><div><span>OBSERVED·DAYS</span><strong>{report.coverage.covered_system_days}</strong></div></section>
      {!report.system.residency_inference_allowed && <section className="notice caution"><strong>Resident conclusions are intentionally suppressed.</strong> This system is not eligible for permanent-residency inference from combat evidence.</section>}
      {coverageNotice && <section className="notice caution"><strong>Limited observed coverage.</strong> This report has only {report.coverage.covered_system_days} covered system-days, so confidence is constrained.</section>}
      <section className="section-block"><div className="section-heading"><div><p className="eyebrow">01 · RESIDENCY INFERENCE</p><h2>Likely residents</h2></div><span>{report.current_likely_residents.length > RESIDENT_LIMIT ? `TOP ${RESIDENT_LIMIT} / ${report.current_likely_residents.length}` : `${report.current_likely_residents.length} OBSERVED`}</span></div>{report.current_likely_residents.length ? <div className="candidate-list">{report.current_likely_residents.slice(0, RESIDENT_LIMIT).map((candidate) => <CandidateCard key={candidate.corporation_id} candidate={candidate} kind="resident" />)}</div> : <p className="section-empty">{report.historical_residents.length ? "No current resident meets the recent-activity threshold. Past residency appears below." : report.empty_state_message ?? "No corporation meets the resident threshold in the available public evidence."}</p>}</section>
      {report.historical_residents.length > 0 && <section className="section-block history"><div className="section-heading"><div><p className="eyebrow">RESIDENCY TIMELINE</p><h2>Recorded residents</h2></div><span>{report.historical_residents.length} RECORDED</span></div><div className="candidate-list">{report.historical_residents.map((resident, index) => <HistoricalResidentCard key={`${resident.corporation_id}-${resident.valid_from}-${index}`} resident={resident} />)}</div></section>}
      {report.possible_past_residents.length > 0 && <section className="section-block history"><div className="section-heading"><div><p className="eyebrow">STRUCTURE EVIDENCE</p><h2>Possible past residents</h2></div><span>{report.possible_past_residents.length} POSSIBLE</span></div><div className="candidate-list">{report.possible_past_residents.map((resident) => <PossiblePastResidentCard key={resident.corporation_id} resident={resident} />)}</div></section>}
      {report.potential_residents.length > 0 && <section className="section-block subdued"><div className="section-heading"><div><p className="eyebrow">02 · LOWER CONFIDENCE</p><h2>Potential residents</h2></div><span>{report.potential_residents.length} OBSERVED</span></div><div className="candidate-list">{report.potential_residents.slice(0, VISITOR_LIMIT).map((candidate) => <CandidateCard key={candidate.corporation_id} candidate={candidate} kind="potential" />)}</div></section>}
      <RecentInteractionsSection interactions={report.recent_interactions} asOf={report.recent_interactions_as_of} />
      <EvictionIntelligence report={report} />
    </div>}
  </main>;
}

export { App, IntelligenceApp, CorporationIdentity, RecentInteractionsSection, startRecentFeedPolling };
