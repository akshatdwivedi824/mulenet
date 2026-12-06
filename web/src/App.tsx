import { useEffect, useRef, useState } from "react";
import { Navigate, NavLink, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { api } from "./api";
import { IconChart, IconQueue, IconRings, IconShield } from "./components/icons";
import { useFetch } from "./components/ui";
import { inr, pct } from "./format";
import CaseFile from "./pages/CaseFile";
import Metrics from "./pages/Metrics";
import Queue from "./pages/Queue";
import Rings from "./pages/Rings";

const HELP = "open A006657 | ring DR016 | case A006657 | rings | metrics | queue";

/** Command bar: type a command, or just an account / ring id. */
function CommandBar() {
  const nav = useNavigate();
  const loc = useLocation();
  const input = useRef<HTMLInputElement>(null);
  const [value, setValue] = useState("");
  const [msg, setMsg] = useState<{ text: string; err?: boolean }>({ text: `Press : to type a command. Try: ${HELP}` });

  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement).tagName;
      if (e.key === ":" && tag !== "INPUT" && tag !== "TEXTAREA") { e.preventDefault(); input.current?.focus(); }
      if (e.key === "Escape" && document.activeElement === input.current) input.current?.blur();
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, []);

  function run(raw: string) {
    const [cmd, arg] = raw.trim().split(/\s+/);
    const up = (s?: string) => (s ?? "").toUpperCase();
    const current = loc.pathname.match(/A\d{6}/)?.[0];
    if (!cmd) return;
    if (/^A\d{6}$/i.test(cmd)) return go(`/queue/${up(cmd)}`, `Opened ${up(cmd)}`);
    if (/^DR\d{3}$/i.test(cmd)) return go(`/rings/${up(cmd)}`, `Opened ring ${up(cmd)}`);
    switch (cmd.toLowerCase()) {
      case "open": return arg ? go(`/queue/${up(arg)}`, `Opened ${up(arg)}`) : setMsg({ text: "Usage: open A006657", err: true });
      case "ring": return arg ? go(`/rings/${up(arg)}`, `Opened ring ${up(arg)}`) : go("/rings", "Rings");
      case "rings": return go("/rings", "Rings");
      case "case": return (arg || current) ? go(`/case/${up(arg) || current}`, `Case file for ${up(arg) || current}`) : setMsg({ text: "Usage: case A006657", err: true });
      case "metrics": case "performance": return go("/metrics", "Model performance");
      case "queue": return go("/queue", "Alert queue");
      case "help": case "?": return setMsg({ text: HELP });
      default: return setMsg({ text: `Unknown command "${cmd}". Try: ${HELP}`, err: true });
    }
  }
  function go(path: string, text: string) { nav(path); setMsg({ text }); setValue(""); input.current?.blur(); }

  return (
    <form className="cmdbar" onSubmit={e => { e.preventDefault(); run(value); }}>
      <span className="prompt" aria-hidden>&gt;</span>
      <input ref={input} value={value} onChange={e => setValue(e.target.value)} placeholder="Type a command or an account id" aria-label="Command" />
      <span className={`msg ${msg.err ? "err" : ""}`} role="status">{msg.text}</span>
    </form>
  );
}

export default function App() {
  const [version, setVersion] = useState(0);
  const summary = useFetch(() => api.summary(), [version]);
  const s = summary.data;
  const refresh = () => setVersion(v => v + 1);

  return (
    <div className="shell">
      <header className="topbar">
        <span className="brand">
          <span className="brand-mark"><IconShield size={15} /></span>
          MuleNet
        </span>
        <nav className="tabs-top" aria-label="Main">
          <NavLink to="/queue"><IconQueue size={15} />Queue</NavLink>
          <NavLink to="/rings"><IconRings size={15} />Rings</NavLink>
          <NavLink to="/metrics"><IconChart size={15} />Performance</NavLink>
        </nav>
        <div className="stats" aria-label="Summary">
          <span className="hot">Open <b>{s?.statuses?.open ?? "–"}</b></span>
          <span>At risk <b>{s ? inr(s.money_at_risk) : "–"}</b></span>
          <span>Rings <b>{s?.rings ?? "–"}</b></span>
          <span>vs rules <b>{s ? `−${pct(s.alert_reduction)}` : "–"}</b></span>
        </div>
      </header>
      <div className="body">
        <Routes>
          <Route path="/" element={<Navigate to="/queue" replace />} />
          <Route path="/queue" element={<Queue onChange={refresh} version={version} />} />
          <Route path="/queue/:id" element={<Queue onChange={refresh} version={version} />} />
          <Route path="/rings" element={<Rings onChange={refresh} />} />
          <Route path="/rings/:id" element={<Rings onChange={refresh} />} />
          <Route path="/metrics" element={<Metrics />} />
          <Route path="/case/:id" element={<CaseFile onChange={refresh} />} />
          <Route path="*" element={<div className="empty"><h3>Page not found</h3><p>Type <kbd>queue</kbd> in the command bar to go back.</p></div>} />
        </Routes>
      </div>
      <CommandBar />
    </div>
  );
}
