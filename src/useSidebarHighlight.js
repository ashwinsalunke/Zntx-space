import { useLayoutEffect, useRef } from "react";

function activeBox(scroll, element) {
  if (!element?.getClientRects().length) return null;
  const frame = scroll.getBoundingClientRect();
  const row = element.getBoundingClientRect();
  return { x: row.left - frame.left + scroll.scrollLeft, y: row.top - frame.top + scroll.scrollTop, width: row.width, height: row.height };
}

export function sidebarSpringFrames(previous, next) {
  const delta = next.y - previous.y;
  const direction = Math.sign(delta);
  const stretch = Math.min(35, 7 + Math.abs(delta) * 0.24);
  const translate = (x, y, sy = 1, sx = 1) => "translate3d(" + x + "px," + y + "px,0) scale(" + sx + "," + sy + ")";
  return [
    { transform: translate(previous.x, previous.y, previous.height / next.height, previous.width / next.width), offset: 0, easing: "cubic-bezier(.36,.05,.25,1)" },
    { transform: translate(next.x, previous.y + delta * 0.48 - (direction < 0 ? stretch : 0), 1 + stretch / next.height, 0.976), offset: 0.39, easing: "cubic-bezier(.18,.75,.27,1)" },
    { transform: translate(next.x, next.y + direction * 5, 0.94, 1.012), offset: 0.77, easing: "ease-out" },
    { transform: translate(next.x, next.y), offset: 1 },
  ];
}

export default function useSidebarHighlight(scroll, indicator, pathname, visible) {
  const last = useRef(null);
  const motion = useRef(null);
  const layout = useRef(null);
  useLayoutEffect(() => {
    const scroller = scroll.current;
    const pill = indicator.current;
    if (!scroller || !pill) return;
    const preference = window.matchMedia("(prefers-reduced-motion: reduce)");
    function update(animate) {
      const next = activeBox(scroller, scroller.querySelector(".nav-item[aria-current='page']"));
      if (!next) {
        motion.current?.cancel();
        pill.hidden = true;
        delete scroller.dataset.highlightActive;
        last.current = null;
        return;
      }
      const before = last.current;
      if (before && Object.keys(next).every(key => Math.abs(next[key] - before[key]) < 0.25)) return;
      const previous = motion.current?.playState === "running" ? activeBox(scroller, pill) : before;
      motion.current?.cancel();
      Object.assign(pill.style, {
        width: next.width + "px", height: next.height + "px",
        transform: "translate3d(" + next.x + "px," + next.y + "px,0)",
      });
      pill.hidden = false;
      scroller.dataset.highlightActive = "true";
      last.current = next;
      if (animate && previous && !preference.matches && pill.animate && Math.abs(previous.y - next.y) > 3) {
        motion.current = pill.animate(sidebarSpringFrames(previous, next), {
          duration: Math.min(470, 335 + Math.abs(previous.y - next.y) * 0.45),
        });
      }
    }
    layout.current = update;
    const toggle = () => update(false);
    const resize = typeof window.ResizeObserver === "function" ? new window.ResizeObserver(toggle) : null;
    resize?.observe(scroller);
    if (!resize) window.addEventListener("resize", toggle);
    const reduce = () => { if (preference.matches) motion.current?.cancel(); };
    scroller.addEventListener("toggle", toggle, true);
    preference.addEventListener("change", reduce);
    update(false);
    return () => {
      resize?.disconnect();
      if (!resize) window.removeEventListener("resize", toggle);
      scroller.removeEventListener("toggle", toggle, true);
      preference.removeEventListener("change", reduce);
      motion.current?.cancel();
    };
  }, [scroll, indicator]);
  useLayoutEffect(() => { layout.current?.(visible); }, [pathname, visible]);
}
