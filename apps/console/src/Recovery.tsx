import { useCallback, useEffect, useState } from "react";
import { ArrowDownToLine, CheckCircle2, FileClock, RefreshCw, Search, ShieldCheck, Trash2, TriangleAlert } from "lucide-react";
import { api, clock, type Row } from "./api";
import { useLang } from "./lang";

const labels: Record<string, string> = {
  version_captured: "Version preserved", restored: "Restored & verified",  // t() at render
  restore_failed: "Restore failed", restore_conflict: "Conflict preserved",
  loop_suppressed: "Restore limit reached", delete_observed: "Deletion observed", scan_failed: "Scan paused",
  delete_approved: "Approved delete",
};

export default function Recovery() {
  const { t } = useLang();
  const [data, setData] = useState<any>(null), [query, setQuery] = useState("");
  const [purges, setPurges] = useState<any>(null), [session, setSession] = useState<any>(null);
  const [draft, setDraft] = useState({ device: "", path: "", reason: "" }), [notice, setNotice] = useState("");
  const [error, setError] = useState(""), [busy, setBusy] = useState(false);
  const load = useCallback(async () => {
    setBusy(true);
    try {
      const [history, approved] = await Promise.all([api(`/recovery?q=${encodeURIComponent(query)}`), api("/recovery/purges")]);
      setData(history); setPurges(approved); setError("");
    }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }, [query]);
  useEffect(() => { api("/session").then(setSession).catch(() => {}); }, []);
  useEffect(() => { const debounce = setTimeout(load, 200), interval = setInterval(load, 5000); return () => { clearTimeout(debounce); clearInterval(interval); }; }, [load]);
  async function approve(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true); setNotice("");
    try {
      const created = await api("/recovery/purges", { method: "POST", body: JSON.stringify(draft) });
      setNotice(`Approved until ${clock(created.expires_at)}. The agent stops protecting that file and drops its stored copies; delete the file itself as usual.`);
      setDraft({ device: "", path: "", reason: "" });
      await load();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  async function revoke(grant: string) {
    setBusy(true); setNotice("");
    try { await api(`/recovery/purges/${grant}/revoke`, { method: "POST" }); await load(); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  return <>
    <div className="page-heading"><div><div className="eyebrow">{t("FILEGUARD RECOVERY LAB")}</div>
      <h1>{t("Every version. A way back.")}</h1><p>{t("Follow protected copies, deleted-file recovery, and integrity results.")}</p></div>
      <button className="btn secondary" onClick={load} disabled={busy}><RefreshCw size={15} className={busy ? "spin" : ""} />{t("Refresh")}</button>
    </div>
    <div className="recovery-intro"><div className="recovery-intro-icon"><ShieldCheck size={28} /></div>
      <div><h2>{t("Recover after deletion")}</h2><p>{t("The lab agent preserves stable file content and checks SHA-256 before and after restoration. Existing destinations are never silently overwritten.")}</p></div>
      <span className="badge blue">{t("Disposable lab data")}</span>
    </div>
    {error && <div className="form-error" role="alert">{error}</div>}
    <div className="recovery-metrics">
      {[
        { label: t("Protected versions"), value: data?.stats.versions, icon: FileClock, detail: t("Stable copies reported by agents") },
        { label: t("Verified restores"), value: data?.stats.restored, icon: CheckCircle2, detail: t("Content hash verified by the agent") },
        { label: t("Review events"), value: data?.stats.issues, icon: TriangleAlert, detail: t("Failures, conflicts, and paused scans") },
      ].map(metric => <div className="panel recovery-metric" key={metric.label}><metric.icon size={21} /><span>{metric.label}</span>
        <strong>{metric.value ?? "—"}</strong><small>{metric.detail}</small></div>)}
    </div>
    {purges?.enabled && <section className="panel"><div className="panel-heading"><div><h2>{t("Approved delete")}</h2><p>{t("Authorise one file for deletion without recovery. This console never deletes the file: the agent drops its stored copies and stops protecting it, and the file is then deleted as usual.")}</p></div></div>
      <form className="purge-form" onSubmit={approve}>
        <input aria-label={t("Agent hostname")} placeholder={t("Agent hostname, e.g. FILEGUARD-LAB01")} value={draft.device} onChange={e => setDraft({ ...draft, device: e.target.value })} required />
        <input aria-label={t("Relative file path")} placeholder={t("Relative path, e.g. department/wrong.docx")} value={draft.path} onChange={e => setDraft({ ...draft, path: e.target.value })} required />
        <input aria-label={t("Reason")} placeholder={t("Reason (recorded in the audit log)")} value={draft.reason} onChange={e => setDraft({ ...draft, reason: e.target.value })} required />
        <button className="btn" disabled={busy}><Trash2 size={15} />{t("Approve delete")}</button>
      </form>
      {notice && <div className="purge-notice" role="status">{notice}</div>}
      <div className="recovery-table-scroll"><table className="recovery-table"><thead><tr><th>{t("File / agent")}</th><th>{t("State")}</th><th>{t("Approved by")}</th><th>{t("Window ends")}</th><th /></tr></thead>
        <tbody>{purges.items.map((grant: Row) => <tr key={grant.grant_key}>
          <td><code>{grant.relative_path}</code><small>{grant.device} · {grant.reason}</small></td>
          <td><span className={`badge ${grant.state === "applied" ? "green" : grant.state === "approved" ? "blue" : "orange"}`}>{t(grant.state, grant.state === "applied" ? "طُبّق" : grant.state === "approved" ? "معتمد" : "منتهٍ")}</span>{grant.applied_at && <small className="recovery-message">{t("Applied")} {clock(grant.applied_at)}</small>}</td>
          <td>{grant.actor}</td><td>{clock(grant.expires_at)}</td>
          <td>{grant.state === "approved" && <button className="btn secondary" onClick={() => revoke(grant.grant_key)} disabled={busy}>{t("Revoke")}</button>}</td>
        </tr>)}</tbody></table></div>
      {purges.items.length === 0 && <div className="recovery-empty"><Trash2 size={28} /><h3>{t("No approved deletes")}</h3><p>{t("An approved delete only affects the agent it names, expires on its own, and is recorded in the audit log.")}</p></div>}
    </section>}
    <section className="panel"><div className="panel-heading"><div><h2>{t("Recovery & version history")}</h2><p>{t("The latest 200 matching reports. Copies remain in each agent’s separate repository.")}</p></div>
      <div className="recovery-search"><Search size={16} /><input aria-label={t("Search recovery history")} placeholder={t("Search file or agent…")} value={query} onChange={e => setQuery(e.target.value)} /></div>
    </div>
      <div className="recovery-table-scroll"><table className="recovery-table"><thead><tr><th>{t("File / agent")}</th><th>{t("Outcome")}</th><th>{t("Integrity / version")}</th><th>{t("Time")}</th></tr></thead>
        <tbody>{data?.items.map((row: Row) => <tr key={row.id}><td><button className="recovery-file" onClick={() => setQuery(row.relative_path)}>{row.relative_path || t("Agent scan")}</button><small>{row.device}</small></td>
          <td><span className={`badge ${row.kind === "restored" ? "green" : row.kind === "version_captured" ? "blue" : row.kind === "delete_approved" ? "purple" : "orange"}`}>{t(labels[row.kind] || row.kind)}</span><small className="recovery-message">{row.message}</small></td>
          <td>{row.sha256 ? <><code title={row.sha256}>{t("SHA-256")} {row.sha256.slice(0, 12)}…</code><small title={row.version_id}>{row.bytes?.toLocaleString()} {t("bytes ·")} {row.version_id?.slice(0, 8)}</small></> : <span className="muted">{t("No version")}</span>}</td><td><span>{clock(row.ts)}</span></td></tr>)}</tbody>
      </table></div>
      {!data && !error && <div className="recovery-empty">{t("Loading recovery reports…")}</div>}
      {data?.items.length === 0 && <div className="recovery-empty"><FileClock size={30} /><h3>{query ? t("No matching recovery reports") : t("Your recovery history starts here")}</h3><p>{t("Start the lab recovery agent to preserve a first version. This page shows actual agent reports.")}</p></div>}
    </section>
    <div className="recovery-footnotes"><div><ArrowDownToLine size={19} /><p><strong>{t("Local policy, centrally visible.")}</strong> {t("Automatic restore is configured on the lab agent. This console does not send restore or retention commands.")}</p></div>
      <div><TriangleAlert size={19} /><p><strong>{t("Content recovery MVP.")}</strong> {t("It does not block deletion. Windows Service installation, NTFS ACLs, user attribution, large-volume performance, and production backup hardening need separate validation.")}</p></div></div>
  </>;
}
