import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { Alert, api, Status } from "../api";
import { AccountCenter, Inspector, useAccount } from "../components/Account";
import { ErrorBox, Loading, Toast, useFetch, useToast } from "../components/ui";
import { risk, score100 } from "../format";

const FILTERS: [string, string][] = [["open", "Open"], ["escalated", "Escalated"], ["dismissed", "Dismissed"], ["", "All"]];
const DONE: Record<Status, string> = { escalated: "Escalated", dismissed: "Dismissed", reported: "STR filed for", open: "Reopened" };

export default function Queue({ onChange, version }: { onChange: () => void; version: number }) {
  const { id } = useParams();
  const nav = useNavigate();
  const [filter, setFilter] = useState("open");
  const [search, setSearch] = useState("");
  const toast = useToast();
  const all = useFetch(() => api.alerts(), [version]);
  const listRef = useRef<HTMLDivElement>(null);

  const items: Alert[] = useMemo(() => {
    const q = search.trim().toLowerCase();
    return (all.data?.items ?? []).filter(a =>
      (!filter || a.status === filter) &&
      (!q || [a.account_id, a.city, a.ring, a.customer_type].some(v => v.toLowerCase().includes(q))));
  }, [all.data, filter, search]);

  const selected = id ?? items[0]?.account_id;
  const acc = useAccount(selected);
  const select = useCallback((x: string) => nav(`/queue/${x}`), [nav]);
  const status: Status = all.data?.items.find(x => x.account_id === selected)?.status ?? acc.data?.status?.status ?? "open";

  const decide = useCallback(async (acct: string, s: Status) => {
    try {
      const current = all.data?.items.find(a => a.account_id === acct)?.status;
      const next: Status = current === s ? "open" : s;
      await api.decide(acct, next);
      all.setData(d => d && { ...d, items: d.items.map(a => a.account_id === acct ? { ...a, status: next } : a) });
      toast.show(`${DONE[next]} ${acct}`);
      onChange();
      if (next !== "open" && filter === "open") {
        const i = items.findIndex(a => a.account_id === acct);
        const nxt = items[i + 1] ?? items[i - 1];
        if (nxt) select(nxt.account_id);
      }
    } catch (e: any) { toast.show(e.message); }
  }, [all, items, filter, select, onChange, toast]);

  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement).tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || e.metaKey || e.ctrlKey || e.altKey) return;
      const i = items.findIndex(a => a.account_id === selected);
      if ((e.key === "j" || e.key === "ArrowDown") && items[i + 1]) { e.preventDefault(); select(items[i + 1].account_id); }
      else if ((e.key === "k" || e.key === "ArrowUp") && i > 0) { e.preventDefault(); select(items[i - 1].account_id); }
      else if (e.key === "e" && selected) decide(selected, "escalated");
      else if (e.key === "d" && selected) decide(selected, "dismissed");
      else if (e.key === "c" && selected) nav(`/case/${selected}`);
      else if (e.key === "g" && acc.data?.ring) nav(`/rings/${acc.data.ring}`);
      else if (e.key === "/") { e.preventDefault(); document.getElementById("q-search")?.focus(); }
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [items, selected, select, decide, nav, acc.data]);

  useEffect(() => { listRef.current?.querySelector(".qrow.sel")?.scrollIntoView({ block: "nearest" }); }, [selected]);

  return (
    <div className="workspace">
      <section className="pane" aria-label="Alert queue" ref={listRef} style={{ display: "flex", flexDirection: "column" }}>
        <div className="pane-head">
          <div className="filters" role="group" aria-label="Filter by status">
            {FILTERS.map(([k, l]) => <button key={k} aria-pressed={filter === k} onClick={() => setFilter(k)}>{l}</button>)}
          </div>
          <input id="q-search" className="search" placeholder="Search" value={search} onChange={e => setSearch(e.target.value)} aria-label="Search alerts by account, city, ring or type" />
        </div>
        <div style={{ flex: 1 }}>
          {all.error ? <ErrorBox error={all.error} retry={all.reload} /> :
           !all.data ? <Loading rows={14} /> :
           items.length === 0 ? (
            <div className="empty"><h3>{filter === "open" && !search ? "Queue cleared" : "Nothing matches"}</h3>
              <p>{filter === "open" && !search ? "Every alert has a decision. Check Escalated to follow up." : "Try another search, or switch the filter to All."}</p></div>
           ) : items.map(a => (
            <div key={a.account_id} role="button" tabIndex={0} aria-current={a.account_id === selected}
                 className={`qrow ${a.account_id === selected ? "sel" : ""} ${a.status !== "open" && filter === "" ? "done" : ""}`}
                 onClick={() => select(a.account_id)} onKeyDown={e => e.key === "Enter" && select(a.account_id)}>
              <span className={`qscore ${risk(a.score) === "medium" ? "medium" : ""}`}>{score100(a.score)}</span>
              <span className="qid">{a.account_id}</span>
              <span className="qwhy" title={a.top_reason}>{a.top_reason}</span>
              <span className="qring">{a.ring || "–"}</span>
            </div>
           ))}
        </div>
        <div className="keys" aria-label="Keyboard shortcuts">
          <span><kbd>j</kbd><kbd>k</kbd> move</span><span><kbd>e</kbd> escalate</span><span><kbd>d</kbd> dismiss</span>
          <span><kbd>c</kbd> case</span><span><kbd>g</kbd> ring</span><span><kbd>/</kbd> search</span><span><kbd>:</kbd> command</span>
        </div>
      </section>

      <section className="pane" aria-label="Selected account" style={{ overflow: "hidden" }}>
        {acc.error ? <ErrorBox error={acc.error} retry={acc.reload} /> :
         acc.data ? <div className="enter" key={acc.data.account_id} style={{ height: "100%" }}><AccountCenter a={acc.data} onSelect={select} /></div> :
         all.data && !selected ? <div className="empty"><h3>No alert selected</h3><p>Pick an account from the queue.</p></div> : <Loading rows={10} />}
      </section>

      <aside className="pane inspector" aria-label="Inspector">
        {acc.data ? <div className="enter-2" key={acc.data.account_id} style={{ display: "flex", flexDirection: "column", gap: 18, flex: 1 }}><Inspector a={acc.data} status={status} onDecision={s => decide(acc.data!.account_id, s)} onSelect={select} /></div> : <Loading rows={8} />}
      </aside>
      <Toast text={toast.text} />
    </div>
  );
}
