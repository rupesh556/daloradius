import { useState } from "react";
import { getLayout, setLayout, useShell, type Layout } from "../ui";

const Split = () => <svg viewBox="0 0 220 110" aria-hidden="true"><rect className="on" x="10" y="12" width="70" height="16" rx="3" />{[0, 1, 2].map((i) => <rect key={i} x="10" y={34 + i * 22} width="70" height="16" rx="3" />)}<circle cx="106" cy="24" r="11" /><rect x="124" y="16" width="56" height="8" rx="3" />{[0, 1, 2, 3].map((i) => <rect key={i} x="95" y={46 + i * 13} width={i % 2 ? 84 : 112} height="6" rx="3" />)}</svg>;
const Grid = () => <svg viewBox="0 0 220 110" aria-hidden="true"><rect className="on" x="10" y="12" width="40" height="12" rx="3" />{[0, 1, 2, 3].map((i) => <rect key={i} x="10" y={30 + i * 17} width="40" height="10" rx="3" />)}{[0, 1, 2, 3, 4].map((r) => [0, 1, 2, 3].map((c) => <rect key={`${r}${c}`} x={62 + c * 38} y={12 + r * 18} width="32" height="9" rx="3" />))}</svg>;
const LAYOUTS: [Layout, string, string, () => React.ReactNode][] = [
  ["split", "List and details", "The list on the left, and everything about the chosen user on the right.", Split],
  ["table", "Table with filters", "All columns in one table like Excel, with status and department filters.", Grid],
];

export function Settings() {
  const [v, set] = useState(getLayout), { toast } = useShell();
  const pick = (l: Layout) => { set(l); toast(setLayout(l) ? "Users page changed" : "This browser does not let the panel remember the choice"); };
  return <div className="w"><fieldset className="pick"><legend><h2>Users page</h2></legend><p className="s">This choice is kept in this browser, so each person can have their own.</p>
    <div>{LAYOUTS.map(([id, name, text, Pic]) => <label key={id} className={v === id ? "on" : ""}><Pic /><span><input type="radio" name="layout" checked={v === id} onChange={() => pick(id)} />{name}</span><small>{text}</small></label>)}</div></fieldset>
    <a className="btn" href="#users">Open Users</a></div>;
}
