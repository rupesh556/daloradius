import { useEffect, useRef, useState, type CSSProperties, type PointerEvent } from "react";
import { Icon } from "./ui";

type Mode = "light" | "dark";
const system = matchMedia("(prefers-color-scheme: dark)"), root = document.documentElement;
const saved = (): Mode | null => { try { const t = localStorage.getItem("theme"); return t === "light" || t === "dark" ? t : null; } catch { return null; } };
const now = (): Mode => (root.dataset.theme as Mode) || (system.matches ? "dark" : "light");

/** Before the first drawing: the choice made on this browser. Without one, the computer's own setting. */
export function startTheme() { const t = saved(); if (t) root.dataset.theme = t; }

function useTheme() {
  const [mode, set] = useState(now);
  useEffect(() => {
    const f = () => set(now());
    addEventListener("theme", f); system.addEventListener("change", f);
    return () => { removeEventListener("theme", f); system.removeEventListener("change", f); };
  }, []);
  const flip = () => { const t = now() === "dark" ? "light" : "dark"; root.dataset.theme = t; try { localStorage.setItem("theme", t); } catch { /* kept until the page is closed */ } dispatchEvent(new Event("theme")); };
  return { night: mode === "dark", flip };
}

export function ThemeButton() {
  const { night, flip } = useTheme(), t = night ? "Day mode" : "Night mode";
  return <button className="bell" title={t} aria-label={t} onClick={flip}><Icon n={night ? "sun" : "moon"} /></button>;
}

const FAR = 34, MOST = 70;

/** A hanging lamp. Pulling its cord down puts the light off (night) or on (day). From a keyboard, Enter does the same. */
export function Lamp() {
  const { night, flip } = useTheme(), [y, setY] = useState(0), [held, setHeld] = useState(false), from = useRef(0);
  const down = (e: PointerEvent<HTMLButtonElement>) => { if (e.button) return; e.currentTarget.setPointerCapture(e.pointerId); from.current = e.clientY; setHeld(true); };
  const move = (e: PointerEvent) => { if (held) setY(Math.max(0, Math.min(MOST, e.clientY - from.current))); };
  const up = (e: PointerEvent) => { if (held && e.type === "pointerup" && e.clientY - from.current >= FAR) flip(); setHeld(false); setY(0); };
  return <div className={night ? "lamp off" : "lamp"}><i className="wire" /><svg viewBox="0 0 90 56" aria-hidden="true"><circle className="bulb" cx="45" cy="44" r="10" /><path className="shade" d="M36 2h18l4 8c16 5 26 17 28 34H4c2-17 12-29 28-34z" /></svg>
    <button className={held ? "cord held" : "cord"} style={{ "--y": `${y}px` } as CSSProperties} title={`Pull down for ${night ? "day" : "night"} mode`} aria-label={night ? "Day mode" : "Night mode"}
      onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up} onClick={(e) => { if (!e.detail) flip(); }}><i /><b /></button></div>;
}
