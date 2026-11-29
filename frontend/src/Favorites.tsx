import { createContext, ReactNode, useContext, useEffect, useState } from "react";
import { CardMedia, EntityIdentity, EvidenceCard, Metadata, SectionHeading } from "./report-components";
import { createFavoritePilotProfiles } from "./favorites-pilot-profiles";

type FavoriteKind = "system" | "corporation" | "character";
type Favorite = { kind: FavoriteKind; id: number; label: string };
type Activity = {
  id: number;
  name: string | null;
  killmail_count: number;
  latest_kill_at: string | null;
  latest_kill_day?: string | null;
  structure_losses?: number;
  residencies?: { name: string; disposition: "resident_candidate" | "potential_resident" }[];
  corporation?: { id: number; name: string | null } | null;
};
type ActivityFeed = { systems: Activity[]; corporations: Activity[]; pilots: Activity[] };

const STORAGE_KEY = "liminal:favorites:v1";
const BATCH_SIZE = 50;
const GROUPS = [
  { kind: "system", title: "Systems", empty: "Star a system from its report." },
  { kind: "corporation", title: "Corps", empty: "Star a corporation from its report." },
  { kind: "character", title: "Pilots", empty: "Star a pilot from their report." },
] as const;
const FavoritesContext = createContext<{
  entries: Favorite[];
  canSave: boolean;
  toggle: (favorite: Favorite) => void;
} | null>(null);
const activityTime = new Intl.DateTimeFormat("en-GB", {
  month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "UTC",
});

const activityDay = new Intl.DateTimeFormat("en-GB", {
  year: "numeric", month: "short", day: "numeric", timeZone: "UTC",
});

function LastActivity({ activity }: { activity: Activity }) {
  if (activity.latest_kill_at) return <time dateTime={activity.latest_kill_at}>
    {activityTime.format(new Date(activity.latest_kill_at))} UTC
  </time>;
  if (activity.latest_kill_day) return <time dateTime={activity.latest_kill_day}>
    {activityDay.format(new Date(activity.latest_kill_day + "T00:00:00Z"))} (date only)
  </time>;
  return <>Not recorded</>;
}

function favoriteKey(entry: Pick<Favorite, "kind" | "id">) {
  return entry.kind + ":" + entry.id;
}

function parseFavorites(saved: string | null): Favorite[] {
  try {
    const entries: unknown = JSON.parse(saved ?? "[]");
    if (!Array.isArray(entries)) return [];
    const valid = new Map<string, Favorite>();
    for (const entry of entries) {
      if (!entry || !GROUPS.some(group => group.kind === entry.kind)
        || !Number.isSafeInteger(entry.id) || entry.id <= 0 || typeof entry.label !== "string" || !entry.label.trim()
        || (entry.kind === "system" && entry.id >= 2 ** 31)
        || (entry.kind === "corporation" && entry.id < 2_000_000)) continue;
      valid.set(favoriteKey(entry), { kind: entry.kind, id: entry.id, label: entry.label });
    }
    return Array.from(valid.values());
  } catch {
    return [];
  }
}

function toggleEntry(entries: Favorite[], favorite: Favorite) {
  const key = favoriteKey(favorite);
  return entries.some(entry => favoriteKey(entry) === key)
    ? entries.filter(entry => favoriteKey(entry) !== key)
    : [...entries, favorite];
}

export function FavoritesProvider({ children }: { children: ReactNode }) {
  const [entries, setEntries] = useState(() => {
    try { return parseFavorites(window.localStorage.getItem(STORAGE_KEY)); }
    catch { return []; }
  });
  const [canSave, setCanSave] = useState(true);

  useEffect(() => {
    function sync(event: StorageEvent) {
      if (event.key === STORAGE_KEY || event.key === null) setEntries(parseFavorites(event.newValue));
    }
    window.addEventListener("storage", sync);
    return () => window.removeEventListener("storage", sync);
  }, []);

  function toggle(favorite: Favorite) {
    let next = toggleEntry(entries, favorite);
    try {
      const saved = canSave ? parseFavorites(window.localStorage.getItem(STORAGE_KEY)) : entries;
      const updated = toggleEntry(saved, favorite);
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(updated));
      next = updated;
      setCanSave(true);
    } catch {
      setCanSave(false);
    }
    setEntries(next);
  }

  return <FavoritesContext.Provider value={{ entries, canSave, toggle }}>{children}</FavoritesContext.Provider>;
}

export function StarIcon({ filled = false }: { filled?: boolean }) {
  return <svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true"
    fill={filled ? "currentColor" : "none"} stroke="currentColor" strokeWidth="1.5">
    <path d="m12 2.8 2.8 6.4 6.9.6-5.2 4.6 1.6 6.8-6.1-3.6-6.1 3.6 1.6-6.8-5.2-4.6 6.9-.6z" />
  </svg>;
}

export function FavoriteButton({ favorite }: { favorite: Favorite }) {
  const favorites = useContext(FavoritesContext);
  if (!favorites) return null;
  const selected = favorites.entries.some(entry => favoriteKey(entry) === favoriteKey(favorite));
  return <button
    type="button"
    className="favorite-button"
    aria-label={"Favorite " + favorite.label}
    aria-pressed={selected}
    title={selected ? "Remove from Favorites" : "Add to Favorites"}
    onClick={() => favorites.toggle(favorite)}
  >
    <StarIcon filled={selected} />
  </button>;
}

async function loadActivity(entries: Favorite[], signal: AbortSignal) {
  const summaries = new Map<string, Activity>();
  for (let offset = 0; offset < entries.length; offset += BATCH_SIZE) {
    const batch = entries.slice(offset, offset + BATCH_SIZE);
    const response = await fetch("/api/v1/favorites/activity", {
      method: "POST", cache: "no-store", signal,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        system_ids: batch.filter(entry => entry.kind === "system").map(entry => entry.id),
        corporation_ids: batch.filter(entry => entry.kind === "corporation").map(entry => entry.id),
        pilot_ids: batch.filter(entry => entry.kind === "character").map(entry => entry.id),
      }),
    });
    if (!response.ok) throw new Error("Favorites activity is unavailable");
    const feed = await response.json() as ActivityFeed;
    for (const [kind, group] of [
      ["system", feed.systems], ["corporation", feed.corporations], ["character", feed.pilots],
    ] as const) {
      for (const row of group) summaries.set(favoriteKey({ kind, id: row.id }), row);
    }
  }
  return summaries;
}

function FavoriteActivity({ activity, kind }: { activity?: Activity; kind: FavoriteKind }) {
  const count = activity?.killmail_count ?? 0;
  const residences = activity?.residencies ?? [];
  const affiliation = activity?.corporation;
  const firstHome = residences[0];
  return <Metadata compact fields={[
    ["Combat · 24h", !activity ? "Unavailable" : count ? `${count} kill${count === 1 ? "" : "s"}` : "No activity recorded"],
    ["Last activity", activity ? <LastActivity activity={activity} /> : "Unavailable"],
    ...(activity?.structure_losses != null ? [["Structure losses · 24h", activity.structure_losses] as const] : []),
    ...(firstHome ? [[firstHome.disposition === "resident_candidate" ? "Resident in" : "Potential resident in", <>
      <a href={"/?system=" + encodeURIComponent(firstHome.name)}>{firstHome.name}</a>
      {residences.length > 1 && <span title={residences.map(row => `${row.name}: ${row.disposition === "resident_candidate" ? "Resident" : "Potential resident"}`).join("; ")}> · +{residences.length - 1} more in report</span>}
    </>] as const] : []),
    ...(kind === "character" ? [["Corporation", !affiliation ? "Unavailable" : affiliation.id < 2_000_000 ? "NPC Corporation" :
      <a href={"/?corporation=" + affiliation.id}>{affiliation.name ?? "Corporation " + affiliation.id}</a>] as const] : []),
  ]} />;
}

export function FavoriteCard({ entry, activity }: { entry: Favorite; activity?: Activity }) {
  const favorite = activity?.name ? { ...entry, label: activity.name } : entry;
  const label = entry.kind === "system" ? "System" : entry.kind === "corporation" ? "Corporation" : "Pilot";
  const image = entry.kind === "system" ? undefined :
    `https://images.evetech.net/${entry.kind === "character" ? "characters" : "corporations"}/${entry.id}/${entry.kind === "character" ? "portrait" : "logo"}?size=128`;
  return <EvidenceCard className="candidate-card result-card favorite-card" label={label}
    identity={<div className="favorite-card-identity"><EntityIdentity name={favorite.label} href={favoriteHref(favorite)} /><FavoriteButton favorite={favorite} /></div>}
    media={<CardMedia src={image} imageClassName={entry.kind === "corporation" ? "corporation-logo" : undefined} />}>
    <FavoriteActivity activity={activity} kind={entry.kind} />
  </EvidenceCard>;
}

function favoriteHref(entry: Favorite) {
  return "/?" + (entry.kind === "system" ? "system=" + encodeURIComponent(entry.label) : entry.kind + "=" + entry.id);
}

export function FavoritesContent() {
  const favorites = useContext(FavoritesContext);
  const entries = favorites?.entries;
  const [activity, setActivity] = useState<Map<string, Activity> | null>(null);
  const [stale, setStale] = useState(false);

  useEffect(() => {
    if (!entries?.length) return;
    const controller = new AbortController();
    const profiles = createFavoritePilotProfiles({
      signal: controller.signal,
      canLoad: () => !document.hidden,
      onProfile: (id, corporation) => {
        if (controller.signal.aborted) return;
        setActivity(current => {
          const key = favoriteKey({ kind: "character", id });
          const row = current?.get(key);
          if (!current || !row || row.corporation) return current;
          const next = new Map(current);
          next.set(key, { ...row, corporation });
          return next;
        });
      },
    });
    let inFlight = false;
    async function refresh() {
      if (!entries || document.hidden || inFlight) return;
      inFlight = true;
      try {
        const snapshot = await loadActivity(entries, controller.signal);
        if (!controller.signal.aborted) { setActivity(profiles.enrich(snapshot)); setStale(false); }
      } catch {
        if (!controller.signal.aborted) setStale(true);
      } finally {
        inFlight = false;
      }
    }
    void refresh();
    const timer = window.setInterval(refresh, 10_000);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      controller.abort();
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [entries]);

  return <section className="favorites-content">
    <header className="favorites-heading">
      <h1>Favorites</h1>
      {favorites?.canSave === false && <p role="status">Your browser blocked saving. Changes apply in this tab.</p>}
      {entries?.length ? stale
        ? <p role="status">{activity ? "Showing the last available activity." : "Activity is temporarily unavailable."}</p>
        : !activity && <p role="status">Checking recent activity…</p> : null}
    </header>
    <div className="favorites-columns">
      {GROUPS.map(group => {
        const list = entries?.filter(entry => entry.kind === group.kind) ?? [];
        return <section className="favorite-column" key={group.kind} aria-labelledby={"favorites-" + group.kind}>
          <SectionHeading title={<span id={"favorites-" + group.kind}>{group.title}</span>} summary={`${list.length} SAVED`} />
          {list.length ? <div className="result-grid residency-results favorite-list is-scrollable" role="region" aria-label={`Favorite ${group.title.toLowerCase()}`} tabIndex={0}>
            {list.map(entry => <FavoriteCard key={favoriteKey(entry)} entry={entry} activity={activity?.get(favoriteKey(entry))} />)}
          </div> : <p className="section-empty">{group.empty}</p>}
        </section>;
      })}
    </div>
  </section>;
}
