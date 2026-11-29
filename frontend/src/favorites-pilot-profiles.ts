export type PilotAffiliation = { id: number; name: string | null };
const PROFILE_TTL = 10 * 60_000;
const RETRY_DELAY = 60_000;
const CONCURRENCY = 3;

/** Hydrate missing current affiliations separately from the fast activity response. */
export function createFavoritePilotProfiles({ signal, onProfile, fetcher = fetch, now = Date.now, canLoad = () => true }: {
  signal: AbortSignal;
  onProfile: (id: number, corporation: PilotAffiliation) => void;
  fetcher?: typeof fetch;
  now?: () => number;
  canLoad?: () => boolean;
}) {
  const cached = new Map<number, { corporation: PilotAffiliation; expires: number }>();
  const retryAt = new Map<number, number>();
  const pending = new Set<number>();
  const queue: number[] = [];
  let active = 0;
  signal.addEventListener('abort', () => { queue.length = 0; pending.clear(); }, { once: true });

  async function load(id: number) {
    const request = new AbortController();
    const abort = () => request.abort();
    signal.addEventListener('abort', abort, { once: true });
    const timer = setTimeout(abort, 15_000);
    try {
      const response = await fetcher(`/api/v1/characters/${id}/profile`, { signal: request.signal, cache: 'no-store' });
      if (!response.ok) throw new Error('Public pilot profile unavailable');
      const profile = await response.json();
      if (signal.aborted || request.signal.aborted) return;
      if (profile?.status !== 'fresh' || profile.character_id !== id
        || !Number.isSafeInteger(profile.corporation_id) || profile.corporation_id <= 0)
        throw new Error('Current corporation is unavailable');
      const corporation = { id: profile.corporation_id,
        name: typeof profile.corporation_name === 'string' && profile.corporation_name.trim() ? profile.corporation_name : null };
      cached.set(id, { corporation, expires: now() + PROFILE_TTL });
      retryAt.delete(id);
      onProfile(id, corporation);
    } catch {
      if (!signal.aborted) retryAt.set(id, now() + RETRY_DELAY);
    } finally {
      clearTimeout(timer);
      signal.removeEventListener('abort', abort);
      pending.delete(id);
      active--;
      drain();
    }
  }
  function drain() {
    while (!signal.aborted && canLoad() && active < CONCURRENCY && queue.length) {
      const id = queue.shift()!;
      active++;
      void load(id);
    }
  }
  function enrich<T extends { id: number; corporation?: PilotAffiliation | null }>(rows: Map<string, T>): Map<string, T> {
    if (signal.aborted) return rows;
    for (const [key, row] of rows) {
      if (!key.startsWith('character:')) continue;
      // An affiliation already supplied by the activity API takes precedence.
      if (row.corporation) { cached.delete(row.id); continue; }
      const saved = cached.get(row.id);
      if (saved && saved.expires > now()) {
        rows.set(key, { ...row, corporation: saved.corporation });
        continue;
      }
      cached.delete(row.id);
      if (!pending.has(row.id) && (retryAt.get(row.id) ?? 0) <= now()) {
        pending.add(row.id);
        queue.push(row.id);
      }
    }
    drain();
    return rows;
  }
  return { enrich };
}
