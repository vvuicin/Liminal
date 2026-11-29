/** Share space equally among overflowing groups, capping short groups at their content height. */
export function allocateReportHeights(desired: number[], available: number): number[] {
  const heights = desired.map(() => 0);
  let pending = desired.map((_, index) => index);
  let remaining = Math.max(0, available);
  while (pending.length) {
    const share = remaining / pending.length;
    const short = pending.filter(index => desired[index] <= share);
    if (!short.length) {
      pending.forEach(index => { heights[index] = share; });
      break;
    }
    short.forEach(index => { heights[index] = Math.max(0, desired[index]); remaining -= heights[index]; });
    pending = pending.filter(index => !short.includes(index));
  }
  // Once every group fits, keep the column filled rather than leaving a void.
  if (!pending.length && heights.length && remaining > 0) {
    const extra = remaining / heights.length;
    return heights.map(height => height + extra);
  }
  return heights;
}

const overlay = '.scroll-fade-layer, .viewport-scrollbar-frame';
const lists = '.result-grid, .top-activity-list, .live-feed-list';
const pixels = (value: string) => Number.parseFloat(value) || 0;
const children = (node: HTMLElement) => Array.from(node.children).filter((child): child is HTMLElement =>
  child instanceof HTMLElement && !child.matches(overlay));

function naturalHeight(node: HTMLElement): number {
  const style = getComputedStyle(node);
  if (node.matches(lists)) {
    const top = node.getBoundingClientRect().top;
    const bottom = children(node).reduce((last, child) =>
      Math.max(last, child.getBoundingClientRect().bottom - top + node.scrollTop), pixels(style.paddingTop));
    return bottom + pixels(style.paddingBottom) + pixels(style.borderBottomWidth);
  }
  if (node.matches('.section-empty')) {
    // Measure the text, not the flex-stretched empty-state background.
    const range = document.createRange();
    range.selectNodeContents(node);
    const textHeight = range.getBoundingClientRect().height;
    return Math.max(pixels(style.lineHeight), textHeight + 4) + pixels(style.paddingTop) + pixels(style.paddingBottom)
      + pixels(style.borderTopWidth) + pixels(style.borderBottomWidth);
  }
  return node.getBoundingClientRect().height;
}

function sectionHeight(section: HTMLElement): number {
  const style = getComputedStyle(section);
  const content = children(section);
  return content.reduce((total, child) => {
    const childStyle = getComputedStyle(child);
    return total + naturalHeight(child) + pixels(childStyle.marginTop) + pixels(childStyle.marginBottom);
  }, pixels(style.paddingTop) + pixels(style.paddingBottom)) + Math.max(0, content.length - 1) * pixels(style.rowGap);
}

/** One sizing policy for System, Corporation and Pilot report sections. */
export function installReportHeights(root: HTMLElement) {
  const desktop = matchMedia('(min-width: 1101px)');
  const managed = new Set<HTMLElement>();
  const observed = new Set<Element>();
  let frame = 0;
  let disposed = false;
  const schedule = () => {
    if (!disposed && !frame) frame = requestAnimationFrame(update);
  };
  const resize = new ResizeObserver(schedule);
  const observe = (node: Element) => {
    if (!observed.has(node)) { observed.add(node); resize.observe(node); }
  };
  const clear = (node: HTMLElement) => {
    node.removeAttribute('data-report-height');
    node.style.removeProperty('--report-allocated-height');
    managed.delete(node);
  };
  function distribute(container: HTMLElement, groups: HTMLElement[]) {
    if (!groups.length) return;
    const style = getComputedStyle(container);
    const fixed = children(container).filter(child => !groups.includes(child));
    const gap = pixels(style.rowGap);
    const available = container.clientHeight - pixels(style.paddingTop) - pixels(style.paddingBottom)
      - fixed.reduce((sum, child) => {
        const css = getComputedStyle(child);
        return sum + child.getBoundingClientRect().height + pixels(css.marginTop) + pixels(css.marginBottom);
      }, 0) - gap * Math.max(0, groups.length + fixed.length - 1);
    const desired = groups.map(group => group.matches('.section-block') ? sectionHeight(group)
      : Math.max(0, ...children(group).filter(child => child.matches('.section-block')).map(sectionHeight)));
    allocateReportHeights(desired, available).forEach((height, index) => {
      const group = groups[index];
      const value = `${Math.round(height * 100) / 100}px`;
      group.setAttribute('data-report-height', '');
      if (group.style.getPropertyValue('--report-allocated-height') !== value)
        group.style.setProperty('--report-allocated-height', value);
      managed.add(group);
    });
  }
  function update() {
    frame = 0;
    for (const node of managed) if (!node.isConnected || !desktop.matches) clear(node);
    for (const node of observed) if (!node.isConnected) { resize.unobserve(node); observed.delete(node); }
    if (!desktop.matches) return;
    observe(root);
    for (const layout of root.querySelectorAll<HTMLElement>('.report-layout')) {
      observe(layout);
      for (const node of layout.querySelectorAll<HTMLElement>('.section-block, .section-heading, .section-empty, .recent-refresh, .result-card, .top-activity-list > li')) observe(node);
      const main = layout.querySelector<HTMLElement>('.corporation-report-sections');
      if (main) {
        observe(main);
        distribute(main, children(main).filter(child => child.matches('.report-residency-columns, .corporation-top-activity')));
      }
      const sidebar = layout.querySelector<HTMLElement>('.report-sidebar');
      if (sidebar) { observe(sidebar); distribute(sidebar, children(sidebar).filter(child => child.matches('.section-block'))); }
    }
  }
  const mutation = new MutationObserver(records => {
    if (records.some(record => !(record.target instanceof Element && record.target.closest(overlay)))) schedule();
  });
  mutation.observe(root, {childList: true, subtree: true, characterData: true});
  desktop.addEventListener('change', schedule);
  window.addEventListener('resize', schedule);
  document.fonts?.addEventListener('loadingdone', schedule);
  schedule();
  return () => {
    disposed = true;
    cancelAnimationFrame(frame);
    mutation.disconnect();
    resize.disconnect();
    desktop.removeEventListener('change', schedule);
    window.removeEventListener('resize', schedule);
    document.fonts?.removeEventListener('loadingdone', schedule);
    for (const node of managed) clear(node);
  };
}
