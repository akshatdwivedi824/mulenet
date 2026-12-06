import { useEffect, useState } from "react";
import { Status } from "../api";
import { risk, score100 } from "../format";

/** Data loading with loading / error state. Re-runs when deps change. */
export function useFetch<T>(fn: () => Promise<T>, deps: any[]) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let live = true;
    setLoading(true);
    setError(null);
    fn().then(d => live && setData(d))
      .catch(e => live && setError(String(e.message ?? e)))
      .finally(() => live && setLoading(false));
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick]);
  return { data, error, loading, reload: () => setTick(t => t + 1), setData };
}

export const ScoreChip = ({ score }: { score: number | null }) =>
  score == null ? <span className="faint">–</span> :
    <span className={`chip ${risk(score) === "high" ? "risk" : risk(score) === "medium" ? "warn" : "status"} mono`}>{score100(score)}</span>;

const STATUS_TEXT: Record<Status, string> = { open: "Open", escalated: "Escalated", dismissed: "Dismissed", reported: "STR filed" };
export const StatusTag = ({ status }: { status: Status }) =>
  status === "open" ? null : <span className={`chip ${status === "reported" ? "reported" : "status"}`}>{STATUS_TEXT[status]}</span>;

export function Loading({ rows = 6 }: { rows?: number }) {
  return <div aria-busy="true" aria-label="Loading">{Array.from({ length: rows }, (_, i) => <div key={i} className="skeleton" style={{ width: `${88 - (i % 3) * 16}%` }} />)}</div>;
}

export function ErrorBox({ error, retry }: { error: string; retry?: () => void }) {
  const offline = /Failed to fetch|NetworkError|502|503|504|ECONNREFUSED/.test(error);
  return (
    <div className="error" role="alert">
      <strong>{offline ? "Can't reach the MuleNet API." : "Request failed."}</strong>{" "}
      <span className="muted">{offline ? "Start it with: uvicorn api.main:app --reload --port 8000" : error}</span>
      {retry && <button className="btn" style={{ marginLeft: 10 }} onClick={retry}>Try again</button>}
    </div>
  );
}

export function Toast({ text }: { text: string | null }) {
  return text ? <div className="toast" role="status">{text}</div> : null;
}

export function useToast() {
  const [text, setText] = useState<string | null>(null);
  const show = (t: string) => { setText(t); window.setTimeout(() => setText(null), 1800); };
  return { text, show };
}
