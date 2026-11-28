/** One presentation group; evidence strength remains on each card's label. */
export function groupPastResidents<C, P>(
  confirmed: readonly C[] | undefined,
  possible: readonly P[] | undefined,
  id: (entry: C | P) => number,
  currentIds: readonly number[] = [],
) {
  const seen = new Set(currentIds);
  const take = (entry: C | P) => {
    const key = id(entry);
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  };
  const recorded = (confirmed ?? []).filter(take);
  const suggested = (possible ?? []).filter(take);
  return { confirmed: recorded, possible: suggested, count: recorded.length + suggested.length };
}
