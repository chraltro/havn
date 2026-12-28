const mark = (el: HTMLElement) => el.toggleAttribute("data-more", el.scrollHeight - el.scrollTop > el.clientHeight + 4);

/** For the `ref` of a list that scrolls: says on it whether there is more under its edge, which then fades. */
export const more = (el: HTMLElement | null) => {
  if (!el) return;
  const look = () => mark(el);
  look();
  el.addEventListener("scroll", look, { passive: true });
  const sizes = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(look);
  sizes?.observe(el);
  for (const child of el.children) sizes?.observe(child);
  return () => {
    el.removeEventListener("scroll", look);
    sizes?.disconnect();
  };
};
