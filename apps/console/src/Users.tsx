import { useCallback, useEffect, useState } from "react";
import { KeyRound, RefreshCw, ShieldCheck, UserPlus, UserX, Users as UsersIcon } from "lucide-react";
import { api, clock, type Row } from "./api";
import { useLang } from "./lang";

const roleHelp: Record<string, string> = {
  viewer: "Read-only: sees every page, changes nothing.",
  approver: "Can approve deletes, change settings, add shares and decide uploads.",
  admin: "Everything an approver can do, plus accounts.",
};

export default function Users() {
  const { t } = useLang();
  const [data, setData] = useState<any>(null);
  const [draft, setDraft] = useState({ username: "", role: "viewer" });
  const [created, setCreated] = useState<any>(null);
  const [error, setError] = useState(""), [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try { setData(await api("/users")); setError(""); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }, []);
  useEffect(() => { load(); }, [load]);

  async function create(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true); setError(""); setCreated(null);
    try {
      const account = await api("/users", { method: "POST", body: JSON.stringify(draft) });
      setCreated(account);
      setDraft({ username: "", role: "viewer" });
      await load();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  async function setRole(username: string, role: string) {
    setBusy(true); setError("");
    try { await api(`/users/${encodeURIComponent(username)}/role`, { method: "POST", body: JSON.stringify({ role }) }); await load(); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  async function setActive(username: string, active: boolean) {
    setBusy(true); setError("");
    try { await api(`/users/${encodeURIComponent(username)}/active`, { method: "POST", body: JSON.stringify({ active }) }); await load(); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  return <>
    <div className="page-heading"><div><div className="eyebrow">{t("ACCESS CONTROL")}</div>
      <h1>{t("Console accounts")}</h1><p>{t("Who may look, who may act, and who may add people. Every change is recorded in the audit log.")}</p></div>
      <button className="btn secondary" onClick={load} disabled={busy}><RefreshCw size={15} className={busy ? "spin" : ""} />{t("Refresh")}</button>
    </div>
    {error && <div className="form-error" role="alert">{error}</div>}
    {created && <div className="purge-notice" role="status">
      <strong>{created.username}</strong> {t("was created as")} {created.role}{t(". This password is shown once:")}
      <code className="generated-password">{created.password}</code>
      {t("Give it to the person through a channel you trust; they can sign in immediately.")}
    </div>}
    <section className="panel"><div className="panel-heading"><div><h2>{t("Add an account")}</h2>
      <p>{t("A generated password is shown once. There is no password reset in the console yet; use the server CLI.")}</p></div></div>
      <form className="purge-form" onSubmit={create}>
        <input aria-label={t("Username")} placeholder={t("Username, e.g. it.supervisor")} value={draft.username}
          onChange={e => setDraft({ ...draft, username: e.target.value })} required />
        <select aria-label={t("Role")} value={draft.role} onChange={e => setDraft({ ...draft, role: e.target.value })}>
          {(data?.roles || ["viewer", "approver", "admin"]).map((role: string) => <option key={role} value={role}>{role}</option>)}
        </select>
        <button className="btn" disabled={busy}><UserPlus size={15} />{t("Create account")}</button>
      </form>
      <div className="recovery-footnotes"><div><ShieldCheck size={19} /><p><strong>{t("Least privilege by default.")}</strong> {t("New accounts start as viewer unless you choose otherwise.")}</p></div>
        <div><KeyRound size={19} /><p><strong>{t("Passwords are stored hashed.")}</strong> {t("Nobody, including this console, can read one back.")}</p></div></div>
    </section>
    <section className="panel"><div className="panel-heading"><div><h2>{t("Accounts")}</h2>
      <p>{data ? `${data.items.length} account${data.items.length === 1 ? "" : "s"}` : "Loading…"} {t("· the last active admin cannot be demoted or disabled")}</p></div></div>
      <div className="recovery-table-scroll"><table className="recovery-table"><thead><tr><th>{t("Account")}</th><th>{t("Role")}</th><th>{t("State")}</th><th>{t("Created")}</th><th /></tr></thead>
        <tbody>{(data?.items || []).map((row: Row) => <tr key={row.username}>
          <td><code>{row.username}</code>{row.username === data?.current && <small className="recovery-message">{t("This is you")}</small>}</td>
          <td><select aria-label={`Role for ${row.username}`} value={row.role} disabled={busy}
            onChange={e => setRole(row.username, e.target.value)}>
            {(data?.roles || []).map((role: string) => <option key={role} value={role}>{role}</option>)}
          </select><small className="recovery-message">{roleHelp[row.role]}</small></td>
          <td><span className={`badge ${row.active ? "green" : "orange"}`}>{row.active ? "active" : "disabled"}</span></td>
          <td>{clock(row.created_at)}</td>
          <td>{row.active
            ? <button className="btn secondary" disabled={busy} onClick={() => setActive(row.username, false)}><UserX size={14} />{t("Disable")}</button>
            : <button className="btn secondary" disabled={busy} onClick={() => setActive(row.username, true)}>{t("Enable")}</button>}</td>
        </tr>)}</tbody></table></div>
      {data?.items.length === 0 && <div className="recovery-empty"><UsersIcon size={28} /><h3>{t("No accounts yet")}</h3><p>{t("Create one to give a colleague access.")}</p></div>}
    </section>
  </>;
}
