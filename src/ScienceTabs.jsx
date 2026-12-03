import React, { useId, useRef } from "react";

export function ScienceTabs({ tabs, active, onChange, label, children }) {
  const id = useId();
  const row = useRef(null);
  function navigate(event) {
    const current = tabs.findIndex(([key]) => key === active);
    const next = ({
      ArrowLeft: (current - 1 + tabs.length) % tabs.length,
      ArrowRight: (current + 1) % tabs.length, Home: 0, End: tabs.length - 1,
    })[event.key];
    if (next === undefined) return;
    event.preventDefault();
    onChange(tabs[next][0]);
    row.current.children[next].focus();
  }
  return <>
    <div className="science-tabs" role="tablist" aria-label={label} ref={row} onKeyDown={navigate}>
      {tabs.map(([key, name]) => <button key={key} role="tab" type="button" id={id + "-" + key}
        aria-selected={active === key} aria-controls={id + "-panel"} tabIndex={active === key ? 0 : -1}
        onClick={() => onChange(key)}>{name}</button>)}
    </div>
    <div className="science-tab-panel" role="tabpanel" id={id + "-panel"} aria-labelledby={id + "-" + active} tabIndex={0}>
      {children}
    </div>
  </>;
}
