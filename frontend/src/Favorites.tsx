import { createContext, ReactNode, useContext, useEffect, useState } from "react";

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

function FavoriteActivity({ activity }: { activity?: Activity }) {
  if (!activity) return null;
  const count = activity.killmail_count;
  const losses = activity.structure_losses ?? 0;
  const residences = activity.residencies ?? [];
  const affiliation = activity.corporation;
  return <div className="favorite-activity">
    <span>{count ? count + (count === 1 ? " public kill in 24h" : " public kills in 24h") : "No public combat in 24h"}</span>
    <span>Last activity <LastActivity activity={activity} /></span>
    {losses > 0 && <span className="favorite-loss">{losses + (losses === 1 ? " structure loss" : " structure losses")}</span>}
    {residences.length > 0 && <ul className="favorite-residences">
      {residences.slice(0, 3).map(row => <li key={row.name + ":" + row.disposition}>
        {row.disposition === "resident_candidate" ? "Resident" : "Potential resident"} in{" "}
        <a href={"/?system=" + encodeURIComponent(row.name)}>{row.name}</a>
      </li>)}
      {residences.length > 3 && <li>{residences.length - 3} more in the full report</li>}
    </ul>}
    {affiliation && <span>{affiliation.id < 2_000_000 ? "NPC Corporation" :
      <a href={"/?corporation=" + affiliation.id}>{affiliation.name ?? "Corporation " + affiliation.id}</a>
    }</span>}
  </div>;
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
    let inFlight = false;
    async function refresh() {
      if (!entries || document.hidden || inFlight) return;
      inFlight = true;
      try {
        const snapshot = await loadActivity(entries, controller.signal);
        if (!controller.signal.aborted) { setActivity(snapshot); setStale(false); }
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
          <h2 id={"favorites-" + group.kind}>{group.title}</h2>
          {list.length ? <ul className="favorite-list">{list.map(entry => {
            const summary = activity?.get(favoriteKey(entry));
            const favorite = summary?.name ? { ...entry, label: summary.name } : entry;
            return <li key={favoriteKey(entry)} className="favorite-row">
              <div className="favorite-row-heading">
                <a href={favoriteHref(favorite)}>{favorite.label}</a><FavoriteButton favorite={favorite} />
              </div>
              <FavoriteActivity activity={summary} />
            </li>;
          })}</ul> : <p className="section-empty">{group.empty}</p>}
        </section>;
      })}
    </div>
  </section>;
}
