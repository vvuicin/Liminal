const parents = new WeakMap<HTMLElement, { position: string; changed: boolean; users: number }>();

/** A sibling of the scroll surface: native rubber-banding cannot move this frame. */
export function createScrollbarFrame(viewport: HTMLElement) {
  const element = document.createElement("div");
  element.className = "viewport-scrollbar-frame";
  let parent: HTMLElement | null = null;
  function detach() {
    if (!parent) return;
    const state = parents.get(parent);
    if (state && --state.users === 0) {
      if (state.changed && parent.style.position === "relative") parent.style.position = state.position;
      parents.delete(parent);
    }
    element.remove();
    parent = null;
  }
  return {
    element,
    update() {
      if (parent !== viewport.parentElement) {
        detach();
        parent = viewport.parentElement;
        if (!parent) return;
        let state = parents.get(parent);
        if (!state) {
          state = { position: parent.style.position, changed: getComputedStyle(parent).position === "static", users: 0 };
          parents.set(parent, state);
          if (state.changed) parent.style.position = "relative";
        }
        state.users++;
      }
      if (!parent) return;
      if (element.parentElement !== parent) parent.append(element);
      const bounds = viewport.getBoundingClientRect();
      const origin = parent.getBoundingClientRect();
      const style = getComputedStyle(viewport);
      const borderWidth = parseFloat(style.borderLeftWidth) + parseFloat(style.borderRightWidth);
      const borderHeight = parseFloat(style.borderTopWidth) + parseFloat(style.borderBottomWidth);
      const gutterWidth = Math.max(0, viewport.offsetWidth - viewport.clientWidth - Math.round(borderWidth));
      const gutterHeight = Math.max(0, viewport.offsetHeight - viewport.clientHeight - Math.round(borderHeight));
      Object.assign(element.style, {
        left: `${bounds.left + viewport.clientLeft - origin.left - parent.clientLeft + parent.scrollLeft}px`,
        top: `${bounds.top + viewport.clientTop - origin.top - parent.clientTop + parent.scrollTop}px`,
        width: `${bounds.width - borderWidth - gutterWidth}px`,
        height: `${bounds.height - borderHeight - gutterHeight}px`,
        borderRadius: style.borderRadius,
      });
    },
    remove: detach,
  };
}
