import { createContext, Fragment, KeyboardEvent as ReactKeyboardEvent, ReactNode, useContext, useEffect, useRef, useState } from "react";

import { FavoriteButton, FavoritesContent, FavoritesProvider } from "./Favorites";
import { UpdateNotice } from "./updates";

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

type DatabaseStatus = {
  history?: { phase: string; target: string | null };
};

const DatabaseStatusContext = createContext<{ setup: SetupStatus; status: DatabaseStatus | null } | null>(null);

function internalAppDestination(href: string, currentHref: string): string | null {
  const current = new URL(currentHref);
  const destination = new URL(href, current);
  return destination.origin === current.origin && destination.pathname === current.pathname && !destination.hash
    ? destination.href : null;
}

function navigateToAppRoute(href: string) {
  const destination = internalAppDestination(href, window.location.href);
  if (!destination) { window.location.assign(href); return; }
  window.history.pushState(null, "", destination);
  window.dispatchEvent(new Event("liminal:navigate"));
  window.scrollTo(0, 0);
}

function setupAfterPoll(previous: SetupStatus | null, next: SetupStatus | null): SetupStatus | null {
  return next ?? previous;
}

function App() {
  const [setup, setSetup] = useState<SetupStatus | null>(null);
  const [databaseStatus, setDatabaseStatus] = useState<DatabaseStatus | null>(null);
  const replayCandidate = setup?.history_phase === "running" ? setup.candidate_ruleset : null;
  const [routeSearch, setRouteSearch] = useState(() => typeof window === "undefined" ? "" : window.location.search);

  useEffect(() => {
    let active = true;
    async function refresh() {
      let next: SetupStatus | null = null;
      try {
        const response = await fetch("/api/v1/setup-status", { cache: "no-store" });
        if (!response.ok) throw new Error("Setup status is temporarily unavailable");
        next = await response.json() as SetupStatus;
      } catch { /* Keep the last successful setup state during a transport failure. */ }
      if (active) setSetup((current) => setupAfterPoll(current, next));
    }
    void refresh();
    const timer = window.setInterval(() => void refresh(), 5000);
    return () => { active = false; window.clearInterval(timer); };
  }, []);

  useEffect(() => {
    setDatabaseStatus(null);
    if (!replayCandidate) return;
    let active = true;
    async function refresh() {
      try {
        const response = await fetch("/api/v1/database-status", { cache: "no-store" });
        if (!response.ok) throw new Error("Database status unavailable");
        const next = await response.json() as DatabaseStatus;
        if (active) setDatabaseStatus(next);
      } catch {
        if (active) setDatabaseStatus(null);
      }
    }
    void refresh();
    const timer = window.setInterval(() => void refresh(), 5000);
    return () => { active = false; window.clearInterval(timer); };
  }, [replayCandidate]);

  useEffect(() => {
    const syncRoute = () => setRouteSearch(window.location.search);
    const openInternalLink = (event: MouseEvent) => {
      if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      if (!(event.target instanceof Element)) return;
      const link = event.target.closest<HTMLAnchorElement>("a[href]");
      if (!link || link.hasAttribute("download") || (link.target && link.target !== "_self")) return;
      if (!internalAppDestination(link.href, window.location.href)) return;
      event.preventDefault();
      navigateToAppRoute(link.href);
    };
    window.addEventListener("popstate", syncRoute);
    window.addEventListener("liminal:navigate", syncRoute);
    document.addEventListener("click", openInternalLink);
    return () => {
      window.removeEventListener("popstate", syncRoute);
      window.removeEventListener("liminal:navigate", syncRoute);
      document.removeEventListener("click", openInternalLink);
    };
  }, []);

  if (setup?.phase === "ready") {
    return <ReadyApp setup={setup} status={databaseStatus} routeSearch={routeSearch} />;
  }

  const completed = setup?.completed_days ?? 0;
  const required = setup?.required_days ?? 365;
  const showArchiveProgress = setup?.phase === "downloading_archives" || setup?.phase === "waiting_for_archive";
  const checkpointTotal = setup?.total_checkpoints ?? 0;
  const checkpointCount = Math.min(setup?.completed_checkpoints ?? 0, checkpointTotal);
  const heading = setup?.phase === "waiting_for_archive" ? "Filling archive gap"
    : setup?.phase === "building_history" ? "Building residency history"
    : setup?.phase === "downloading_archives" ? "Downloading combat history"
    : setup?.phase === "needs_attention" ? "Setup needs attention"
    : "Preparing database";
  const detail = setup?.message ?? "Starting database and reference data. This page will update automatically.";

  return <main className="app-shell setup-shell">
    <header className="masthead"><a className="brand" href="/" aria-label="Liminal home"><img src="/liminal-logo.svg" alt="Liminal" /></a></header>
    <section className="setup-panel" aria-live="polite">
      <p className="eyebrow">FIRST RUN · DATABASE FOUNDATION</p>
      <h1>{heading}</h1>
      {detail !== heading && <p className="setup-detail">{detail}</p>}
      {showArchiveProgress && <>
        <div className="setup-progress-label"><span>Historical archive days</span><strong>{completed} / {required}</strong></div>
        <progress max={required} value={completed} aria-label="Historical archive days processed" />
      </>}
      {setup?.phase === "building_history" && <>
        <div className="setup-progress-label"><span>Residency checkpoints</span>
          {checkpointTotal > 0 && <strong>{checkpointCount} / {checkpointTotal}</strong>}
        </div>
        <progress max={checkpointTotal || undefined} value={checkpointTotal > 0 ? checkpointCount : undefined}
          aria-label="Residency checkpoints completed" />
      </>}
      {setup?.phase !== "needs_attention" && <p className="setup-footnote">Search will appear when setup is complete.</p>}
    </section>
    <SiteFooter />
  </main>;
}

function ReadyApp({ setup, status, routeSearch }: { setup: SetupStatus; status: DatabaseStatus | null; routeSearch: string }) {
  return <DatabaseStatusContext.Provider value={{ setup, status }}>
    <UpdateNotice />
    <FavoritesProvider><IntelligenceApp setup={setup} routeSearch={routeSearch} /></FavoritesProvider>
  </DatabaseStatusContext.Provider>;
}

function HeaderUpdateStatus({ setup, status }: { setup: SetupStatus; status: DatabaseStatus | null }) {
  const history = status?.history;
  if (!setup.candidate_ruleset || setup.history_phase !== "running"
    || history?.phase !== "updating" || history.target !== setup.candidate_ruleset) return null;

  const total = setup.total_checkpoints;
  const completed = Math.min(setup.completed_checkpoints, total);
  return <aside className="header-update" role="status" aria-live="polite" aria-label="Database update status">
    <div className="header-update-task">
      <span>Rebuilding residency history</span>
      {total > 0 && <><span>{completed} / {total} checkpoints</span>
        <progress value={completed} max={total} aria-label="History checkpoints completed" /></>}
    </div>
  </aside>;
}

function HeaderUpdateFromContext() {
  const value = useContext(DatabaseStatusContext);
  return value ? <HeaderUpdateStatus {...value} /> : null;
}

function AboutModal({ onClose }: { onClose: () => void }) {
  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  return <div className="killmail-modal-backdrop about-modal-backdrop" role="presentation" onMouseDown={onClose}>
    <section className="killmail-modal about-modal" role="dialog" aria-modal="true" aria-labelledby="about-modal-title" onMouseDown={(event) => event.stopPropagation()}>
      <header><div><p className="eyebrow">About Liminal</p><h2 id="about-modal-title">How Liminal works</h2></div><button className="killmail-close" type="button" onClick={onClose} aria-label="Close about Liminal">×</button></header>
      <p className="about-intro">Liminal turns public killmails from wormhole space into a simple, evidence-based view of who may live in a system.</p>
      <ol className="about-steps"><li>It collects public J-space combat and structure-loss records.</li><li>It groups repeated activity by corporation across days and weeks.</li><li>It labels evidence as Resident, Potential Resident, Past Resident, when the public record supports it.</li></ol>
      <p className="about-note">Public killmails are incomplete. Liminal shows evidence and confidence, not certainty; a structure loss alone does not establish residency.</p>
      <h3>Data sources</h3>
      <ul className="about-sources"><li><a href="https://developers.eveonline.com/" target="_blank" rel="noreferrer">CCP</a> — system, celestial, and type reference data.</li><li><a href="https://data.everef.net/" target="_blank" rel="noreferrer">EVE Ref</a> — historical daily killmail archives.</li><li><a href="https://anoik.is/" target="_blank" rel="noreferrer">Anoik.is</a> — wormhole classes, effects, and connection reference data.</li><li><a href="https://zkillboard.com/" target="_blank" rel="noreferrer">zKillboard</a> — current public combat updates and killmail links.</li></ul>
      <p className="about-legal">The EVE Online logo belongs to CCP Games. This material is used with limited permission of CCP Games. No official affiliation or endorsement by CCP Games is stated or implied.</p>
    </section>
  </div>;
}

type TranquilityStatus = { status: "online" | "vip" | "offline" | "unavailable"; players: number | null };

async function fetchTranquilityStatus(fetcher: typeof fetch = fetch): Promise<TranquilityStatus> {
  try {
    const response = await fetcher("/api/v1/tranquility-status", { cache: "no-store" });
    if (!response.ok) throw new Error("Tranquility status is unavailable");
    const payload = await response.json() as TranquilityStatus;
    if (payload.status === "offline" || payload.status === "unavailable") return { status: payload.status, players: null };
    if (payload.status === "online" && payload.players === null) return { status: "online", players: null };
    if ((payload.status === "online" || payload.status === "vip") && Number.isInteger(payload.players) && payload.players !== null && payload.players >= 0) {
      return payload;
    }
  } catch {
    // A failed ESI request does not establish that Tranquility is offline.
  }
  return { status: "unavailable", players: null };
}

function TranquilityStatusBadge({ status }: { status: TranquilityStatus | null }) {
  const label = status?.status === "online" ? (status.players === null ? "Online" : `Online - ${status.players.toLocaleString("en-US")} players`)
    : status?.status === "vip" ? `VIP mode - ${status.players!.toLocaleString("en-US")} players`
    : status?.status === "offline" ? "Offline"
    : status?.status === "unavailable" ? "Status unavailable"
    : "Checking status";
  return <span className={`tranquility-status is-${status?.status ?? "checking"}`}><span>Tranquility</span><span className="tranquility-dot" aria-hidden="true" /><span>{label}</span></span>;
}

function SiteFooter() {
  const [aboutOpen, setAboutOpen] = useState(false);
  const [tranquility, setTranquility] = useState<TranquilityStatus | null>(null);

  useEffect(() => {
    let active = true;
    async function refresh() {
      const status = await fetchTranquilityStatus();
      if (active) setTranquility(status);
    }
    void refresh();
    const timer = window.setInterval(() => void refresh(), 60_000);
    return () => { active = false; window.clearInterval(timer); };
  }, []);

  return <footer className="site-footer">
    <span className="footer-status"><TranquilityStatusBadge status={tranquility} /></span>
    <span className="footer-tagline">Wormhole Intel for <span className="footer-eve-mark"><img src="/eve-online-logo.svg" alt="EVE Online" width="64" height="25" /></span></span>
    <button className="footer-about" type="button" onClick={() => setAboutOpen(true)}>About</button>
    {aboutOpen && <AboutModal onClose={() => setAboutOpen(false)} />}
  </footer>;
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
  last_active_at: string | null;
  resident_conflict: { opposing_events: number; opposing_days: number; conflict_share: number; filter_applied: boolean };
  activity_window?: { timezone: string; start_hour_utc: number; end_hour_utc: number; observed_events: number } | null;
  limitations: { coverage_below_recommended: boolean; absence_is_not_evidence_of_absence: boolean };
  computed_at: string;
  residency_evidence?: { structure_supported?: boolean; last_supporting_evidence?: string | null };
};

type CorporationProfile = {
  corporation_id: number; name: string | null; ticker: string | null; date_founded: string | null;
  ceo_id?: number | null; ceo_name: string | null; alliance_id?: number | null;
  alliance_name: string | null; member_count: number | null;
  refreshed_at: string | null; status: "fresh" | "stale" | "unavailable";
};
type CorporationCombatProfile = {
  corporation_id: number; status: "available" | "unavailable"; source: "zKillboard";
  danger_ratio?: number; snuggly_ratio?: number; avg_gang_size?: number | null;
  gang_ratio?: number | null; solo_kills?: number | null;
  ships_destroyed?: number | null; ships_lost?: number | null;
};
type CorporationSystemCandidate = Candidate & { solar_system_id: number; j_name: string; system_url: string };
type CorporationHistoryEntry = {
  solar_system_id: number; j_name: string; system_url: string; status: string;
  valid_from: string | null; valid_to: string | null; last_observed_at: string | null;
  confidence: number; evidence?: { window_limited?: boolean; evidence_kind?: string };
  departure_reason?: string | null; departure_evidence?: { detected_at?: string | null } | null;
};
type CorporationReport = {
  ruleset_id: string; corporation_id: number; corporation_name: string | null;
  activity_profile?: {
    lookback_days: number;
    last_active_at: string | null;
    last_active_day: string | null;
    activity_window: Candidate["activity_window"];
    top_pilots: { character_id: number; name: string | null; killmail_count: number; active_days: number; last_active_at: string }[];
    top_ships: { ship_type_id: number; name: string; killmail_count: number; active_days: number; last_active_at: string }[];
    friends?: { corporation_id: number; name: string | null; shared_killmail_count: number; last_shared_at: string }[];
  };
  current_resident_systems: CorporationSystemCandidate[];
  potential_resident_systems: CorporationSystemCandidate[];
  past_resident_systems: CorporationHistoryEntry[];
  possible_past_resident_systems: { solar_system_id: number; j_name: string; system_url: string; status: string; structure_loss_count: number; first_loss_at: string; last_loss_at: string; tier_1_losses: number; tier_2_losses: number }[];
  history: CorporationHistoryEntry[];
  recent_activity: KillmailPreview[];
  recent_activity_total: number;
  recent_activity_as_of: string;
  observed_facts: { public_structure_loss_count: number; structure_losses: StructureLoss[] };
  activity_timeline?: {
    start_day: string; end_day: string;
    systems: { solar_system_id: number; j_name: string; system_url: string; status: string; active_days: string[]; structure_loss_days: string[]; owned_structure_loss_days?: string[] }[];
  };
};

type CharacterProfile = {
  character_id: number; name: string | null; birthday: string | null;
  corporation_id: number | null; corporation_name: string | null;
  alliance_id: number | null; alliance_name: string | null;
  is_ceo: boolean; status: "fresh" | "stale" | "unavailable"; source: "CCP ESI";
};
type EmploymentEntry = { corporation_id: number; corporation_name: string | null;
  valid_from: string; valid_to: string | null; source: string; window_limited: boolean; is_deleted: boolean };
type EmploymentHistory = { character_id: number; status: "fresh" | "stale" | "unavailable";
  history_cutoff: string; source: string; entries: EmploymentEntry[] };
type CharacterEpisode = { solar_system_id: number; j_name: string; system_url: string;
  valid_from: string | null; valid_to: string | null; last_observed_at: string | null;
  status: string; confidence: number; config_version: string; evidence: Record<string, unknown> };
type CharacterActivityProfile = { lookback_days: number; last_active_at: string | null;
  last_active_day: string | null; activity_window: Candidate["activity_window"];
  top_ships: NonNullable<CorporationReport["activity_profile"]>["top_ships"];
  friends: { character_id: number; name: string | null; shared_killmail_count: number; last_shared_at: string }[] };
type CharacterReport = { character_id: number; character_name: string | null; history_cutoff: string;
  residency_rule: string; current_resident_systems: CharacterEpisode[]; potential_resident_systems?: CharacterEpisode[];
  past_resident_systems: CharacterEpisode[]; history: CharacterEpisode[];
  activity_profile: CharacterActivityProfile;
  activity_timeline: NonNullable<CorporationReport["activity_timeline"]>;
  recent_activity: KillmailPreview[]; recent_activity_total: number; recent_activity_as_of: string };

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
  system_name?: string;
  victim_name: string | null;
  victim_corporation_name: string | null;
  victim_corporation_id?: number | null;
  ship_name: string | null;
  ship_type_id: number | null;
  final_blow_name: string | null;
  final_blow_corporation_name: string | null;
  final_blow_corporation_id?: number | null;
  final_blow_ship_name: string | null;
  total_value: number | null;
  is_loss?: boolean;
};

type LiveActivityFeed = {
  as_of: string;
  window_minutes: number;
  minimum_killmails: number;
  systems: {
    solar_system_id: number;
    j_name: string;
    killmail_count: number;
    latest_kill_at: string;
    killmails: KillmailPreview[];
  }[];
};

type CelestialBody = {
  celestial_id: number;
  kind: "star" | "planet" | "moon";
  type_name: string | null;
  orbit_id: number | null;
  celestial_index: number | null;
  orbit_index: number | null;
  position_x: number;
  position_y: number;
  position_z: number;
};

type ProjectedCelestial = {
  body: CelestialBody;
  xAu: number;
  yAu: number;
  distanceAu: number;
  withinDscan: boolean;
};

type ProjectedCelestialLayout = {
  points: ProjectedCelestial[];
  extentAu: number;
  dscanRangeAu: number;
  coveredPlanets: number;
  totalPlanets: number;
};

type SystemReport = {
  system: { solar_system_id: number; j_name: string; wormhole_class: number | null; effect: string | null; statics: { wormhole_code: string; destination_class: string }[]; is_shattered: boolean; can_anchor_structures: boolean; has_npc_stations: boolean; residency_inference_allowed: boolean; celestial_layout: CelestialBody[] };
  reference: SystemReference | null;
  current_likely_residents: Candidate[];
  potential_residents: Candidate[];
  recent_interactions: RecentInteraction[];
  recent_interactions_as_of: string;
  historical_residents: { corporation_id: number; corporation_name: string | null; valid_from: string; valid_to: string | null; last_active_at: string | null; status: string; confidence: number; evidence: { window_limited?: boolean } }[];
  past_residents: SystemReport["historical_residents"];
  possible_past_residents: { corporation_id: number; corporation_name: string | null; structure_loss_count: number; first_loss_at: string; last_loss_at: string; tier_1_losses: number; tier_2_losses: number }[];
  observed_facts: { public_structure_loss_count: number; structure_losses: StructureLoss[] };
  activity_timeline: {
    start_day: string;
    end_day: string;
    corporations: { corporation_id: number; corporation_name: string | null; active_days: string[]; structure_loss_days: string[]; owned_structure_loss_days?: string[] }[];
  };
  coverage: { covered_system_days: number; first_day: string | null; last_day: string | null; everef_system_days: number; r2z2_events: number };
  as_of: string | null;
  score_version: string;
  empty_state_message: string | null;
  limitations: string[];
};

type ConnectionType = { code: string; destination_class: string; source_classes: string[]; lifetime_hours: number | null; max_jump_mass_kg: number | null; total_mass_kg: number | null; mass_regeneration_kg: number | null };
type SystemReference = {
  system_name: string; region_name: string; constellation_name: string;
  class_code: string; class_title: string; effect_name: string | null;
  effect_modifiers: Record<string, string>; statics: ConnectionType[];
  possible_wanderers: ConnectionType[]; wanderer_basis: string;
  star: { type_id: number; type_name: string | null } | null;
  planets: { orbit: number; type_id: number; type_name: string; moon_count: number }[];
  planet_count: number; moon_count: number; map_precision: "schematic";
  exact_celestials: { celestial_id: number; kind: string; type_name: string | null; orbit_id: number | null; celestial_index: number | null; orbit_index: number | null; position: { x: number | null; y: number | null; z: number | null } }[];
  refresh_status?: { source_name: string; status: string; last_attempt_at: string | null; last_success_at: string | null; last_error: string | null }[];
  source: { name: string; version: string; url: string; retrieved_at: string; imported_at: string };
};

type StructureLoss = {
  killmail_id: number;
  occurred_at: string;
  system_name?: string;
  structure_type_id: number | null;
  owner_corporation_id: number | null;
  owner_corporation_name: string | null;
  structure_name: string | null;
  structure_tier: "high_residency" | "medium_utility";
  affected_corporation_id: number | null;
  affected_corporation_name: string | null;
  correlation_kind: string | null;
  residency_supported: boolean | null;
  supported_corporation_ids: number[];
  victim_name: string | null;
  victim_corporation_name: string | null;
  victim_corporation_id?: number | null;
  ship_name: string | null;
  ship_type_id: number | null;
  final_blow_name: string | null;
  final_blow_corporation_name: string | null;
  final_blow_corporation_id?: number | null;
  final_blow_ship_name: string | null;
  total_value: number | null;
};

const LIVE_FEED_LIMIT = 24;
const AU_METERS = 149_597_870_700;

type Vector3 = [number, number, number];

function vectorLength(vector: Vector3) {
  return Math.hypot(vector[0], vector[1], vector[2]);
}

function dot(left: Vector3, right: Vector3) {
  return left[0] * right[0] + left[1] * right[1] + left[2] * right[2];
}

function normalize(vector: Vector3): Vector3 {
  const length = vectorLength(vector);
  return length > 0
    ? [vector[0] / length, vector[1] / length, vector[2] / length]
    : [1, 0, 0];
}

function perpendicularBasis(primary: Vector3, vectors: Vector3[]): Vector3 {
  let best: Vector3 | null = null;
  let bestLength = 0;
  for (const vector of vectors) {
    const projection = dot(vector, primary);
    const residual: Vector3 = [
      vector[0] - projection * primary[0],
      vector[1] - projection * primary[1],
      vector[2] - projection * primary[2],
    ];
    const length = vectorLength(residual);
    if (length > bestLength) {
      best = residual;
      bestLength = length;
    }
  }
  if (best && bestLength > 1e-9) return normalize(best);
  const fallback = ([1, 0, 0] as Vector3);
  const alternate = Math.abs(dot(primary, fallback)) < .9
    ? fallback
    : ([0, 1, 0] as Vector3);
  const projection = dot(alternate, primary);
  return normalize([
    alternate[0] - projection * primary[0],
    alternate[1] - projection * primary[1],
    alternate[2] - projection * primary[2],
  ]);
}

function projectCelestialLayout(
  bodies: CelestialBody[], dscanRangeAu = 14.3,
): ProjectedCelestialLayout | null {
  const usable = bodies.filter((body) =>
    [body.position_x, body.position_y, body.position_z].every(Number.isFinite)
  );
  const star = usable.find((body) => body.kind === "star");
  if (!star || usable.length < 2) return null;
  const origin: Vector3 = [star.position_x, star.position_y, star.position_z];
  const vectors = usable.map((body): Vector3 => [
    (body.position_x - origin[0]) / AU_METERS,
    (body.position_y - origin[1]) / AU_METERS,
    (body.position_z - origin[2]) / AU_METERS,
  ]);
  const furthest = vectors.reduce((current, vector) =>
    vectorLength(vector) > vectorLength(current) ? vector : current,
    ([0, 0, 0] as Vector3),
  );
  const primary = normalize(furthest);
  const secondary = perpendicularBasis(primary, vectors);
  const points = usable.map((body, index): ProjectedCelestial => {
    const vector = vectors[index];
    const distanceAu = vectorLength(vector);
    return {
      body,
      xAu: dot(vector, primary),
      yAu: dot(vector, secondary),
      distanceAu,
      withinDscan: distanceAu <= dscanRangeAu,
    };
  });
  const planets = points.filter((point) => point.body.kind === "planet");
  const maxDistance = points.reduce((maximum, point) => Math.max(maximum, point.distanceAu), 0);
  return {
    points,
    extentAu: Math.max(dscanRangeAu, maxDistance) * 1.08,
    dscanRangeAu,
    coveredPlanets: planets.filter((point) => point.withinDscan).length,
    totalPlanets: planets.length,
  };
}

function celestialIdentity(body: CelestialBody) {
  const type = body.type_name ?? body.kind;
  if (body.kind === "star") return `STAR · ${type}`;
  if (body.kind === "moon") return `PLANET ${body.celestial_index ?? "?"} · MOON ${body.orbit_index ?? "?"} · ${type}`;
  return `PLANET ${body.celestial_index ?? "?"} · ${type}`;
}

function celestialLabel(point: ProjectedCelestial) {
  const coverage = point.withinDscan ? "inside D-scan" : "outside D-scan";
  return `${celestialIdentity(point.body)} · ${point.distanceAu.toFixed(1)} AU · ${coverage}`;
}

function SolarSystemMap({ bodies }: { bodies: CelestialBody[] }) {
  const layout = projectCelestialLayout(bodies);
  if (!layout) return null;
  const glyphScale = layout.extentAu;
  const tooltipWidth = layout.extentAu * 3.2;
  const tooltipHeight = layout.extentAu * .5;
  const tooltipPadding = layout.extentAu * .12;
  const tooltipFontSize = layout.extentAu * .16;
  const clamp = (value: number, minimum: number, maximum: number) => Math.min(maximum, Math.max(minimum, value));
  return <figure className="solar-system-map" aria-label="Solar system layout">
    <figcaption><span>D-SCAN · {layout.dscanRangeAu.toFixed(1)} AU</span><strong>{layout.coveredPlanets}/{layout.totalPlanets} PLANETS</strong></figcaption>
    <svg
      viewBox={`${-layout.extentAu * 2} ${-layout.extentAu} ${layout.extentAu * 4} ${layout.extentAu * 2}`}
      role="group"
      aria-label={`Sun-centered system layout. ${layout.coveredPlanets} of ${layout.totalPlanets} planets are within ${layout.dscanRangeAu.toFixed(1)} AU.`}
    >
      <circle className="dscan-range" cx="0" cy="0" r={layout.dscanRangeAu} />
      <line className="system-axis" x1={-layout.extentAu * 2} x2={layout.extentAu * 2} y1="0" y2="0" />
      <line className="system-axis" x1="0" x2="0" y1={-layout.extentAu} y2={layout.extentAu} />
      {layout.points.map((point) => {
        const pointY = -point.yAu;
        const preferredY = pointY - tooltipHeight - tooltipPadding;
        const tooltipY = clamp(
          preferredY < -layout.extentAu + tooltipPadding ? pointY + tooltipPadding : preferredY,
          -layout.extentAu + tooltipPadding,
          layout.extentAu - tooltipHeight - tooltipPadding,
        );
        const tooltipX = clamp(
          point.xAu - tooltipWidth / 2,
          -layout.extentAu * 2 + tooltipPadding,
          layout.extentAu * 2 - tooltipWidth - tooltipPadding,
        );
        const label = celestialLabel(point);
        const coverage = `${point.distanceAu.toFixed(1)} AU · ${point.withinDscan ? "INSIDE D-SCAN" : "OUTSIDE D-SCAN"}`;
        return <Fragment key={point.body.celestial_id}>
          <g
            className={`celestial-point ${point.body.kind} ${point.withinDscan ? "inside" : "outside"}`}
            transform={`translate(${point.xAu} ${pointY})`}
            tabIndex={0}
            role="img"
            aria-label={label}
          >
            <title>{label}</title>
            {point.body.kind === "star"
              ? <rect x={-glyphScale * .024} y={-glyphScale * .024} width={glyphScale * .048} height={glyphScale * .048} />
              : <circle r={glyphScale * (point.body.kind === "planet" ? .016 : .009)} />}
          </g>
          <g className="celestial-tooltip" aria-hidden="true" transform={`translate(${tooltipX} ${tooltipY})`}>
            <rect width={tooltipWidth} height={tooltipHeight} />
            <text x={tooltipPadding} y={tooltipFontSize} fontSize={tooltipFontSize}>
              <tspan x={tooltipPadding}>{celestialIdentity(point.body)}</tspan>
              <tspan x={tooltipPadding} dy={tooltipFontSize * 1.35}>{coverage}</tspan>
            </text>
          </g>
        </Fragment>;
      })}
      <g className="system-scale" aria-label="5 AU scale">
        <line x1={-layout.extentAu + 1} x2={-layout.extentAu + 6} y1={layout.extentAu - 1.25} y2={layout.extentAu - 1.25} />
        <text x={-layout.extentAu + 3.5} y={layout.extentAu - 1.8} textAnchor="middle" fontSize={layout.extentAu * .16}>5 AU</text>
      </g>
    </svg>
  </figure>;
}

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

function staticDisplayRank(destinationClass: string) {
  const label = staticLabel(destinationClass);
  const wormholeClass = label.match(/^C(\d)$/)?.[1];
  if (wormholeClass) return Number(wormholeClass);
  if (label === "HS") return 100;
  if (label === "LS") return 101;
  if (label === "NS") return 102;
  return 50;
}

function SystemIdentity({ system, reference }: { system: SystemReport["system"]; reference?: SystemReference | null }) {
  const hasMap = projectCelestialLayout(system.celestial_layout) !== null;
  const sortedStatics = [...system.statics].sort((left, right) => {
    const rank = staticDisplayRank(left.destination_class) - staticDisplayRank(right.destination_class);
    return rank || staticLabel(left.destination_class).localeCompare(staticLabel(right.destination_class));
  });
  const systemDetails = [
    system.wormhole_class ? `C${system.wormhole_class}` : "CLASS UNKNOWN",
    system.effect ?? "VANILLA",
    sortedStatics.length
      ? `${sortedStatics.map((entry) => staticLabel(entry.destination_class)).join(" / ")} Statics`
      : "NO STATIC DATA",
  ].join(" · ");
  const effectKey = (system.effect ?? "vanilla").toLowerCase().replace(" variable", "").replaceAll(" ", "-");
  const connection = (code: string, destination: string) => <span className="connection-label" key={code}><b>{code}</b><span>{staticLabel(destination)}</span></span>;
  return <div className={`system-inline${hasMap ? " has-map" : ""}`} data-effect={effectKey}>
    <div className="system-profile-identity"><div className="system-primary"><div className="system-inline-copy"><div className="favorite-title">
      <h1>{system.j_name}</h1>
      <FavoriteButton favorite={{ kind: "system", id: system.solar_system_id, label: system.j_name }} />
    </div></div>
      <p className="system-inline-details" aria-label={systemDetails}><span>{system.wormhole_class ? `C${system.wormhole_class}` : "CLASS UNKNOWN"}</span><span className="profile-effect">{system.effect ?? "VANILLA"}</span><span>{sortedStatics.length ? `${sortedStatics.map(entry => staticLabel(entry.destination_class)).join("|")} Statics` : "NO STATIC DATA"}</span></p>
    </div>{system.effect && <img className="system-effect-image" src={`/effects/${effectKey}.png`} alt={system.effect} />}</div>
    {reference && <div className="system-reference-facts"><dl className="system-connections"><div><dt>Statics</dt><dd>{sortedStatics.map(entry => connection(entry.wormhole_code, entry.destination_class))}</dd></div><div><dt>Wandering</dt><dd>{reference.possible_wanderers.length ? reference.possible_wanderers.map(entry => connection(entry.code, entry.destination_class)) : <span className="reference-unavailable">None listed</span>}</dd></div><div><dt>Region</dt><dd><span className="reference-label">{reference.region_name}</span></dd></div><div><dt>Constellation</dt><dd><span className="reference-label">{reference.constellation_name}</span></dd></div></dl><dl className="system-effects">{Object.entries(reference.effect_modifiers).map(([name, value]) => <div key={name}><dt>{name.replaceAll("_", " ")}: </dt><dd>{value}</dd></div>)}</dl></div>}
  </div>;
}

function timelineWeek(day: string, startDay: string, endDay: string) {
  const start = Date.parse(`${startDay.slice(0, 10)}T00:00:00Z`);
  const end = Date.parse(`${endDay.slice(0, 10)}T00:00:00Z`);
  const observed = Date.parse(`${day.slice(0, 10)}T00:00:00Z`);
  if (observed < start || observed > end) return -1;
  const lastWeek = Math.floor((end - start) / (7 * 24 * 60 * 60 * 1000));
  return lastWeek - Math.floor((end - observed) / (7 * 24 * 60 * 60 * 1000));
}

function timelineWeekBounds(startDay: string, endDay: string, week: number) {
  const timelineStart = new Date(`${startDay.slice(0, 10)}T00:00:00Z`);
  const timelineEnd = new Date(`${endDay.slice(0, 10)}T00:00:00Z`);
  const lastWeek = Math.floor((timelineEnd.getTime() - timelineStart.getTime()) / (7 * 24 * 60 * 60 * 1000));
  const end = new Date(timelineEnd);
  end.setUTCDate(end.getUTCDate() - (lastWeek - week) * 7);
  const start = new Date(end);
  start.setUTCDate(start.getUTCDate() - 6);
  return [
    (start < timelineStart ? timelineStart : start).toISOString().slice(0, 10),
    end.toISOString().slice(0, 10),
  ];
}

function timelineDateLabel(value: string) {
  const [year, month, day] = value.slice(0, 10).split("-").map(Number);
  return `${day} ${["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][month - 1]} ${year}`;
}

function residencyLabel(status: string) {
  switch (status) {
    case "current_resident":
    case "resident_candidate":
    case "resident": return "Resident";
    case "potential_resident": return "Potential Resident";
    case "likely_moved_out": return "Likely Moved Out";
    case "likely_evicted": return "Past Resident"; // Frozen legacy rollback history only.
    case "possible_past_resident": return "Possible Past Resident";
    default: return "Recorded";
  }
}

function candidateLabel(kind: "resident" | "potential" | "visitor") {
  return kind === "visitor" ? "Observed visitor" : residencyLabel(kind === "potential" ? "potential_resident" : "resident");
}

function activityTimelineStatuses(report: SystemReport) {
  const statuses = new Map<number, string>();
  for (const resident of report.possible_past_residents) statuses.set(resident.corporation_id, residencyLabel("possible_past_resident"));
  for (const resident of report.past_residents) {
    statuses.set(resident.corporation_id, residencyLabel(resident.status));
  }
  for (const [candidates, kind] of [[report.potential_residents, "potential"], [report.current_likely_residents, "resident"]] as const) {
    for (const candidate of candidates) {
      statuses.set(candidate.corporation_id, candidateLabel(kind));
    }
  }
  return statuses;
}

const VIRTUAL_ROW_OVERSCAN = 4;
const VIRTUAL_ROW_INITIAL_VIEWPORT = 600;

function VirtualRows<T>({
  items,
  rowHeight,
  className,
  role,
  ariaLabel,
  renderRow,
}: {
  items: T[];
  rowHeight: number;
  className: string;
  role?: "rowgroup";
  ariaLabel: string;
  renderRow: (item: T) => ReactNode;
}) {
  const viewportRef = useRef<HTMLDivElement>(null);
  const [scrollTop, setScrollTop] = useState(0);
  const [viewportHeight, setViewportHeight] = useState(VIRTUAL_ROW_INITIAL_VIEWPORT);

  useEffect(() => {
    const viewport = viewportRef.current;
    if (!viewport) return;
    const measure = () => setViewportHeight(viewport.clientHeight || VIRTUAL_ROW_INITIAL_VIEWPORT);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(viewport);
    return () => observer.disconnect();
  }, []);

  const firstRow = Math.max(0, Math.floor(scrollTop / rowHeight) - VIRTUAL_ROW_OVERSCAN);
  const lastRow = Math.min(items.length, Math.ceil((scrollTop + viewportHeight) / rowHeight) + VIRTUAL_ROW_OVERSCAN);
  return <div ref={viewportRef} className={className} role={role} tabIndex={0} aria-label={ariaLabel} onScroll={(event) => setScrollTop(event.currentTarget.scrollTop)}>
    <div style={{ height: firstRow * rowHeight }} aria-hidden="true" />
    {items.slice(firstRow, lastRow).map(renderRow)}
    <div style={{ height: (items.length - lastRow) * rowHeight }} aria-hidden="true" />
  </div>;
}

function useDesktopTimelineVirtualization() {
  const [enabled, setEnabled] = useState(() => typeof window === "undefined" || window.matchMedia("(min-width: 761px)").matches);
  useEffect(() => {
    const query = window.matchMedia("(min-width: 761px)");
    const update = () => setEnabled(query.matches);
    update();
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);
  return enabled;
}

type WeeklyTimelineRow = { id: number; label: string; url: string; statusLabel?: string; active_days: string[]; structure_loss_days: string[] };

function WeeklyActivityTimeline({ startDay, endDay, rows, columnLabel, tableLabel, externalLinks = false, emptyMessage, showStructureLosses = true }: {
  startDay: string; endDay: string; rows: WeeklyTimelineRow[]; columnLabel: string; tableLabel: string; externalLinks?: boolean; emptyMessage?: string; showStructureLosses?: boolean;
}) {
  const weekCount = Math.ceil((Date.parse(`${endDay.slice(0, 10)}T00:00:00Z`) - Date.parse(`${startDay.slice(0, 10)}T00:00:00Z`) + 24 * 60 * 60 * 1000) / (7 * 24 * 60 * 60 * 1000));
  const today = endDay.slice(0, 10);
  const virtualizeRows = useDesktopTimelineVirtualization();
  if (!Number.isFinite(weekCount) || weekCount < 1) return null;
  if (!rows.length) return emptyMessage
    ? <section className="activity-timeline" aria-label="Activity timeline"><div className="activity-timeline-heading"><h2>Activity timeline</h2></div><p className="section-empty">{emptyMessage}</p></section>
    : null;
  const renderRow = (row: WeeklyTimelineRow) => {
    const activeDaysByWeek = new Map<number, number>();
    for (const day of row.active_days) {
      const week = timelineWeek(day, startDay, endDay);
      if (week >= 0 && week < weekCount) activeDaysByWeek.set(week, (activeDaysByWeek.get(week) ?? 0) + 1);
    }
    const activeWeeks = new Set(activeDaysByWeek.keys());
    const structureLossWeeks = new Set(row.structure_loss_days.map((day) => timelineWeek(day, startDay, endDay)).filter((week) => week >= 0 && week < weekCount));
    return <div className="activity-timeline-row" role="row" key={row.id}>
      <strong role="cell" className={row.statusLabel ? "activity-timeline-row-with-status" : undefined}><a href={row.url} target={externalLinks ? "_blank" : undefined} rel={externalLinks ? "noreferrer" : undefined}>{row.label}</a>{row.statusLabel && <small className="activity-timeline-row-status">{row.statusLabel}</small>}</strong>
      <div className="activity-weeks" role="cell" aria-label={`${row.label} weekly activity`}>
        {Array.from({ length: weekCount }, (_, week) => {
          const [weekStart, weekEnd] = timelineWeekBounds(startDay, endDay, week);
          const activeDays = activeDaysByWeek.get(week) ?? 0;
          const activeLabel = `${activeDays} active day${activeDays === 1 ? "" : "s"}`;
          const lossLabel = structureLossWeeks.has(week)
            ? " · structure loss observed: owned by this corporation" : "";
          const intervalLabel = `${timelineDateLabel(weekStart)} — ${timelineDateLabel(weekEnd)}`;
          return <span key={week} tabIndex={0} data-tooltip={`${intervalLabel}\n${activeLabel}${lossLabel}`} className={`activity-week${structureLossWeeks.has(week) ? " structure-loss" : activeWeeks.has(week) ? " active" : ""}`} aria-label={`${intervalLabel}: ${activeLabel}${lossLabel.replace(" · ", "; ")}`} />;
        })}
      </div>
    </div>;
  };
  return <section className="activity-timeline" aria-label="Activity timeline">
    <div className="activity-timeline-heading"><h2>Activity timeline</h2><div className="activity-timeline-legend" aria-label="Activity timeline legend"><span><i className="activity-legend-square active" aria-hidden="true" />Active</span>{showStructureLosses && <span><i className="activity-legend-square structure-loss" aria-hidden="true" />Structure losses</span>}</div></div>
    <div className="activity-timeline-table" role="table" aria-label={tableLabel}>
      <div className="activity-timeline-columns" role="row"><span role="columnheader">{columnLabel}</span><span className="activity-archive-column" role="columnheader"><time dateTime={startDay.slice(0, 10)}>{timelineDateLabel(startDay)}</time><span>Archive · {weekCount} weeks</span><time className="activity-archive-today" dateTime={today}>{timelineDateLabel(today)}</time></span></div>
      {virtualizeRows
        ? <VirtualRows items={rows} rowHeight={44} className="activity-timeline-rows activity-timeline-rows-virtualized" role="rowgroup" ariaLabel={`${columnLabel} activity rows`} renderRow={renderRow} />
        : <div className="activity-timeline-rows" role="rowgroup" tabIndex={0} aria-label={`${columnLabel} activity rows`}>{rows.map(renderRow)}</div>}
    </div>
  </section>;
}

function ResidencyActivityTimeline({ timeline, statuses }: {
  timeline: SystemReport["activity_timeline"]; statuses: Map<number, string>;
}) {
  const corporations = [...timeline.corporations].sort((left, right) => {
    const residentDifference = Number((statuses.get(right.corporation_id) ?? "").startsWith("Resident")) - Number((statuses.get(left.corporation_id) ?? "").startsWith("Resident"));
    if (residentDifference) return residentDifference;
    const activityDifference = right.active_days.length - left.active_days.length;
    if (activityDifference) return activityDifference;
    return (left.corporation_name ?? "").localeCompare(right.corporation_name ?? "");
  });
  return <WeeklyActivityTimeline startDay={timeline.start_day} endDay={timeline.end_day}
    rows={corporations.map((entry) => ({ id: entry.corporation_id, label: entry.corporation_name ?? "Corporation name pending",
      url: `https://zkillboard.com/corporation/${entry.corporation_id}/`, active_days: entry.active_days,
      structure_loss_days: entry.structure_loss_days }))}
    columnLabel="Corporation" tableLabel="Corporation activity by week" externalLinks />;
}

function CorporationActivityTimeline({ timeline }: { timeline: NonNullable<CorporationReport["activity_timeline"]> }) {
  return <WeeklyActivityTimeline startDay={timeline.start_day} endDay={timeline.end_day}
    rows={timeline.systems.map((entry) => ({ id: entry.solar_system_id, label: entry.j_name,
      url: entry.system_url, statusLabel: residencyLabel(entry.status),
      active_days: entry.active_days, structure_loss_days: entry.structure_loss_days }))}
    columnLabel="System" tableLabel="Corporation activity by system and week"
    emptyMessage="No resident or potential resident systems are inferred from the published evidence." />;
}

function CharacterActivityTimeline({ timeline }: { timeline: CharacterReport["activity_timeline"] }) {
  return <WeeklyActivityTimeline startDay={timeline.start_day} endDay={timeline.end_day}
    rows={timeline.systems.map((entry) => ({ id: entry.solar_system_id, label: entry.j_name,
      url: entry.system_url, statusLabel: residencyLabel(entry.status),
      active_days: entry.active_days, structure_loss_days: [] }))}
    columnLabel="System" tableLabel="Character activity by system and week"
    showStructureLosses={false}
    emptyMessage="No systems currently have a character residency label from direct public activity." />;
}

function percent(value: number) { return `${Math.round(value * 100)}%`; }

function relativeTime(value: string, now = Date.now()) {
  const seconds = Math.max(0, Math.floor((now - new Date(value).getTime()) / 1000));
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)} minute${Math.floor(seconds / 60) === 1 ? "" : "s"} ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ${Math.floor(seconds % 3600 / 60)}m ago`;
  return `${Math.floor(seconds / 86400)}d ${Math.floor(seconds % 86400 / 3600)}h ago`;
}

function eveTime(hour: number) { return `${String(hour).padStart(2, "0")}:00`; }

function formatDate(value: string | null, time = false) {
  if (!value) return "Not yet available";
  const timestamp = time || value.includes("T") ? value : `${value}T00:00:00Z`;
  return new Intl.DateTimeFormat(undefined, time ? { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" } : { dateStyle: "medium", timeZone: "UTC" }).format(new Date(timestamp));
}

function corporationLastActive(report: CorporationReport | null) {
  const profile = report?.activity_profile;
  const latestFeedTime = report?.recent_activity?.[0]?.occurred_at;
  const exactTime = [profile?.last_active_at, latestFeedTime]
    .filter((value): value is string => Boolean(value))
    .sort((left, right) => Date.parse(right) - Date.parse(left))[0];
  if (exactTime && (!profile?.last_active_day || exactTime.slice(0, 10) >= profile.last_active_day)) {
    return `${formatDate(exactTime, true)} UTC`;
  }
  return profile?.last_active_day ? `${timelineDateLabel(profile.last_active_day)} (day only)` : "Not yet available";
}

function isk(value: number | null) {
  return value === null ? "Value unavailable" : `ISK ${Math.round(value).toLocaleString()}`;
}

function ResultGrid({ count, label, className, children }: { count: number; label: string; className?: string; children: ReactNode }) {
  const canOverflowTwoRows = count > 2;
  const classes = ["result-grid", className, canOverflowTwoRows ? "is-scrollable" : null].filter(Boolean).join(" ");
  return <div
    className={classes}
    role={canOverflowTwoRows ? "region" : undefined}
    aria-label={canOverflowTwoRows ? label : undefined}
    tabIndex={canOverflowTwoRows ? 0 : undefined}
  >{children}</div>;
}

const NPC_CORPORATION_CUTOFF = 2_000_000;
const isNpcCorporation = (corporationId: number | null | undefined) =>
  corporationId != null && corporationId > 0 && corporationId < NPC_CORPORATION_CUTOFF;

function CorporationIdentity({ corporationId, name, alliance, showMarker = true }: { corporationId: number; name: string | null; alliance: Alliance | null; showMarker?: boolean }) {
  const displayName = name ?? "Corporation name pending";
  return <div className="corporation-identity">{showMarker && <span className="status-square" aria-hidden="true" />}<div><h3><a href={`/?corporation=${corporationId}`}>{displayName}</a></h3>{alliance && <p className="alliance-name">ALLIANCE · {alliance.alliance_name ?? "Name pending"}</p>}</div></div>;
}

function CorporationImage({ corporationId }: { corporationId: number }) {
  return <img className="result-card-image corporation-logo" src={`https://images.evetech.net/corporations/${corporationId}/logo?size=128`} alt="" loading="lazy" decoding="async" />;
}

function CandidateActivityDetails({ candidate }: { candidate: Candidate }) {
  const activityWindow = candidate.activity_window;
  const lastActive = candidate.last_active_at
    ? relativeTime(candidate.last_active_at)
    : `${candidate.persistence.days_since_last_active}d ago`;
  return <dl className="evidence-grid">
      <div><dt>Timezone</dt><dd>{activityWindow?.timezone ?? "Not yet available"}</dd></div><div><dt>Typical activity</dt><dd>{activityWindow ? `${eveTime(activityWindow.start_hour_utc)}–${eveTime(activityWindow.end_hour_utc)}` : "Not yet available"}</dd></div><div><dt>Last active in system</dt><dd>{lastActive}</dd></div>{candidate.resident_conflict.filter_applied && <div><dt>Resident conflict</dt><dd>{candidate.resident_conflict.opposing_events} fights</dd></div>}
    </dl>;
}

function CandidateCard({ candidate, kind }: { candidate: Candidate; kind: "resident" | "potential" | "visitor" }) {
  const label = candidateLabel(kind);
  return <article className={`candidate-card ${kind} result-card`}><div className="result-card-layout">
    <div className="result-card-content"><p className="candidate-kicker">{label}</p><CorporationIdentity corporationId={candidate.corporation_id} name={candidate.corporation_name} alliance={candidate.alliance} showMarker={false} /><CandidateActivityDetails candidate={candidate} /></div>
    <div className="result-card-media"><CorporationImage corporationId={candidate.corporation_id} /></div>
  </div></article>;
}

function HistoricalResidentCard({ resident }: { resident: SystemReport["historical_residents"][number] }) {
  const status = residencyLabel(resident.status);
  const lastActive = resident.last_active_at ?? resident.valid_to;
  return <article className="candidate-card historical-resident result-card"><div className="result-card-layout"><div className="result-card-content">
    <p className="candidate-kicker">{status}</p><CorporationIdentity corporationId={resident.corporation_id} name={resident.corporation_name} alliance={null} showMarker={false} />
    <dl className="evidence-grid"><div><dt>Resident until</dt><dd>{lastActive ? timelineDateLabel(lastActive) : "Not yet available"}</dd></div></dl>
  </div><div className="result-card-media"><CorporationImage corporationId={resident.corporation_id} /></div></div></article>;
}

function PossiblePastResidentCard({ resident }: { resident: SystemReport["possible_past_residents"][number] }) {
  return <article className="candidate-card possible-past-resident result-card"><div className="result-card-layout"><div className="result-card-content"><p className="candidate-kicker">{residencyLabel("possible_past_resident")}</p><CorporationIdentity corporationId={resident.corporation_id} name={resident.corporation_name} alliance={null} showMarker={false} /><dl className="evidence-grid"><div><dt>Home-capable losses</dt><dd>{resident.structure_loss_count} ({resident.tier_1_losses} Upwell, {resident.tier_2_losses} POS towers)</dd></div><div><dt>Losses observed</dt><dd>{formatDate(resident.first_loss_at)} – {formatDate(resident.last_loss_at)}</dd></div></dl><p className="result-card-note">Structure ownership suggests possible residency. Occupancy dates are not established.</p></div><div className="result-card-media"><CorporationImage corporationId={resident.corporation_id} /></div></div></article>;
}

function StructureLossesSection({ report, context = "system" }: {
  report: { observed_facts?: { structure_losses: StructureLoss[] } };
  context?: "system" | "corporation";
}) {
  const losses = report.observed_facts?.structure_losses ?? [];
  const [clock, setClock] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setClock(Date.now()), 30_000);
    return () => window.clearInterval(timer);
  }, []);
  return <section className="section-block structure-losses"><div className="section-heading"><div><h2>Structure losses</h2></div><span>{losses.length} LOSS{losses.length === 1 ? "" : "ES"}</span></div>
    {losses.length ? <ResultGrid count={losses.length} label="Structure losses" className="live-feed-list">{losses.map((loss) => <LiveKillCard key={loss.killmail_id} killmail={{
      killmail_id: loss.killmail_id,
      occurred_at: loss.occurred_at,
      system_name: loss.system_name,
      victim_name: loss.victim_name ?? loss.owner_corporation_name,
      victim_corporation_name: loss.victim_corporation_name ?? loss.owner_corporation_name,
      victim_corporation_id: loss.victim_corporation_id ?? loss.owner_corporation_id,
      ship_name: loss.ship_name ?? loss.structure_name,
      ship_type_id: loss.ship_type_id ?? loss.structure_type_id,
      final_blow_name: loss.final_blow_name,
      final_blow_corporation_name: loss.final_blow_corporation_name,
      final_blow_corporation_id: loss.final_blow_corporation_id,
      final_blow_ship_name: loss.final_blow_ship_name,
      total_value: loss.total_value,
    }} clock={clock} systemName={context === "corporation" ? loss.system_name : undefined} />)}</ResultGrid> : <p className="section-empty">{context === "corporation" ? "No structure losses recorded for this corporation." : "No structure loses records in this system."}</p>}
  </section>;
}

function LiveKillCard({
  killmail, systemName, regionName, clock,
}: {
  killmail: KillmailPreview;
  systemName?: string;
  regionName?: string | null;
  clock: number;
}) {
  const victimCorporation = isNpcCorporation(killmail.victim_corporation_id)
    ? null : killmail.victim_corporation_name ?? "Unknown corporation";
  const finalBlowCorporation = isNpcCorporation(killmail.final_blow_corporation_id)
    ? null : killmail.final_blow_corporation_name;
  return <a className="killmail-preview live-kill result-card" href={`https://zkillboard.com/kill/${killmail.killmail_id}/`} target="_blank" rel="noreferrer">
    <div className="killmail-preview-copy result-card-content">
      <h3>{killmail.is_loss === undefined ? "" : killmail.is_loss ? "Loss · " : "Kill · "}{killmail.victim_name ?? "Unknown pilot"}{victimCorporation ? ` (${victimCorporation})` : ""} | {killmail.ship_name ?? "Unknown ship"} | Killmail</h3>
      <p>{killmail.victim_name ?? "An unknown pilot"}{victimCorporation ? ` (${victimCorporation})` : ""} lost their {killmail.ship_name ?? "ship"} in {systemName ?? killmail.system_name ?? "this system"}{regionName ? ` (${regionName})` : ""}. {killmail.final_blow_name ? `Final blow by ${killmail.final_blow_name}${finalBlowCorporation ? ` (${finalBlowCorporation})` : ""}${killmail.final_blow_ship_name ? ` flying a ${killmail.final_blow_ship_name}` : ""}. ` : ""}Total value: {isk(killmail.total_value)}.</p>
      <span><time dateTime={killmail.occurred_at} title={`${formatDate(killmail.occurred_at, true)} UTC`}>{relativeTime(killmail.occurred_at, clock)}</time> · Killmail {killmail.killmail_id} ↗</span>
    </div>
    <div className="result-card-media">{killmail.ship_type_id ? <img className="result-card-image live-kill-image" src={`https://images.evetech.net/types/${killmail.ship_type_id}/render?size=128`} alt="" loading="lazy" decoding="async" /> : <div className="result-card-placeholder live-kill-image-placeholder" aria-hidden="true">◇</div>}</div>
  </a>;
}

function RecentKillListSection({ kills, total, asOf, systemName, regionName, characterFeed = false }: {
  kills: KillmailPreview[]; total: number; asOf: string;
  systemName?: string; regionName?: string | null; characterFeed?: boolean;
}) {
  const [clock, setClock] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setClock(Date.now()), 30_000);
    return () => window.clearInterval(timer);
  }, []);
  const orderedKills = [...kills].sort((left, right) =>
    Date.parse(right.occurred_at) - Date.parse(left.occurred_at)
  );
  const displayedKills = orderedKills.slice(0, LIVE_FEED_LIMIT);
  return <section className="section-block visitors">
    <div className="section-heading"><div><h2>Recent activity</h2></div><span>LAST 24 HOURS · {total > LIVE_FEED_LIMIT ? `NEWEST ${LIVE_FEED_LIMIT} / ${total}` : `${total} ${characterFeed ? `EVENT${total === 1 ? "" : "S"}` : `KILL${total === 1 ? "" : "S"}`}`}</span></div>
    {asOf && <p className="recent-refresh">Updated {formatDate(asOf, true)} UTC · New public kills{characterFeed ? " and losses" : ""} appear automatically.</p>}
    {total ? <ResultGrid count={displayedKills.length} label="Recent kills" className="live-feed-list">{displayedKills.map((killmail) =>
      <LiveKillCard key={killmail.killmail_id} killmail={killmail} systemName={systemName} regionName={regionName} clock={clock} />
    )}</ResultGrid> : <p className="section-empty">No recent activity recorded in the last 24h.</p>}
  </section>;
}

function RecentInteractionsSection({ interactions, asOf, systemName, regionName }: { interactions: RecentInteraction[]; asOf: string; systemName?: string; regionName?: string | null }) {
  const uniqueKills = new Map<number, KillmailPreview>();
  for (const interaction of interactions) {
    for (const killmail of interaction.killmails) {
      if (!uniqueKills.has(killmail.killmail_id)) uniqueKills.set(killmail.killmail_id, killmail);
    }
  }
  return <RecentKillListSection kills={[...uniqueKills.values()]} total={uniqueKills.size}
    asOf={asOf} systemName={systemName} regionName={regionName} />;
}

function CorporationRecentActivitySection({ report }: { report: CorporationReport }) {
  return <RecentKillListSection kills={report.recent_activity ?? []}
    total={report.recent_activity_total ?? 0}
    asOf={report.recent_activity_as_of ?? ""} />;
}

function startLiveFeedPolling<Update>(
  url: string, onUpdate: (update: Update) => void,
  options: { immediate?: boolean; skipWhenHidden?: boolean; onFailure?: () => void } = {},
) {
  let active = true;
  let inFlight = false;
  async function refreshFeed() {
    if (!active || inFlight || (options.skipWhenHidden && document.hidden)) return;
    inFlight = true;
    try {
      const response = await fetch(url, { cache: "no-store" });
      if (!response.ok) throw new Error("Feed unavailable");
      const update = await response.json() as Update;
      if (active) onUpdate(update);
    } catch { if (active) options.onFailure?.(); }
    finally { inFlight = false; }
  }
  const timer = window.setInterval(refreshFeed, 10000);
  const onVisible = () => { if (!document.hidden) void refreshFeed(); };
  document.addEventListener("visibilitychange", onVisible);
  if (options.immediate) void refreshFeed();
  return () => { active = false; window.clearInterval(timer); document.removeEventListener("visibilitychange", onVisible); };
}

function startLiveActivityPolling(onUpdate: (feed: LiveActivityFeed) => void, onFailure: () => void) {
  return startLiveFeedPolling("/api/v1/live-activity", onUpdate,
    { immediate: true, skipWhenHidden: true, onFailure });
}

function startRecentFeedPolling(
  system: string,
  onUpdate: (update: Pick<SystemReport, "recent_interactions" | "recent_interactions_as_of">) => void,
) {
  return startLiveFeedPolling(`/api/v1/systems/${encodeURIComponent(system)}/recent-interactions`, onUpdate);
}

function startCorporationFeedPolling(
  corporationId: number,
  onUpdate: (update: Pick<CorporationReport, "recent_activity" | "recent_activity_total" | "recent_activity_as_of">) => void,
) {
  return startLiveFeedPolling(`/api/v1/corporations/${corporationId}/recent-activity`, onUpdate);
}

type SearchSuggestion = { kind: "system" | "corporation" | "character"; id: number; label: string; detail: string; href: string };

async function resolveSubmittedSearch(query: string, search: typeof fetch = fetch): Promise<string> {
  const term = query.trim();
  const resultsUrl = `/?q=${encodeURIComponent(term)}`;
  try {
    const response = await search(`/api/v1/search?q=${encodeURIComponent(term)}`);
    if (!response.ok) return resultsUrl;
    const result = await response.json() as { matches: SearchSuggestion[]; has_more: boolean };
    const exactMatches = result.matches.filter((match) =>
      match.label.localeCompare(term, undefined, { sensitivity: "accent" }) === 0 || String(match.id) === term ||
      (match.kind === "system" && /^\d{6}$/.test(term) && match.label.toUpperCase() === `J${term}`),
    );
    const exactCharacter = exactMatches.find((match) => match.kind === "character");
    if (exactCharacter) return exactCharacter.href;
    if (exactMatches.length === 1) return exactMatches[0].href;
    if (!result.has_more && result.matches.length === 1) return result.matches[0].href;
  } catch {
    // Keep the results page available when lookup fails.
  }
  return resultsUrl;
}
const searchKindLabel = (kind: SearchSuggestion["kind"]) => kind === "system" ? "System" : kind === "corporation" ? "Corporation" : "Character";

function UnifiedSearchResults({ matches, hasMore, lookupStatus }: { matches: SearchSuggestion[]; hasMore: boolean; lookupStatus: string }) {
  if (!matches.length) {
    const message = lookupStatus === "unavailable"
      ? "No local system, corporation, or character match was found. Public exact-name lookup is unavailable."
      : "No matching system, corporation, or character was found. Partial public name discovery is not exhaustive.";
    return <p className="section-empty">{message}</p>;
  }
  return <div className="unified-search-results" aria-label="Search results">
    {matches.map((match) => <a className="result-card search-result-card" key={`${match.kind}-${match.id}`} href={match.href}>
      <span><span className="search-result-kind">{searchKindLabel(match.kind)}</span><strong>{match.label}</strong><small>{match.detail}</small></span>
      <span aria-hidden="true">↗</span>
    </a>)}
    {hasMore && <p className="search-suggestions-more">Keep typing to narrow results.</p>}
  </div>;
}

function SearchSuggestionList({ id, label, suggestions, activeIndex, hasMore, onActivate, onSelect }: {
  id: string; label: string; suggestions: SearchSuggestion[]; activeIndex: number;
  hasMore: boolean; onActivate: (index: number) => void; onSelect: (suggestion: SearchSuggestion) => void;
}) {
  return <div id={id} className="search-suggestions" role="listbox" aria-label={label}>
    {suggestions.map((suggestion, index) => <a key={`${suggestion.kind}-${suggestion.id}`} id={`${id}-${index}`}
      role="option" aria-selected={index === activeIndex} className={`search-suggestion${index === activeIndex ? " is-active" : ""}`}
      href={suggestion.href} onMouseEnter={() => onActivate(index)}
      onMouseDown={(event) => event.preventDefault()}
      onClick={(event) => { event.preventDefault(); onSelect(suggestion); }}>
      <span className="search-suggestion-main"><span className="search-suggestion-kind">{searchKindLabel(suggestion.kind)}</span><strong>{suggestion.label}</strong></span><small>{suggestion.detail}</small>
    </a>)}
    {hasMore && <p className="search-suggestions-more">Keep typing to narrow results</p>}
  </div>;
}

function PredictiveSearchForm({ query, onQueryChange, onSubmit, className = "masthead-search" }: {
  query: string; onQueryChange: (value: string) => void; onSubmit: () => void; className?: string;
}) {
  const [suggestions, setSuggestions] = useState<SearchSuggestion[]>([]);
  const [hasMore, setHasMore] = useState(false);
  const [isOpen, setIsOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);
  const inputId = "entity-search";
  const listId = `${inputId}-suggestions`;
  const showSuggestions = isOpen && query.trim().length >= 2 && suggestions.length > 0;

  function selectSuggestion(suggestion: SearchSuggestion) {
    onQueryChange(suggestion.label);
    setIsOpen(false);
    navigateToAppRoute(suggestion.href);
  }

  useEffect(() => {
    const term = query.trim();
    if (!isOpen || term.length < 2) {
      setSuggestions([]);
      setHasMore(false);
      return;
    }
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      try {
        const response = await fetch(`/api/v1/search/suggest?q=${encodeURIComponent(term)}`, { signal: controller.signal });
        if (!response.ok) throw new Error("Suggestions unavailable");
        const result = await response.json() as { matches: SearchSuggestion[]; has_more: boolean };
        if (controller.signal.aborted) return;
        setSuggestions(result.matches);
        setHasMore(result.has_more);
        setActiveIndex(-1);
      } catch {
        if (!controller.signal.aborted) { setSuggestions([]); setHasMore(false); }
      }
    }, 160);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [query, isOpen]);

  function handleKeyDown(event: ReactKeyboardEvent<HTMLInputElement>) {
    if (event.key === "Escape") { setIsOpen(false); setActiveIndex(-1); return; }
    if (!showSuggestions) return;
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActiveIndex((index) => (index + 1) % suggestions.length);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActiveIndex((index) => (index <= 0 ? suggestions.length : index) - 1);
    } else if (event.key === "Enter" && activeIndex >= 0) {
      event.preventDefault();
      selectSuggestion(suggestions[activeIndex]);
    }
  }

  return <form className={className} onSubmit={(event) => { event.preventDefault(); setIsOpen(false); onSubmit(); }}>
    <div className="search-controls"><div className="search-input-wrap" onBlur={(event) => {
      if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setIsOpen(false);
    }}>
      <input id={inputId} role="combobox" aria-label="Search systems, corporations, and characters" aria-autocomplete="list"
        aria-expanded={showSuggestions} aria-controls={showSuggestions ? listId : undefined}
        aria-activedescendant={showSuggestions && activeIndex >= 0 ? `${listId}-${activeIndex}` : undefined}
        value={query} onChange={(event) => { onQueryChange(event.target.value); setSuggestions([]); setActiveIndex(-1); setIsOpen(true); }}
        onFocus={() => { onQueryChange(""); setSuggestions([]); setActiveIndex(-1); setIsOpen(true); }}
        onKeyDown={handleKeyDown} placeholder="SYSTEM, CORP, CHARACTER OR ID"
        autoComplete="off" spellCheck={false} maxLength={80} />
      {showSuggestions && <SearchSuggestionList id={listId} label="Search suggestions"
        suggestions={suggestions} activeIndex={activeIndex} hasMore={hasMore} onActivate={setActiveIndex} onSelect={selectSuggestion} />}
    </div><button type="submit" disabled={query.trim().length < 2}><img src="/liminal-crosshair.svg" alt="" />SEARCH</button></div>
  </form>;
}

function SearchHeader({ query, onQueryChange }: { query: string; onQueryChange: (value: string) => void }) {
  return <header className="masthead"><a className="brand" href="/" aria-label="Liminal home"><img src="/liminal-logo.svg" alt="Liminal" /></a>
    <PredictiveSearchForm query={query} onQueryChange={onQueryChange} onSubmit={() => {
      if (query.trim().length >= 2) void resolveSubmittedSearch(query).then(navigateToAppRoute);
    }} />
    <nav className="masthead-links" aria-label="Intelligence views">
      <a className="masthead-live" href="/?live=1">Live</a>
      <a className="masthead-favorites" href="/?favorites=1">Favorites</a>
    </nav>
    <HeaderUpdateFromContext />
  </header>;
}

function LandingSearch({ query, onQueryChange }: { query: string; onQueryChange: (value: string) => void }) {
  return <section className="landing-search">
    <a className="brand landing-brand" href="/" aria-label="Liminal home"><img src="/liminal-logo.svg" alt="Liminal" /></a>
    <PredictiveSearchForm className="landing-search-form" query={query} onQueryChange={onQueryChange} onSubmit={() => {
      if (query.trim().length >= 2) void resolveSubmittedSearch(query).then(navigateToAppRoute);
    }} />
    <nav className="masthead-links landing-live" aria-label="Intelligence views">
      <a className="masthead-live" href="/?live=1">Live activity</a>
      <a className="masthead-favorites" href="/?favorites=1">Favorites</a>
    </nav>
    <HeaderUpdateFromContext />
  </section>;
}

function CorporationResidencyCard({ entry, kind }: { entry: CorporationSystemCandidate; kind: "resident" | "potential" }) {
  return <article className={`candidate-card ${kind} result-card corporation-system-card`}><div className="result-card-layout">
    <div className="result-card-content">
      <p className="candidate-kicker">{candidateLabel(kind)}</p>
      <div className="corporation-identity"><div><h3><a href={entry.system_url}>{entry.j_name}</a></h3></div></div>
      <CandidateActivityDetails candidate={entry} />
    </div>
    <div className="result-card-media"><span className="result-card-placeholder" aria-hidden="true">◇</span></div>
  </div></article>;
}

function CorporationReportSections({ report }: { report: CorporationReport }) {
  const occupancy = [
    ...report.current_resident_systems.map((entry) => ({ entry, kind: "resident" as const })),
    ...report.potential_resident_systems.map((entry) => ({ entry, kind: "potential" as const })),
  ];
  return <div className="report-main corporation-report-sections">
    <p className="corporation-report-note">Residency uses the published System Search assessment. Observed J-space combat may be absent, especially for quiet holding corporations.</p>
    <section className="section-block"><div className="section-heading"><div><h2>Currently resides</h2></div><span>{occupancy.length} OBSERVED</span></div>
      {occupancy.length ? <ResultGrid count={occupancy.length} label="Currently resides" className="residency-results">{occupancy.map(({ entry, kind }) => <CorporationResidencyCard key={entry.solar_system_id} entry={entry} kind={kind} />)}</ResultGrid> : <p className="section-empty">No current or potential resident systems are inferred from the published evidence.</p>}</section>
    <section className="section-block history"><div className="section-heading"><div><h2>Previously resided</h2></div><span>{report.past_resident_systems.length} RECORDED</span></div>
      {report.past_resident_systems.length ? <ResultGrid count={report.past_resident_systems.length} label="Previously resided" className="residency-results">{report.past_resident_systems.map((entry) => <article className="candidate-card historical-resident result-card corporation-system-card" key={entry.solar_system_id}><div className="result-card-layout"><div className="result-card-content"><p className="candidate-kicker">{residencyLabel(entry.status)}</p><div className="corporation-identity"><div><h3><a href={entry.system_url}>{entry.j_name}</a></h3></div></div><dl className="evidence-grid"><div><dt>Resident until</dt><dd>{entry.last_observed_at ? timelineDateLabel(entry.last_observed_at) : entry.valid_to ? timelineDateLabel(entry.valid_to) : "Not yet available"}</dd></div></dl></div><div className="result-card-media"><span className="result-card-placeholder" aria-hidden="true">◇</span></div></div></article>)}</ResultGrid> : <p className="section-empty">No past resident systems are recorded for this corporation.</p>}</section>
    {report.possible_past_resident_systems.length > 0 && <section className="section-block history"><div className="section-heading"><div><h2>Possible past residents</h2></div><span>{report.possible_past_resident_systems.length} POSSIBLE</span></div><ResultGrid count={report.possible_past_resident_systems.length} label="Possible past residents" className="residency-results">{report.possible_past_resident_systems.map((entry) => <article className="candidate-card historical-resident result-card corporation-system-card" key={entry.solar_system_id}><div className="result-card-layout"><div className="result-card-content"><p className="candidate-kicker">{residencyLabel(entry.status)}</p><div className="corporation-identity"><div><h3><a href={entry.system_url}>{entry.j_name}</a></h3></div></div><dl className="evidence-grid"><div><dt>Home-capable losses</dt><dd>{entry.structure_loss_count} ({entry.tier_1_losses} Upwell, {entry.tier_2_losses} POS towers)</dd></div><div><dt>Losses observed</dt><dd>{formatDate(entry.first_loss_at)} – {formatDate(entry.last_loss_at)}</dd></div></dl><p className="result-card-note">Structure ownership suggests possible residency. Occupancy dates are not established.</p></div><div className="result-card-media"><span className="result-card-placeholder" aria-hidden="true">◇</span></div></div></article>)}</ResultGrid></section>}
    <div className="corporation-top-activity"><CorporationTopPilotsSection profile={report.activity_profile} /><CorporationTopShipsSection profile={report.activity_profile} /></div>
    <CorporationFriendsSection profile={report.activity_profile} />
    {report.activity_timeline && <CorporationActivityTimeline timeline={report.activity_timeline} />}
  </div>;
}

function CorporationTopPilotsSection({ profile }: { profile: CorporationReport["activity_profile"] }) {
  const pilots = (profile?.top_pilots ?? []).slice(0, 10);
  const scrollable = pilots.length > 2;
  return <section className="section-block corporation-top-pilots"><div className="section-heading"><div><h2>Top pilots</h2><p className="top-pilots-period">Last {profile?.lookback_days ?? 90} days · Public J-space</p></div><span>{pilots.length} PILOT{pilots.length === 1 ? "" : "S"}</span></div>
    {pilots.length ? <ol className={`top-activity-list${scrollable ? " is-scrollable" : ""}`} tabIndex={scrollable ? 0 : undefined} aria-label={scrollable ? "Top pilots" : undefined}>{pilots.map((pilot, index) => <li key={pilot.character_id}>
      <span className="top-activity-rank">{String(index + 1).padStart(2, "0")}</span>
      <img src={`https://images.evetech.net/characters/${pilot.character_id}/portrait?size=64`} alt="" loading="lazy" decoding="async" />
      <div className="top-activity-identity"><a href={`/?character=${pilot.character_id}`}>{pilot.name ?? `Pilot ${pilot.character_id}`}</a><span>Last observed {formatDate(pilot.last_active_at, true)} UTC</span></div>
      <div className="top-activity-count"><strong>{pilot.killmail_count.toLocaleString()} killmails</strong><span>{pilot.active_days} active day{pilot.active_days === 1 ? "" : "s"}</span></div>
    </li>)}</ol> : <p className="section-empty">No pilot activity recorded for this corporation in the last {profile?.lookback_days ?? 90} days.</p>}
  </section>;
}

function CorporationTopShipsSection({ profile }: { profile: { lookback_days: number; top_ships: NonNullable<CorporationReport["activity_profile"]>["top_ships"] } | undefined }) {
  const ships = (profile?.top_ships ?? []).slice(0, 10);
  const scrollable = ships.length > 2;
  return <section className="section-block corporation-top-ships"><div className="section-heading"><div><h2>Top ships</h2><p className="top-pilots-period">Last {profile?.lookback_days ?? 90} days · Public J-space</p></div><span>{ships.length} SHIP{ships.length === 1 ? "" : "S"}</span></div>
    {ships.length ? <ol className={`top-activity-list${scrollable ? " is-scrollable" : ""}`} tabIndex={scrollable ? 0 : undefined} aria-label={scrollable ? "Top ships" : undefined}>{ships.map((ship, index) => <li key={ship.ship_type_id}>
      <span className="top-activity-rank">{String(index + 1).padStart(2, "0")}</span>
      <img src={`https://images.evetech.net/types/${ship.ship_type_id}/render?size=64`} alt="" loading="lazy" decoding="async" />
      <div className="top-activity-identity"><a href={`https://zkillboard.com/ship/${ship.ship_type_id}/`} target="_blank" rel="noreferrer">{ship.name}</a><span>Last observed {formatDate(ship.last_active_at, true)} UTC</span></div>
      <div className="top-activity-count"><strong>{ship.killmail_count.toLocaleString()} killmails</strong><span>{ship.active_days} active day{ship.active_days === 1 ? "" : "s"}</span></div>
    </li>)}</ol> : <p className="section-empty">No ship activity recorded for this corporation in the last {profile?.lookback_days ?? 90} days.</p>}
  </section>;
}

function CorporationFriendsSection({ profile }: { profile: { lookback_days: number; friends?: NonNullable<CorporationReport["activity_profile"]>["friends"] } | undefined }) {
  const friends = (profile?.friends ?? []).slice(0, 10);
  const scrollable = friends.length > 2;
  return <section className="section-block corporation-friends"><div className="section-heading"><div><h2>Friends</h2><p className="top-pilots-period">Last {profile?.lookback_days ?? 90} days · Public J-space · Attacker side · At least 10 shared killmails</p></div><span>{friends.length} CORPORATION{friends.length === 1 ? "" : "S"}</span></div>
    {friends.length ? <ol className={`top-activity-list${scrollable ? " is-scrollable" : ""}`} tabIndex={scrollable ? 0 : undefined} aria-label={scrollable ? "Friends" : undefined}>{friends.map((friend, index) => <li key={friend.corporation_id}>
      <span className="top-activity-rank">{String(index + 1).padStart(2, "0")}</span>
      <img src={`https://images.evetech.net/corporations/${friend.corporation_id}/logo?size=64`} alt="" loading="lazy" decoding="async" />
      <div className="top-activity-identity"><a href={`/?corporation=${friend.corporation_id}`}>{friend.name ?? `Corporation ${friend.corporation_id}`}</a><span>Last shared {formatDate(friend.last_shared_at, true)} UTC</span></div>
      <div className="top-activity-count"><strong>{friend.shared_killmail_count.toLocaleString()} shared killmail{friend.shared_killmail_count === 1 ? "" : "s"}</strong></div>
    </li>)}</ol> : <p className="section-empty">No corporations with at least 10 shared killmails in the last {profile?.lookback_days ?? 90} days.</p>}
  </section>;
}

function CharacterFriendsSection({ profile }: { profile: CharacterActivityProfile | undefined }) {
  const friends = (profile?.friends ?? []).slice(0, 10);
  const scrollable = friends.length > 2;
  return <section className="section-block corporation-friends"><div className="section-heading"><div><h2>Friends</h2><p className="top-pilots-period">Last {profile?.lookback_days ?? 90} days · Public J-space · Attacker side · At least 10 shared killmails</p></div><span>{friends.length} PILOT{friends.length === 1 ? "" : "S"}</span></div>
    {friends.length ? <ol className={`top-activity-list${scrollable ? " is-scrollable" : ""}`} tabIndex={scrollable ? 0 : undefined} aria-label={scrollable ? "Friends" : undefined}>{friends.map((friend, index) => <li key={friend.character_id}>
      <span className="top-activity-rank">{String(index + 1).padStart(2, "0")}</span>
      <img src={`https://images.evetech.net/characters/${friend.character_id}/portrait?size=64`} alt="" loading="lazy" decoding="async" />
      <div className="top-activity-identity"><a href={`/?character=${friend.character_id}`}>{friend.name ?? `Pilot ${friend.character_id}`}</a><span>Last shared {formatDate(friend.last_shared_at, true)} UTC</span></div>
      <div className="top-activity-count"><strong>{friend.shared_killmail_count.toLocaleString()} shared killmail{friend.shared_killmail_count === 1 ? "" : "s"}</strong></div>
    </li>)}</ol> : <p className="section-empty">No pilots with at least 10 shared killmails in the last {profile?.lookback_days ?? 90} days.</p>}
  </section>;
}

function CorporationCombatSummary({ corporationId, combat }: { corporationId: number; combat: CorporationCombatProfile | null }) {
  const available = combat?.status === "available" && typeof combat.danger_ratio === "number";
  const danger = available ? Math.max(0, Math.min(100, combat.danger_ratio!)) : 0;
  return <div className="corporation-combat-profile">
    <div className="corporation-combat-heading"><strong>Combat profile</strong><span>All space · all time · <a href={`https://zkillboard.com/corporation/${corporationId}/`} target="_blank" rel="noreferrer">zKillboard</a></span></div>
    {available ? <>
      <div className="corporation-danger-labels"><span>Dangerous {Math.round(danger)}%</span><span>Snuggly {Math.round(100 - danger)}%</span></div>
      <div className="corporation-danger-bar" role="img" aria-label={`${Math.round(danger)}% dangerous, ${Math.round(100 - danger)}% snuggly`}><span style={{ width: `${danger}%` }} /></div>
      <dl className="corporation-combat-facts">
        <div><dt>Average gang size</dt><dd>{combat.avg_gang_size ?? "Unavailable"}</dd></div>
        <div><dt>Gang kills</dt><dd>{combat.gang_ratio == null ? "Unavailable" : `${Math.round(combat.gang_ratio)}%`}</dd></div>
        <div><dt>Solo kills</dt><dd>{combat.solo_kills == null ? "Unavailable" : combat.solo_kills.toLocaleString()}</dd></div>
        <div><dt>Ships destroyed / lost</dt><dd>{combat.ships_destroyed == null || combat.ships_lost == null ? "Unavailable" : `${combat.ships_destroyed.toLocaleString()} / ${combat.ships_lost.toLocaleString()}`}</dd></div>
      </dl>
    </> : <p className="result-card-note">{combat ? "Combat profile unavailable from zKillboard." : "Loading combat profile…"}</p>}
  </div>;
}

function CorporationSearchView({ setup, initialCorporationId, initialReport = null, initialProfile = null, initialCombatProfile = null }: {
  setup: SetupStatus; initialCorporationId?: number | null;
  initialReport?: CorporationReport | null; initialProfile?: CorporationProfile | null;
  initialCombatProfile?: CorporationCombatProfile | null;
}) {
  const selectedId = initialCorporationId ?? (typeof window !== "undefined" ? Number(new URLSearchParams(window.location.search).get("corporation")) || null : null);
  const [query, setQuery] = useState(initialProfile?.name ?? initialReport?.corporation_name ?? "");
  const [report, setReport] = useState<CorporationReport | null>(initialReport);
  const [profile, setProfile] = useState<CorporationProfile | null>(initialProfile);
  const [combatProfile, setCombatProfile] = useState<CorporationCombatProfile | null>(initialCombatProfile);
  const [reportError, setReportError] = useState<string | null>(null);
  const [profileError, setProfileError] = useState<string | null>(null);
  const selectedName = profile?.name ?? report?.corporation_name;

  useEffect(() => {
    if (selectedId && selectedName) setQuery((current) => current || selectedName);
  }, [selectedId, selectedName]);

  useEffect(() => {
    if (!selectedId) return;
    let active = true;
    void (async () => {
      try {
        const response = await fetch(`/api/v1/corporations/${selectedId}`, { cache: "no-store" });
        if (!response.ok) throw new Error("Residency report unavailable.");
        if (active) setReport(await response.json() as CorporationReport);
      } catch (error) { if (active) setReportError(error instanceof Error ? error.message : "Residency report unavailable."); }
    })();
    void (async () => {
      try {
        const response = await fetch(`/api/v1/corporations/${selectedId}/profile`, { cache: "no-store" });
        if (response.status === 404) throw new Error("Corporation ID was not found in public ESI.");
        if (!response.ok) throw new Error("Public profile unavailable.");
        if (active) setProfile(await response.json() as CorporationProfile);
      } catch (error) { if (active) setProfileError(error instanceof Error ? error.message : "Public profile unavailable."); }
    })();
    void (async () => {
      try {
        const response = await fetch(`/api/v1/corporations/${selectedId}/combat-profile`);
        if (!response.ok) throw new Error("Combat profile unavailable.");
        if (active) setCombatProfile(await response.json() as CorporationCombatProfile);
      } catch { if (active) setCombatProfile({ corporation_id: selectedId, status: "unavailable", source: "zKillboard" }); }
    })();
    return () => { active = false; };
  }, [selectedId]);

  useEffect(() => {
    if (!selectedId || !profile || (!profile.ceo_id || profile.ceo_name) && (!profile.alliance_id || profile.alliance_name)) return;
    let active = true;
    const timer = window.setInterval(async () => {
      try {
        const response = await fetch(`/api/v1/corporations/${selectedId}/profile`, { cache: "no-store" });
        if (response.ok && active) setProfile(await response.json() as CorporationProfile);
      } catch { /* Keep the last public profile while names resolve. */ }
    }, 15000);
    return () => { active = false; window.clearInterval(timer); };
  }, [selectedId, profile?.ceo_id, profile?.ceo_name, profile?.alliance_id, profile?.alliance_name]);

  useEffect(() => {
    if (!selectedId || !report) return;
    return startCorporationFeedPolling(selectedId, (update) => {
      setReport((current) => {
        if (!current || current.corporation_id !== selectedId) return current;
        if (Date.parse(update.recent_activity_as_of) < Date.parse(current.recent_activity_as_of)) return current;
        return { ...current, ...update };
      });
    });
  }, [selectedId, report?.corporation_id]);

  const displayName = profile?.name ?? report?.corporation_name ?? (selectedId ? "Corporation name pending" : null);
  return <main className="app-shell">
    <SearchHeader query={query} onQueryChange={setQuery} />
    {selectedId && <>
      <section className="corporation-hero"><div><p className="eyebrow">Corporation · public profile</p><div className="favorite-title"><h1>{displayName}</h1>{(profile?.name || report) && <FavoriteButton favorite={{
        kind: "corporation", id: selectedId, label: profile?.name ?? report?.corporation_name ?? "Corporation " + selectedId,
      }} />}</div><p className="corporation-ticker">{profile?.ticker ? `[${profile.ticker}]` : "Ticker unavailable"} · ID {selectedId}</p><dl className="corporation-profile-grid"><div><dt>Founded</dt><dd>{profile?.date_founded ? timelineDateLabel(profile.date_founded) : "Unavailable"}</dd></div><div><dt>CEO</dt><dd>{profile?.ceo_name ?? (profile?.ceo_id ? "Name pending" : "Unavailable")}</dd></div><div><dt>Current alliance</dt><dd>{profile?.alliance_name ?? (profile?.alliance_id ? "Name pending" : "None or unavailable")}</dd></div><div><dt>Public members</dt><dd>{profile?.member_count ?? "Unavailable"}</dd></div><div><dt>Timezone</dt><dd>{report?.activity_profile?.activity_window?.timezone ?? "Not yet available"}</dd></div><div><dt>Typical activity</dt><dd>{report?.activity_profile?.activity_window ? `${eveTime(report.activity_profile.activity_window.start_hour_utc)}–${eveTime(report.activity_profile.activity_window.end_hour_utc)}` : "Not yet available"}</dd></div><div><dt>Last active</dt><dd>{corporationLastActive(report)}</dd></div></dl><p className="result-card-note">Timezone, typical activity, and last active use all retained public J-space observations.</p><p className="result-card-note">Profile {profile?.status ?? "pending"}{profile?.refreshed_at ? ` · refreshed ${formatDate(profile.refreshed_at, true)} UTC` : ""}{profileError ? ` · ${profileError}` : ""}</p><CorporationCombatSummary corporationId={selectedId} combat={combatProfile} /></div><img src={`https://images.evetech.net/corporations/${selectedId}/logo?size=128`} alt="" loading="lazy" decoding="async" /></section>
      {reportError && <p className="notice error" role="alert">{reportError}</p>}
      {report && <div className="report corporation-report"><div className="report-layout corporation-report-layout">
        <CorporationReportSections report={report} />
        <aside className="report-sidebar" aria-label="Activity feeds">
          <CorporationRecentActivitySection report={report} />
          <StructureLossesSection report={report} context="corporation" />
        </aside>
      </div></div>}
    </>}
    <SiteFooter />
  </main>;
}

function CharacterCombatSummary({ characterId, combat }: { characterId: number; combat: CorporationCombatProfile | null }) {
  const danger = combat?.status === "available" && typeof combat.danger_ratio === "number"
    ? Math.max(0, Math.min(100, combat.danger_ratio)) : null;
  return <div className="corporation-combat-profile">
    <div className="corporation-combat-heading"><strong>Combat profile</strong><span>All space · all time · <a href={`https://zkillboard.com/character/${characterId}/`} target="_blank" rel="noreferrer">zKillboard</a></span></div>
    {danger === null ? <p className="result-card-note">{combat ? "Combat profile unavailable from zKillboard." : "Loading combat profile…"}</p> : <>
      <div className="corporation-danger-labels"><span>Dangerous {Math.round(danger)}%</span><span>Snuggly {Math.round(100 - danger)}%</span></div>
      <div className="corporation-danger-bar" role="img" aria-label={`${Math.round(danger)}% dangerous, ${Math.round(100 - danger)}% snuggly`}><span style={{ width: `${danger}%` }} /></div>
      <p className="result-card-note">zKillboard combat statistics are separate from Liminal residency evidence.</p>
    </>}
  </div>;
}

function CharacterReportSections({ report, employment }: { report: CharacterReport; employment: EmploymentHistory | null }) {
  const current = [...(report.current_resident_systems ?? []), ...(report.potential_resident_systems ?? [])];
  const past = report.past_resident_systems ?? [];
  const employmentEntries = (employment?.entries ?? []).filter((entry) => !isNpcCorporation(entry.corporation_id));
  return <div className="report-main corporation-report-sections">
    <p className="corporation-report-note">Character residency uses personal activity, persistence and opposing combat with established residents. A corporation home or structure loss is never assigned to a pilot. Public killmails are incomplete.</p>
    <section className="section-block"><div className="section-heading"><div><h2>Employment history</h2><p className="top-pilots-period">CCP ESI · clipped to Liminal's retained archive</p></div><span>{employmentEntries.length} RECORDED</span></div>
      {employmentEntries.length ? <ResultGrid count={employmentEntries.length} label="Employment history" className="residency-results employment-results">{employmentEntries.map((entry, index) => <article className="result-card candidate-card corporation-system-card employment-card" key={`${entry.corporation_id}-${entry.valid_from}-${index}`}><div className="result-card-layout"><div className="result-card-content"><p className="candidate-kicker">{entry.valid_to ? "Past corporation" : "Latest ESI record"}</p><div className="corporation-identity"><div><h3><a href={`/?corporation=${entry.corporation_id}`}>{entry.corporation_name ?? `Corporation ${entry.corporation_id}`}</a></h3></div></div><dl className="evidence-grid"><div><dt>From</dt><dd>{formatDate(entry.valid_from, true)} UTC{entry.window_limited ? " · archive boundary" : ""}</dd></div><div><dt>To</dt><dd>{entry.valid_to ? `${formatDate(entry.valid_to, true)} UTC` : "No later ESI record"}</dd></div></dl><p className="result-card-note">Source: {entry.source}{entry.is_deleted ? " · deleted corporation" : ""}</p></div><div className="result-card-media"><img className="result-card-image corporation-logo" src={`https://images.evetech.net/corporations/${entry.corporation_id}/logo?size=128`} alt="" loading="lazy" decoding="async" /></div></div></article>)}</ResultGrid>
        : <p className="section-empty">{employment?.status === "unavailable" ? "Public employment history is temporarily unavailable." : employment ? "No player-corporation employment dates fall within the retained archive." : "Loading public employment history…"}</p>}
      {employment?.status === "stale" && <p className="result-card-note">Showing cached ESI employment data; refresh is unavailable.</p>}
    </section>
    <section className="section-block"><div className="section-heading"><div><h2>Currently resides</h2></div><span>{current.length} OBSERVED</span></div>
      {current.length ? <ResultGrid count={current.length} label="Currently resides" className="residency-results">{current.map((entry) => <article className="candidate-card resident result-card corporation-system-card" key={entry.solar_system_id}><div className="result-card-layout"><div className="result-card-content"><p className="candidate-kicker">{residencyLabel(entry.status)} · character residency</p><div className="corporation-identity"><div><h3><a href={entry.system_url}>{entry.j_name}</a></h3></div></div><dl className="evidence-grid"><div><dt>First labeled</dt><dd>{entry.valid_from ? timelineDateLabel(entry.valid_from) : "Not established"}</dd></div><div><dt>Last observed</dt><dd>{entry.last_observed_at ? timelineDateLabel(entry.last_observed_at) : "Unavailable"}</dd></div></dl></div><div className="result-card-media"><span className="result-card-placeholder" aria-hidden="true">◇</span></div></div></article>)}</ResultGrid> : <p className="section-empty">No current character residency is inferred from direct public J-space observations.</p>}
    </section>
    <section className="section-block history"><div className="section-heading"><div><h2>Previously resided</h2></div><span>{past.length} RECORDED</span></div>
      {past.length ? <ResultGrid count={past.length} label="Previously resided" className="residency-results">{past.map((entry) => <article className="candidate-card historical-resident result-card corporation-system-card" key={entry.solar_system_id}><div className="result-card-layout"><div className="result-card-content"><p className="candidate-kicker">{residencyLabel(entry.status)} · character residency</p><div className="corporation-identity"><div><h3><a href={entry.system_url}>{entry.j_name}</a></h3></div></div><dl className="evidence-grid"><div><dt>Last observed</dt><dd>{entry.last_observed_at ? timelineDateLabel(entry.last_observed_at) : "Unavailable"}</dd></div></dl></div><div className="result-card-media"><span className="result-card-placeholder" aria-hidden="true">◇</span></div></div></article>)}</ResultGrid> : <p className="section-empty">No past character residency is recorded within the retained archive.</p>}
    </section>
    <div className="corporation-top-activity"><CharacterFriendsSection profile={report.activity_profile} /><CorporationTopShipsSection profile={report.activity_profile} /></div>
    {report.activity_timeline && <CharacterActivityTimeline timeline={report.activity_timeline} />}
  </div>;
}

function CharacterSearchView({ setup, initialCharacterId, initialReport = null, initialProfile = null, initialEmployment = null }: {
  setup: SetupStatus; initialCharacterId?: number | null; initialReport?: CharacterReport | null;
  initialProfile?: CharacterProfile | null; initialEmployment?: EmploymentHistory | null;
}) {
  const selectedId = initialCharacterId ?? (typeof window !== "undefined" ? Number(new URLSearchParams(window.location.search).get("character")) || null : null);
  const [query, setQuery] = useState(initialProfile?.name ?? initialReport?.character_name ?? "");
  const [report, setReport] = useState<CharacterReport | null>(initialReport);
  const [profile, setProfile] = useState<CharacterProfile | null>(initialProfile);
  const [employment, setEmployment] = useState<EmploymentHistory | null>(initialEmployment);
  const [combat, setCombat] = useState<CorporationCombatProfile | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!selectedId) { setError("Enter a valid character ID."); return; }
    let active = true;
    let notFound = false;
    const load = async <T,>(path: string, setter: (value: T) => void, onError?: (status?: number) => void) => {
      try { const response = await fetch(path, { cache: "no-store" });
        if (!response.ok) { if (active) onError?.(response.status); return; }
        if (active) setter(await response.json() as T);
      } catch { if (active) onError?.(); }
    };
    void load<CharacterReport>(`/api/v1/characters/${selectedId}`, (value) => { if (!notFound) setReport(value); },
      () => setError("Local character report is temporarily unavailable."));
    void load<CharacterProfile>(`/api/v1/characters/${selectedId}/profile`, (value) => { setProfile(value); if (value.name) setQuery(value.name); },
      (status) => { if (status === 404) { notFound = true; setReport(null); } setError(status === 404 ? "Character ID was not found in public ESI." : "Public character profile is unavailable."); });
    void load<EmploymentHistory>(`/api/v1/characters/${selectedId}/employment-history`, setEmployment,
      () => setEmployment({ character_id: selectedId, status: "unavailable", history_cutoff: "", source: "CCP ESI corporation history", entries: [] }));
    void load<CorporationCombatProfile>(`/api/v1/characters/${selectedId}/combat-profile`, setCombat,
      () => setCombat({ corporation_id: selectedId, status: "unavailable", source: "zKillboard" }));
    return () => { active = false; };
  }, [selectedId]);
  useEffect(() => {
    if (!selectedId || !report) return;
    return startLiveFeedPolling(`/api/v1/characters/${selectedId}/recent-activity`,
      (update: Pick<CharacterReport, "recent_activity" | "recent_activity_total" | "recent_activity_as_of">) =>
        setReport((current) => current && current.character_id === selectedId &&
          Date.parse(update.recent_activity_as_of) >= Date.parse(current.recent_activity_as_of)
          ? { ...current, ...update } : current));
  }, [selectedId, report?.character_id]);
  const activityWindow = report?.activity_profile?.activity_window;
  const lastActive = report?.activity_profile?.last_active_at;
  return <main className="app-shell">
    <SearchHeader query={query} onQueryChange={setQuery} />
    {selectedId && <section className="corporation-hero character-hero"><div><p className="eyebrow">Character · public profile</p><div className="favorite-title"><h1>{profile?.name ?? report?.character_name ?? `Character ${selectedId}`}{profile?.is_ceo ? <span className="character-title">CEO</span> : null}</h1>
      {(profile?.name || report) && <FavoriteButton favorite={{
        kind: "character", id: selectedId, label: profile?.name ?? report?.character_name ?? "Character " + selectedId,
      }} />}</div><p className="corporation-ticker">ID {selectedId}</p><dl className="corporation-profile-grid"><div><dt>Current corporation</dt><dd>{profile?.corporation_id ? isNpcCorporation(profile.corporation_id) ? "NPC Corporation" : <a href={`/?corporation=${profile.corporation_id}`}>{profile.corporation_name ?? `Corporation ${profile.corporation_id}`}</a> : "Unavailable"}</dd></div><div><dt>Current alliance</dt><dd>{profile?.alliance_id ? profile.alliance_name ?? `Alliance ${profile.alliance_id}` : profile?.status === "fresh" ? "None" : "Unavailable"}</dd></div><div><dt>Born</dt><dd>{profile?.birthday ? `${formatDate(profile.birthday, true)} UTC` : "Unavailable"}</dd></div><div><dt>Timezone</dt><dd>{activityWindow?.timezone ?? "Not yet available"}</dd></div><div><dt>Typical activity</dt><dd>{activityWindow ? `${eveTime(activityWindow.start_hour_utc)}–${eveTime(activityWindow.end_hour_utc)} UTC` : "Not yet available"}</dd></div><div><dt>Last active</dt><dd>{lastActive ? `${formatDate(lastActive, true)} UTC` : report?.activity_profile?.last_active_day ? `${timelineDateLabel(report.activity_profile.last_active_day)} (day only)` : "Not yet available"}</dd></div></dl><p className="result-card-note">Timezone and six-hour window use all retained public J-space combat. No private location data is used.</p><p className="result-card-note">CCP ESI profile {profile?.status ?? "loading"}{profile?.status === "stale" ? " · cached data" : ""}.</p><CharacterCombatSummary characterId={selectedId} combat={combat} /></div><img src={`https://images.evetech.net/characters/${selectedId}/portrait?size=128`} alt="" loading="lazy" decoding="async" /></section>}
    {error && <p className="notice error" role="alert">{error}</p>}
    {report && <div className="report corporation-report character-report"><div className="report-layout corporation-report-layout"><CharacterReportSections report={report} employment={employment} /><aside className="report-sidebar" aria-label="Activity feeds"><RecentKillListSection kills={report.recent_activity ?? []} total={report.recent_activity_total ?? 0} asOf={report.recent_activity_as_of ?? ""} characterFeed /></aside></div></div>}
    <SiteFooter />
  </main>;
}

function SearchResultsView({ setup }: { setup: SetupStatus }) {
  const initialQuery = typeof window !== "undefined" ? new URLSearchParams(window.location.search).get("q") ?? "" : "";
  const [query, setQuery] = useState(initialQuery);
  const [matches, setMatches] = useState<SearchSuggestion[] | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const [lookupStatus, setLookupStatus] = useState("");
  const [error, setError] = useState(false);

  useEffect(() => {
    if (initialQuery.trim().length < 2) return;
    const controller = new AbortController();
    void (async () => {
      try {
        const response = await fetch(`/api/v1/search?q=${encodeURIComponent(initialQuery.trim())}`, { signal: controller.signal });
        if (!response.ok) throw new Error("Search unavailable");
        const result = await response.json() as { matches: SearchSuggestion[]; has_more: boolean; lookup_status: string };
        if (controller.signal.aborted) return;
        setMatches(result.matches);
        setHasMore(result.has_more);
        setLookupStatus(result.lookup_status);
      } catch { if (!controller.signal.aborted) setError(true); }
    })();
    return () => controller.abort();
  }, [initialQuery]);

  return <main className="app-shell">
    <SearchHeader query={query} onQueryChange={setQuery} />
    {error && <p className="notice error" role="alert">Search is temporarily unavailable. Please try again.</p>}
    {initialQuery.trim().length >= 2 && <section className="section-block search-result-section"><div className="section-heading"><h2>Search results</h2><span>{matches ? `${matches.length}${hasMore ? "+" : ""} FOUND` : "SEARCHING…"}</span></div>
      {matches && <UnifiedSearchResults matches={matches} hasMore={hasMore} lookupStatus={lookupStatus} />}
    </section>}
    <SiteFooter />
  </main>;
}

function LiveActivityContent({ feed, stale, clock }: {
  feed: LiveActivityFeed | null; stale: boolean; clock: number;
}) {
  return <>
    <section className="live-activity-intro">
      <p className="eyebrow">Live activity · public J-space</p>
      <h1>Recent combat across J-space</h1>
      <p>Systems with at least 10 public killmails in the last 60 minutes. Event times set the window; killmails may be published after combat has ended.</p>
      {feed && <p className="recent-refresh">Checked {formatDate(feed.as_of, true)} UTC · Updates automatically</p>}
    </section>
    {stale && <p className="notice caution" role="status">{feed
      ? "Refresh unavailable; showing the last successful check."
      : "Live activity is temporarily unavailable. Please try again shortly."}</p>}
    {!feed && !stale && <p className="section-empty" role="status">Checking recent public killmails…</p>}
    {feed?.systems.length === 0 && <p className="section-empty">No systems recorded 10 or more public killmails in the last 60 minutes.</p>}
    {feed && <div className="live-activity-systems">{feed.systems.map((system, index) =>
      <section className="section-block live-activity-system" key={system.solar_system_id}>
        <div className="section-heading"><h2><a href={`/?system=${encodeURIComponent(system.j_name)}`}>{system.j_name}</a></h2>
          <span>{system.killmail_count} killmails · Latest {relativeTime(system.latest_kill_at, clock)}</span></div>
        <details open={index === 0}><summary>Killmails in the last 60 minutes</summary>
          <ResultGrid count={system.killmails.length} label={`${system.j_name} recent killmails`} className="live-feed-list">
            {system.killmails.map((killmail) => <LiveKillCard key={killmail.killmail_id}
              killmail={killmail} systemName={system.j_name} clock={clock} />)}
          </ResultGrid>
        </details>
      </section>
    )}</div>}
  </>;
}

function LiveActivityView({ setup }: { setup: SetupStatus }) {
  const [query, setQuery] = useState("");
  const [feed, setFeed] = useState<LiveActivityFeed | null>(null);
  const [stale, setStale] = useState(false);
  const [clock, setClock] = useState(() => Date.now());
  useEffect(() => startLiveActivityPolling((update) => { setFeed(update); setStale(false); },
    () => setStale(true)), []);
  useEffect(() => {
    const timer = window.setInterval(() => setClock(Date.now()), 30_000);
    return () => window.clearInterval(timer);
  }, []);
  return <main className="app-shell live-activity-page">
    <SearchHeader query={query} onQueryChange={setQuery} />
    <LiveActivityContent feed={feed} stale={stale} clock={clock} />
    <SiteFooter />
  </main>;
}

function FavoritesView() {
  const [query, setQuery] = useState("");
  return <main className="app-shell">
    <SearchHeader query={query} onQueryChange={setQuery} />
    <FavoritesContent />
    <SiteFooter />
  </main>;
}

function IntelligenceApp({ setup, routeSearch }: { setup: SetupStatus; routeSearch?: string }) {
  const parameters = new URLSearchParams(routeSearch ?? (typeof window !== "undefined" ? window.location.search : ""));
  if (parameters.has("favorites")) return <FavoritesView />;
  if (parameters.has("live")) return <LiveActivityView setup={setup} />;
  if (parameters.has("character")) {
    const characterId = Number(parameters.get("character")) || null;
    return <CharacterSearchView key={characterId ?? "character"} setup={setup} initialCharacterId={characterId} />;
  }
  if (parameters.has("corporation")) {
    const corporationId = Number(parameters.get("corporation")) || null;
    return <CorporationSearchView key={corporationId ?? "corporation"} setup={setup} initialCorporationId={corporationId} />;
  }
  if (parameters.has("q")) return <SearchResultsView key={parameters.get("q") ?? ""} setup={setup} />;
  const system = parameters.get("system");
  return <SystemSearchView key={system ?? "landing"} setup={setup} initialSystem={system} />;
}

function SystemSearchView({ setup, initialSystem: routedSystem }: { setup: SetupStatus; initialSystem?: string | null }) {
  const initialSystem = routedSystem === undefined
    ? (typeof window !== "undefined" ? new URLSearchParams(window.location.search).get("system") : null)
    : routedSystem;
  const [query, setQuery] = useState(initialSystem ?? "");
  const [report, setReport] = useState<SystemReport | null>(null);
  const [error, setError] = useState<string | null>(null);

  const unresolvedNames = report && ([
    ...report.current_likely_residents, ...report.potential_residents,
    ...report.recent_interactions, ...report.historical_residents,
    ...report.possible_past_residents,
  ].some((item) => !item.corporation_name)
    || report.observed_facts.structure_losses.some((loss) =>
      (loss.owner_corporation_id && !loss.owner_corporation_name)
      || (loss.affected_corporation_id && !loss.affected_corporation_name))
);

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
    if (!/^(J\d{6}|J1226-0|Thera|[A-Z]+ [A-Z]+)$/.test(system)) { setReport(null); setError("Enter a J-code, Thera, or a named wormhole system."); return; }
    setQuery(system); setError(null);
    try {
      const response = await fetch(`/api/v1/systems/${encodeURIComponent(system)}`, { cache: "no-store" });
      if (response.status === 404) throw new Error("That J-space system is not in the reference data.");
      if (!response.ok) throw new Error("The system report could not be loaded. Please try again.");
      setReport(await response.json() as SystemReport);
    } catch (reason) { setReport(null); setError(reason instanceof Error ? reason.message : "The system report could not be loaded."); }
  }

  useEffect(() => { if (initialSystem) void search(initialSystem); }, []);

  const coverageNotice = report && report.coverage.covered_system_days < 30;
  const displayedResidents = report?.current_likely_residents ?? [];
  const displayedPotentialResidents = report?.potential_residents ?? [];
  const occupancyCandidates = [
    ...displayedResidents.map((candidate) => ({ candidate, kind: "resident" as const })),
    ...displayedPotentialResidents.map((candidate) => ({ candidate, kind: "potential" as const })),
  ];
  const occupancyCount = (report?.current_likely_residents.length ?? 0) + (report?.potential_residents.length ?? 0);
  const pastResidents = report?.past_residents ?? [];
  const timelineStatuses = report ? activityTimelineStatuses(report) : new Map<number, string>();
  const showReportHeader = Boolean(report || initialSystem);
  return <main className={`app-shell${showReportHeader ? "" : " landing-shell"}`}>
    {showReportHeader ? <SearchHeader query={query} onQueryChange={setQuery} /> : <LandingSearch query={query} onQueryChange={setQuery} />}
    {report && <div className="system-overview"><section className="system-profile-section" aria-label="System"><h2 className="system-profile-heading">System</h2><div className="system-hero"><SystemIdentity system={report.system} reference={report.reference} /></div></section><ResidencyActivityTimeline timeline={report.activity_timeline} statuses={timelineStatuses} /></div>}
    {error && <section className="notice error" role="alert"><strong>Search unavailable.</strong> {error}</section>}
    {report && <div className="report" aria-live="polite">
      {!report.system.residency_inference_allowed && <section className="notice caution"><strong>Resident conclusions are intentionally suppressed.</strong> Residency inference is disabled for this system.</section>}
      {coverageNotice && <section className="notice caution"><strong>Limited observed coverage.</strong> This report has only {report.coverage.covered_system_days} covered system-days, so confidence is constrained.</section>}
      <div className="report-layout system-results-layout">
        <div className="report-main">
          <section className="section-block"><div className="section-heading"><div><h2>Occupancy</h2></div><span>{occupancyCount} OBSERVED</span></div>{occupancyCandidates.length ? <ResultGrid count={occupancyCandidates.length} label="Occupancy" className="residency-results">{occupancyCandidates.map(({ candidate, kind }) => <CandidateCard key={candidate.corporation_id} candidate={candidate} kind={kind} />)}</ResultGrid> : <p className="section-empty">Likely unoccupied or Farm.</p>}</section>
          <section className="section-block history"><div className="section-heading"><div><h2>Past residents</h2></div><span>{pastResidents.length} RECORDED</span></div>{pastResidents.length ? <ResultGrid count={pastResidents.length} label="Past residents" className="residency-results">{pastResidents.map((resident, index) => <HistoricalResidentCard key={`${resident.corporation_id}-${resident.valid_from}-${index}`} resident={resident} />)}</ResultGrid> : <p className="section-empty">No past residents records in this system.</p>}</section>
          {report.possible_past_residents.length > 0 && <section className="section-block history"><div className="section-heading"><div><h2>Possible past residents</h2></div><span>{report.possible_past_residents.length} POSSIBLE</span></div><ResultGrid count={report.possible_past_residents.length} label="Possible past residents" className="residency-results">{report.possible_past_residents.map((resident) => <PossiblePastResidentCard key={resident.corporation_id} resident={resident} />)}</ResultGrid></section>}
        </div>
        <aside className="report-sidebar" aria-label="Activity feeds">
          <RecentInteractionsSection interactions={report.recent_interactions} asOf={report.recent_interactions_as_of} systemName={report.system.j_name} regionName={report.reference?.region_name} />
          <StructureLossesSection report={report} />
        </aside>
      </div>
    </div>}
    {report && projectCelestialLayout(report.system.celestial_layout) !== null && <details className="system-map-details"><summary>Solar system &amp; D-scan</summary><SolarSystemMap bodies={report.system.celestial_layout} /></details>}
    <SiteFooter />
  </main>;
}

export {
  PredictiveSearchForm, SearchSuggestionList,
  AboutModal, App, CandidateCard, HistoricalResidentCard, PossiblePastResidentCard, StructureLossesSection, IntelligenceApp, CorporationIdentity, RecentInteractionsSection, SiteFooter, TranquilityStatusBadge, fetchTranquilityStatus,
  UnifiedSearchResults, CorporationReportSections, CorporationSearchView, CharacterReportSections, CharacterSearchView, SearchResultsView, SystemSearchView,
  resolveSubmittedSearch,
  ReadyApp, HeaderUpdateStatus, ResidencyActivityTimeline, ResultGrid, SolarSystemMap, SystemIdentity, activityTimelineStatuses, projectCelestialLayout, startRecentFeedPolling, startCorporationFeedPolling, relativeTime,
  internalAppDestination,
  LiveActivityContent, LiveActivityView, startLiveActivityPolling,
  setupAfterPoll,
};
