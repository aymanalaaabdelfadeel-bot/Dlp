import { useCallback, useEffect, useState } from "react";
import { CheckCircle2, FolderInput, RefreshCw, RotateCcw, Search, ShieldCheck, Undo2 } from "lucide-react";
import { api, clock, type Row } from "./api";
import { useLang } from "./lang";

const stateLabel: Record<string, string> = {
  pending: "Queued for the file server",
  awaiting_approval: "Waiting for an approver",
  done: "Restored & verified",
  failed: "Restore failed",
  rejected: "Not approved",
};

const stateTone: Record<string, string> = {
  pending: "blue", awaiting_approval: "orange", done: "green", failed: "orange", rejected: "purple",
};

export default function Restore({ session }: { session: any }) {
  const { t } = useLang();
  const [data, setData] = useState<any>(null), [query, setQuery] = useState("");
  const [chosen, setChosen] = useState<string[]>([]), [pending, setPending] = useState<Row[]>([]);
  const [error, setError] = useState(""), [notice, setNotice] = useState(""), [busy, setBusy] = useState(false);
  const canApprove = session && (session.role === "approver" || session.role === "admin");

  const load = useCallback(async () => {
    try {
      const mine = await api("/restore");
      setData(mine);
      setError("");
      if (mine.enabled && session && (session.role === "approver" || session.role === "admin"))
        setPending((await api("/restore/requests?status=awaiting_approval")).items);
      else setPending([]);
    } catch (e) { setError((e as Error).message); }
  }, [session]);
  useEffect(() => { const interval = setInterval(load, 6000); void load(); return () => clearInterval(interval); }, [load]);

  const items: Row[] = (data?.items || []).filter((item: Row) =>
    !query || item.path.toLowerCase().includes(query.toLowerCase()));

  async function restore() {
    setBusy(true); setNotice("");
    try {
      const result = await api("/restore", { method: "POST", body: JSON.stringify({ paths: chosen }) });
      setNotice(result.message);
      setChosen([]);
      await load();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  async function decide(id: number, action: "approve" | "reject") {
    setBusy(true); setNotice("");
    try {
      await api(`/restore/requests/${id}/${action}`, { method: "POST" });
      setNotice(action === "approve" ? t("Approved. The file server performs it on its next heartbeat.") : t("Rejected. Nothing is restored."));
      await load();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  return <>
    <div className="page-heading">
      <div><div className="eyebrow">{t("SELF-SERVICE RESTORE")}</div>
        <h1>{t("Get your own deleted file back.")}</h1>
        <p>{t("Find the file you deleted, bring it back, and it lands in a folder beside the original. Nothing is written over an existing file.")}</p></div>
      <button className="btn secondary" onClick={load} disabled={busy}><RefreshCw size={15} className={busy ? "spin" : ""} />{t("Refresh")}</button>
    </div>
    {error && <div className="form-error" role="alert">{error}</div>}
    {data && !data.enabled && <section className="panel">
      <div className="panel-heading"><div><h2>{t("Self-service restore is switched off")}</h2>
        <p>{t("An administrator turns it on in Settings and maps the folders each account may recover from. Until then, ask IT to restore the file for you.")}</p></div>
        <ShieldCheck size={22} /></div></section>}
    {data?.enabled && <>
      <div className="recovery-metrics">
        {[
          { label: t("Files you can bring back"), value: data.items.length, icon: FolderInput, detail: t("Deleted or changed inside the recovery window") },
          { label: t("Left today"), value: `${data.remaining_today} / ${data.daily_files}`, icon: RotateCcw, detail: t("Above this an approver decides") },
          { label: t("Your folders"), value: data.scopes.length, icon: ShieldCheck, detail: data.scopes.join(" · ") || t("None mapped yet") },
        ].map(metric => <div className="panel recovery-metric" key={metric.label}><metric.icon size={21} /><span>{metric.label}</span>
          <strong>{metric.value ?? "—"}</strong><small>{metric.detail}</small></div>)}
      </div>
      <section className="panel">
        <div className="panel-heading"><div><h2>{t("Your recoverable files")}</h2>
          <p>{t("Only the folders mapped to your account appear here, and only for the last")} {data.window_days} {t("days.")}</p></div>
          <div className="recovery-search"><Search size={16} /><input aria-label={t("Search your files")} placeholder={t("Search file or folder…")} value={query} onChange={e => setQuery(e.target.value)} /></div>
        </div>
        {notice && <div className="purge-notice" role="status"><CheckCircle2 size={16} /> {notice}</div>}
        <div className="recovery-table-scroll"><table className="recovery-table">
          <thead><tr><th /><th>{t("File")}</th><th>{t("Last change")}</th><th>{t("State")}</th></tr></thead>
          <tbody>{items.map((item: Row) => <tr key={item.path}>
            <td><input type="checkbox" aria-label={item.path} checked={chosen.includes(item.path)}
              onChange={e => setChosen(e.target.checked ? [...chosen, item.path] : chosen.filter(path => path !== item.path))} /></td>
            <td><code>{item.path}</code><small>{item.host}{item.bytes ? ` · ${item.bytes.toLocaleString()} ${t("bytes")}` : ""}</small></td>
            <td>{clock(item.when)}</td>
            <td><span className={`badge ${item.deleted ? "orange" : "blue"}`}>{item.deleted ? t("Deleted") : t("A version is stored")}</span></td>
          </tr>)}</tbody></table></div>
        {items.length === 0 && <div className="recovery-empty"><Undo2 size={28} /><h3>{query ? t("No matching file") : t("Nothing to bring back")}</h3>
          <p>{t("Files appear here once the file server has stored a copy of them. If what you need is missing, ask IT to map the folder to your account.")}</p></div>}
        <div className="restore-actions">
          <button className="btn" onClick={restore} disabled={busy || chosen.length === 0}>
            <RotateCcw size={15} />{chosen.length === 0 ? t("Choose a file to restore") : `${t("Restore")} ${chosen.length} ${t("file(s)")}`}</button>
          <small>{t("They land in")} <code>{data.folder}/</code> {t("under the same date folder, never over the original.")}</small>
        </div>
      </section>
      <section className="panel">
        <div className="panel-heading"><div><h2>{t("Your restore requests")}</h2>
          <p>{t("Every request is recorded under your own name in the audit trail, including one an approver refused.")}</p></div></div>
        <div className="recovery-table-scroll"><table className="recovery-table">
          <thead><tr><th>{t("File")}</th><th>{t("Restored to")}</th><th>{t("State")}</th><th>{t("Asked")}</th></tr></thead>
          <tbody>{(data.requests || []).map((row: Row) => <tr key={row.id}>
            <td><code>{row.relative_path}</code>{row.message && <small className="recovery-message">{row.message}</small>}</td>
            <td><code>{row.destination}</code></td>
            <td><span className={`badge ${stateTone[row.status] || "blue"}`}>{t(stateLabel[row.status] || row.status)}</span></td>
            <td>{clock(row.created_at)}</td>
          </tr>)}</tbody></table></div>
        {(data.requests || []).length === 0 && <div className="recovery-empty">{t("You have not asked for a file back yet.")}</div>}
      </section>
      {canApprove && <section className="panel">
        <div className="panel-heading"><div><h2>{t("Waiting for an approver")}</h2>
          <p>{t("A person past their daily allowance asks here instead of being refused. A burst of requests from one account is what a mass delete looks like from this page.")}</p></div></div>
        <div className="recovery-table-scroll"><table className="recovery-table">
          <thead><tr><th>{t("Who")}</th><th>{t("File")}</th><th>{t("Asked")}</th><th /></tr></thead>
          <tbody>{pending.map((row: Row) => <tr key={row.id}>
            <td>{row.requested_by}</td>
            <td><code>{row.relative_path}</code><small>{row.destination}</small></td>
            <td>{clock(row.created_at)}</td>
            <td><button className="btn secondary" onClick={() => decide(row.id, "approve")} disabled={busy}>{t("Approve")}</button>
              <button className="btn secondary" onClick={() => decide(row.id, "reject")} disabled={busy}>{t("Refuse")}</button></td>
          </tr>)}</tbody></table></div>
        {pending.length === 0 && <div className="recovery-empty">{t("Nothing is waiting for a decision.")}</div>}
      </section>}
    </>}
  </>;
}
