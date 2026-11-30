import { useCallback, useEffect, useState } from "react";
import {
  Check,
  KeyRound,
  Mail,
  Plus,
  RefreshCw,
  RotateCcw,
  Save,
  CalendarClock,
  HardDrive,
  ShieldOff,
  Send,
  ShieldAlert,
  ShieldCheck,
  UserCheck,
  X,
  PieChart,
  FileText,
  Download,
  Undo2,
  Activity,
  Route,
  Building2,
  Archive,
} from "lucide-react";
import { api, clock, relative, type Row } from "./api";
import { useLang } from "./lang";

/** Set or change your own password. The current one is always required. */
export function ChangePasswordForm({ onDone }: { onDone?: () => void }) {
  const { t } = useLang();
  const [form, setForm] = useState({
    current_password: "",
    new_password: "",
    confirm_password: "",
  });
  const [error, setError] = useState(""),
    [done, setDone] = useState(false),
    [busy, setBusy] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api("/password", { method: "POST", body: JSON.stringify(form) });
      setForm({ current_password: "", new_password: "", confirm_password: "" });
      setDone(true);
      onDone?.();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="settings-form" onSubmit={submit}>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {done && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {t("Your password was changed. Use the new one next time you sign in.")}
        </div>
      )}
      <label>
        <span>{t("Current password")}</span>
        <input
          type="password"
          autoComplete="current-password"
          value={form.current_password}
          onChange={(e) => setForm({ ...form, current_password: e.target.value })}
          required
        />
      </label>
      <label>
        <span>{t("New password (at least 12 characters)")}</span>
        <input
          type="password"
          autoComplete="new-password"
          minLength={12}
          value={form.new_password}
          onChange={(e) => setForm({ ...form, new_password: e.target.value })}
          required
        />
      </label>
      <label>
        <span>{t("Confirm the new password")}</span>
        <input
          type="password"
          autoComplete="new-password"
          minLength={12}
          value={form.confirm_password}
          onChange={(e) => setForm({ ...form, confirm_password: e.target.value })}
          required
        />
      </label>
      <div>
        <button className="btn" disabled={busy}>
          <Save size={15} />
          {t("Save password")}
        </button>
      </div>
    </form>
  );
}

/** First sign-in with a generated password: nothing else opens until it is replaced. */
export function PasswordGate({ session, onDone }: { session: any; onDone: () => void }) {
  const { t } = useLang();
  return (
    <div className="password-gate">
      <section className="panel">
        <div className="panel-heading">
          <div>
            <div className="eyebrow">{t("FIRST SIGN-IN")}</div>
            <h2>{t("Set your own password")}</h2>
            <p>
              <strong>{session.user}</strong> {t("signed in with a generated password. It was shown once to whoever created the account, so replace it before you use the console.")}
            </p>
          </div>
          <KeyRound size={22} />
        </div>
        <ChangePasswordForm onDone={onDone} />
      </section>
    </div>
  );
}

function ExtensionList({
  title,
  description,
  values,
  editable,
  onChange,
  placeholder,
}: {
  title: string;
  description: string;
  values: string[];
  editable: boolean;
  onChange: (values: string[]) => void;
  placeholder: string;
}) {
  const { t } = useLang();
  const [entry, setEntry] = useState("");
  function add() {
    const value = entry.trim().toLowerCase();
    if (!value) return;
    const normalised = value.startsWith(".") ? value : `.${value}`;
    if (!values.includes(normalised)) onChange([...values, normalised].sort());
    setEntry("");
  }
  return (
    <div className="extension-block">
      <h3>{title}</h3>
      <p className="text-muted">{description}</p>
      <div className="ext-list">
        {values.length === 0 && <span className="text-muted">{t("Nothing listed.")}</span>}
        {values.map((extension) => (
          <span className="ext-chip" key={extension}>
            {extension}
            {editable && (
              <button
                type="button"
                aria-label={`Remove ${extension}`}
                onClick={() => onChange(values.filter((item) => item !== extension))}
              >
                <X size={12} />
              </button>
            )}
          </span>
        ))}
      </div>
      {editable && (
        <div className="purge-form extension-add">
          <input
            aria-label={`Add to ${title}`}
            placeholder={placeholder}
            value={entry}
            onChange={(e) => setEntry(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                add();
              }
            }}
          />
          <button className="btn secondary" type="button" onClick={add}>
            <Plus size={15} />
            {t("Add")}
          </button>
        </div>
      )}
    </div>
  );
}


const ALERT_DEFAULTS = {
  enabled: false,
  smtp_host: "",
  smtp_port: 587,
  smtp_security: "starttls",
  smtp_username: "",
  mail_from: "",
  recipients: "",
  offline_seconds: 30,
  cooldown_minutes: 60,
};

const BURST_DEFAULTS = {
  enabled: true,
  window_seconds: 60,
  threshold_files: 300,
  cooldown_minutes: 30,
};

/** Ransomware-pattern detection: the window, the threshold, and the alerts it has raised. */
function BurstPanel() {
  const { t } = useLang();
  const [data, setData] = useState<any>(null);
  const [form, setForm] = useState<any>(BURST_DEFAULTS);
  const [ovr, setOvr] = useState<any>({});
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const result = await api("/burst");
      setData(result);
      setForm({ ...BURST_DEFAULTS, ...result.settings });
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function save() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api("/burst", {
        method: "POST",
        body: JSON.stringify(form),
      });
      setData((current: any) => ({ ...current, settings: result.settings }));
      setForm({ ...BURST_DEFAULTS, ...result.settings });
      setNotice(t("Burst detection saved.", "تم حفظ إعدادات كشف الانفجار."));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function saveOvr(id: number) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api(`/alerts/${id}/ovr`, {
        method: "POST",
        body: JSON.stringify({ reference: ovr[id] ?? "" }),
      });
      await load();
      setNotice(t("OVR reference saved.", "تم حفظ مرجع OVR."));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function acknowledge(id: number) {
    setBusy(true);
    setError("");
    try {
      await api(`/burst/alerts/${id}/acknowledge`, { method: "POST", body: "{}" });
      await load();
      setNotice(t("Alert acknowledged.", "تم إقرار التنبيه."));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const canEdit = Boolean(data?.can_edit);
  const alerts: Row[] = data?.alerts || [];
  const recent: Row[] = data?.recent || [];
  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("Ransomware burst detection")}</h2>
          <p>
            {t("One machine touching hundreds of files in a minute is the shape of an encryption run. When a machine crosses the threshold the console raises a high-priority alert and emails the same recipients as the offline alerts.")}
          </p>
        </div>
        <ShieldAlert size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {notice}
        </div>
      )}
      <form
        className="settings-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(form.enabled)}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
          />
          <span>{t("Alert when one machine shows a burst of file activity")}</span>
        </label>
        <label>
          <span>{t("Files touched by one machine within the window (300 by default)")}</span>
          <input
            type="number"
            min={20}
            max={100000}
            value={form.threshold_files}
            disabled={!canEdit}
            onChange={(e) =>
              setForm({ ...form, threshold_files: Number(e.target.value) })
            }
          />
        </label>
        <label>
          <span>{t("Window in seconds (60 by default)")}</span>
          <input
            type="number"
            min={10}
            max={3600}
            value={form.window_seconds}
            disabled={!canEdit}
            onChange={(e) =>
              setForm({ ...form, window_seconds: Number(e.target.value) })
            }
          />
        </label>
        <label>
          <span>{t("Repeat at most every (minutes)")}</span>
          <input
            type="number"
            min={5}
            max={10080}
            value={form.cooldown_minutes}
            disabled={!canEdit}
            onChange={(e) =>
              setForm({ ...form, cooldown_minutes: Number(e.target.value) })
            }
          />
        </label>
        {canEdit && (
          <div className="inline-row">
            <button className="btn" disabled={busy}>
              <Save size={15} />
              {t("Save detection")}
            </button>
            <button className="btn secondary" type="button" onClick={load} disabled={busy}>
              <RefreshCw size={15} />
              {t("Refresh alerts")}
            </button>
          </div>
        )}
        <p className="text-muted">
          {t("Refused attempts do not count: nothing was destroyed. A burst can also be a migration or a backup job, so check the machine before acting. The scan runs in the management worker every 30 seconds and never slows the agent.")}
        </p>
      </form>
      <h3 className="burst-alerts-title">{t("Filed incidents (most recent 12)")}</h3>
      {recent.length ? (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>{t("WHEN")}</th>
                <th>{t("MACHINE")}</th>
                <th>{t("WHAT HAPPENED")}</th>
                <th>{t("OVR REFERENCE")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {recent.map((alert: any) => (
                <tr key={`ovr-${alert.id}`}>
                  <td className="text-muted">{relative(alert.ts)}</td>
                  <td>
                    <b>{alert.device}</b>
                  </td>
                  <td>{alert.detail}</td>
                  <td>
                    <input
                      value={ovr[alert.id] ?? alert.ovr_ref ?? ""}
                      placeholder={t("e.g. OVR-2026-014")}
                      disabled={!canEdit}
                      onChange={(e) => setOvr({ ...ovr, [alert.id]: e.target.value })}
                      style={{ width: 150 }}
                    />
                  </td>
                  <td>
                    <div style={{ display: "flex", gap: 6, flexWrap: "nowrap" }}>
                      {canEdit && (
                        <button
                          className="btn secondary"
                          type="button"
                          disabled={busy}
                          onClick={() => void saveOvr(alert.id)}
                        >
                          <Save size={14} />
                          {t("Save OVR")}
                        </button>
                      )}
                      <a className="btn secondary" href={`/api/console/alerts/${alert.id}/ovr.pdf`} download>
                        <FileText size={14} />
                        {t("Incident sheet (PDF)")}
                      </a>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="hint">{t("No alerts recorded yet.")}</p>
      )}
      <h3 className="burst-alerts-title">{t("Open alerts")}</h3>
      {alerts.length ? (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>{t("WHEN")}</th>
                <th>{t("MACHINE")}</th>
                <th>{t("WHAT HAPPENED")}</th>
                <th>{t("DELIVERED")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {alerts.map((alert) => (
                <tr key={alert.id}>
                  <td className="text-muted">{relative(alert.ts)}</td>
                  <td>
                    <b>{alert.device}</b>
                  </td>
                  <td>{alert.detail}</td>
                  <td className="text-muted">{alert.notified}</td>
                  <td>
                    {canEdit && (
                      <button
                        className="btn secondary"
                        type="button"
                        disabled={busy}
                        onClick={() => void acknowledge(alert.id)}
                      >
                        <Check size={14} />
                        {t("Acknowledge")}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="text-muted">
          {t("No open alerts. Acknowledged alerts stay in the audit trail.")}
        </p>
      )}
    </section>
  );
}

const REPORT_DAYS = [
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
  "Sunday",
];

const REPORT_LANGUAGES: [string, string][] = [
  ["en", "English"],
  ["ar", "Arabic"],
  ["both", "English, then Arabic"],
];

/** The weekly email report: when it goes out, and the numbers it will carry. */
function ReportPanel() {
  const { t } = useLang();
  const [data, setData] = useState<any>(null);
  const [form, setForm] = useState<any>({
    enabled: true,
    weekday: 0,
    hour: 8,
    language: "en",
  });
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const result = await api("/report");
      setData(result);
      setForm({
        enabled: result.settings.enabled,
        weekday: result.settings.weekday,
        hour: result.settings.hour,
        language: result.settings.language || "en",
      });
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function save() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api("/report", {
        method: "POST",
        body: JSON.stringify(form),
      });
      setData((current: any) => ({ ...current, settings: result.settings }));
      setNotice(t("Report schedule saved.", "تم حفظ موعد التقرير."));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function sendNow() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api("/report/send", { method: "POST", body: "{}" });
      setNotice(
        t(
          `Report sent with ${result.summary.protected_versions} protected files and ${result.summary.restored} restores.`,
          `أُرسل التقرير مع ${result.summary.protected_versions} ملفاً محمياً و${result.summary.restored} استعادة.`,
        ),
      );
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const canEdit = Boolean(data?.can_edit);
  const summary = data?.summary;
  const arabic = data?.arabic;
  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("Weekly report")}</h2>
          <p>
            {t("One email a week with what FileGuard did: files protected, restores, storage used, machines that went silent and any burst of file activity. It goes to the same recipients as the offline alerts.")}
          </p>
        </div>
        <CalendarClock size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {notice}
        </div>
      )}
      <form
        className="settings-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(form.enabled)}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
          />
          <span>{t("Send the weekly report")}</span>
        </label>
        <label>
          <span>{t("Day (Monday morning by default)")}</span>
          <select
            value={form.weekday}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, weekday: Number(e.target.value) })}
          >
            {REPORT_DAYS.map((day, index) => (
              <option key={day} value={index}>
                {day}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span>{t("Hour (server time, 0-23)")}</span>
          <input
            type="number"
            min={0}
            max={23}
            value={form.hour}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, hour: Number(e.target.value) })}
          />
        </label>
        <label>
          <span>{t("Language of the email")}</span>
          <select
            value={form.language}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, language: e.target.value })}
          >
            {REPORT_LANGUAGES.map(([value, label]) => (
              <option key={value} value={value}>
                {t(label)}
              </option>
            ))}
          </select>
        </label>
        {canEdit && (
          <div className="inline-row">
            <button className="btn" disabled={busy}>
              <Save size={15} />
              {t("Save schedule")}
            </button>
            <button
              className="btn secondary"
              type="button"
              disabled={busy || !data?.alerts_ready}
              onClick={sendNow}
            >
              <Send size={15} />
              {t("Send it now")}
            </button>
          </div>
        )}
        <p className="text-muted">
          {data?.alerts_ready
            ? t("SMTP is configured, so the report can go out.", "SMTP مهيأ، فيمكن إرسال التقرير.")
            : t(
                "SMTP is not configured yet: the report will not send until the offline alerts have a server and a recipient.",
                "SMTP غير مهيأ بعد: لن يُرسل التقرير حتى يصبح لتنبيهات الانقطاع خادم ومستلم.",
              )}{" "}
          {data?.settings.last_sent_at
            ? t(
                `Last sent ${relative(data.settings.last_sent_at)}.`,
                `آخر إرسال ${relative(data.settings.last_sent_at)}.`,
              )
            : t("It has not been sent yet.", "لم يُرسل بعد.")}
        </p>
      </form>
      {summary && (
        <div className="report-preview">
          <h3>{t("What the next report will say")}</h3>
          <p className="text-muted">
            {summary.start} to {summary.end}
          </p>
          <div className="report-grid">
            {[
              ["Files protected", summary.protected_versions],
              ["Restores", summary.restored],
              [t("Problems", "مشكلات"), summary.issues],
              [t("File changes seen", "تغييرات ملفات مرصودة"), summary.observed],
              [
                t("Storage used", "المساحة المستخدمة"),
                `${(summary.storage_bytes / (1024 * 1024)).toFixed(1)} MB`,
              ],
              [t("Machines online", "أجهزة متصلة"), `${summary.online} / ${summary.devices}`],
            ].map(([label, value]) => (
              <div key={String(label)}>
                <span>{label}</span>
                <b>{value}</b>
              </div>
            ))}
          </div>
        </div>
      )}
      {arabic && (
        <div className="report-preview" dir="rtl">
          <h3>{t("The same report in Arabic")}</h3>
          <p className="text-muted">
            {t("Sent as-is when the language is Arabic, and after the English text when it is both.")}
          </p>
          <pre className="digest-text report-ar">{arabic}</pre>
        </div>
      )}
    </section>
  );
}

const RESPONSE_DEFAULTS = {
  auto_respond: true,
  cut_smb: true,
  disable_ad: true,
  allow_accounts: "",
  allow_machines: "",
  backup_window_enabled: true,
  backup_start_hour: 20,
  backup_end_hour: 6,
  backup_timezone: "Africa/Cairo",
  armed: false,
  kill_switch: false,
};

/** Automatic response to a confirmed burst: what it cuts, what it never touches, and how to undo it. */
function ResponsePanel() {
  const { t } = useLang();
  const [data, setData] = useState<any>(null);
  const [form, setForm] = useState<any>(RESPONSE_DEFAULTS);
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const result = await api("/response");
      setData(result);
      setForm({
        ...result.settings,
        allow_accounts: (result.settings.allow_accounts || []).join(", "),
        allow_machines: (result.settings.allow_machines || []).join(", "),
      });
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function save() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api("/response", {
        method: "POST",
        body: JSON.stringify(form),
      });
      setData((current: any) => ({ ...current, settings: result.settings }));
      setNotice(t("Response settings saved.", "تم حفظ إعدادات الاستجابة."));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function reenable(id: number) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api(`/response/${id}/reenable`, { method: "POST", body: "{}" });
      setNotice(t("Account re-enabled in the directory.", "أُعيد تفعيل الحساب في الدليل."));
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const canEdit = Boolean(data?.can_edit);
  const responses: Row[] = data?.responses || [];
  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("Automatic ransomware response")}</h2>
          <p>
            {t("When a burst is confirmed, FileGuard stops the account itself: the file server closes its SMB sessions and the directory account is disabled. Nobody has to be awake for it. Allowlisted accounts, allowlisted machines and the backup window are never touched.")}
          </p>
        </div>
        <ShieldOff size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {notice}
        </div>
      )}
      <form
        className="settings-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(form.kill_switch)}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, kill_switch: e.target.checked })}
          />
          <span>{t("Emergency stop: no automatic response at all")}</span>
        </label>
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(form.armed)}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, armed: e.target.checked })}
          />
          <span>{t("I have confirmed this installation may respond automatically")}</span>
        </label>
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(form.auto_respond)}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, auto_respond: e.target.checked })}
          />
          <span>{t("Respond automatically to a confirmed burst")}</span>
        </label>
        {form.auto_respond && (
          <div className="plaintext-warning" role="alert">
            <ShieldAlert size={18} />
            <div>
              <b>{t("This cuts people off without asking.")}</b>
              <p>
                {t("A false positive stops a working account in the middle of the day. The allowlist and the backup window below are what keep Veeam and the other known-good jobs safe, so fill them in before relying on this.")}
              </p>
            </div>
          </div>
        )}
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(form.cut_smb)}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, cut_smb: e.target.checked })}
          />
          <span>{t("Close the account's SMB sessions on the file server")}</span>
        </label>
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(form.disable_ad)}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, disable_ad: e.target.checked })}
          />
          <span>{t("Disable the account in Active Directory (needs directory sign-in configured)")}</span>
        </label>
        <label>
          <span>{t("Accounts never cut (comma separated, e.g. svc-veeam)")}</span>
          <input
            value={form.allow_accounts}
            placeholder={t("svc-veeam, NILEHOPE\\backup")}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, allow_accounts: e.target.value })}
          />
        </label>
        <label>
          <span>{t("Machines never cut (comma separated)")}</span>
          <input
            value={form.allow_machines}
            placeholder={t("HOSP-BACKUP01")}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, allow_machines: e.target.value })}
          />
        </label>
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(form.backup_window_enabled)}
            disabled={!canEdit}
            onChange={(e) =>
              setForm({ ...form, backup_window_enabled: e.target.checked })
            }
          />
          <span>{t("Quiet hours: no response inside the nightly backup window")}</span>
        </label>
        <label>
          <span>{t("Backup window (hours 0-23 in the time zone below)")}</span>
          <span className="inline-row">
            <input
              type="number"
              min={0}
              max={23}
              value={form.backup_start_hour}
              disabled={!canEdit || !form.backup_window_enabled}
              onChange={(e) =>
                setForm({ ...form, backup_start_hour: Number(e.target.value) })
              }
            />
            <input
              type="number"
              min={0}
              max={23}
              value={form.backup_end_hour}
              disabled={!canEdit || !form.backup_window_enabled}
              onChange={(e) =>
                setForm({ ...form, backup_end_hour: Number(e.target.value) })
              }
            />
          </span>
        </label>
        <label>
          <span>{t("Backup window time zone (IANA, for example Africa/Cairo)")}</span>
          <input
            type="text"
            value={form.backup_timezone || ""}
            disabled={!canEdit || !form.backup_window_enabled}
            onChange={(e) => setForm({ ...form, backup_timezone: e.target.value })}
          />
        </label>
        {canEdit && (
          <div className="inline-row">
            <button className="btn" disabled={busy}>
              <Save size={15} />
              {t("Save response")}
            </button>
            <button className="btn secondary" type="button" onClick={load} disabled={busy}>
              <RefreshCw size={15} />
              {t("Refresh")}
            </button>
          </div>
        )}
        <p className="text-muted">
          {data?.directory_ready
            ? t("Directory sign-in is configured, so the account can be disabled and re-enabled.")
            : t("Directory sign-in is not configured: the session cut still runs, the account step is skipped.")}
        </p>
      </form>
      <h3 className="burst-alerts-title">{t("Recent automatic responses")}</h3>
      {responses.length ? (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>{t("WHEN")}</th>
                <th>{t("ACCOUNT")}</th>
                <th>{t("MACHINE")}</th>
                <th>{t("SESSIONS")}</th>
                <th>{t("DIRECTORY")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {responses.map((row) => (
                <tr key={row.id}>
                  <td className="text-muted">{relative(row.ts)}</td>
                  <td>
                    <b>{row.account}</b>
                  </td>
                  <td>{row.device}</td>
                  <td className="text-muted">{row.smb_state}</td>
                  <td className="text-muted">
                    {row.ad_state}
                    {row.reenabled_at
                      ? t(
                          ` · re-enabled by ${row.reenabled_by}`,
                          ` · أُعيد تفعيله بواسطة ${row.reenabled_by}`,
                        )
                      : ""}
                  </td>
                  <td>
                    {row.ad_state === "disabled" && !row.reenabled_at && (
                      <button
                        className="btn secondary"
                        type="button"
                        disabled={busy}
                        onClick={() => void reenable(row.id)}
                      >
                        <RotateCcw size={14} />
                        {t("Re-enable account")}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="text-muted">
          {t("Nothing has been cut. When it happens, every step and its outcome is listed here.")}
        </p>
      )}
    </section>
  );
}

function AlertsPanel() {
  const { t } = useLang();
  const [data, setData] = useState<any>(null);
  const [form, setForm] = useState<any>(ALERT_DEFAULTS);
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const result = await api("/alerts");
      setData(result);
      setForm({
        ...ALERT_DEFAULTS,
        ...result.settings,
        recipients: (result.settings.recipients || []).join(", "),
      });
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function save() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api("/alerts", {
        method: "POST",
        body: JSON.stringify(form),
      });
      setData((current: any) => ({ ...current, settings: result.settings }));
      setForm({
        ...form,
        recipients: (result.settings.recipients || []).join(", "),
      });
      setNotice(t("Alert settings saved.", "تم حفظ إعدادات التنبيهات."));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function sendTest() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api("/alerts/test", { method: "POST", body: "{}" });
      setNotice(
        t(
          `Test message sent to ${result.recipients.join(", ")}.`,
          `أُرسلت رسالة تجريبية إلى ${result.recipients.join(", ")}.`,
        ),
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const canEdit = Boolean(data?.can_edit);
  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("Offline alerts")}</h2>
          <p>
            {t("When a worker stops sending heartbeats, the console emails the people who can do something about it. The same silence threshold decides when a machine shows offline. One message per machine, repeated only after the cooldown.")}
          </p>
        </div>
        <Mail size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {notice}
        </div>
      )}
      <form
        className="settings-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(form.enabled)}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
          />
          <span>{t("Send email alerts when a machine goes silent")}</span>
        </label>
        <label>
          <span>{t("SMTP server")}</span>
          <input
            value={form.smtp_host}
            placeholder="mail.hospital.local"
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, smtp_host: e.target.value })}
          />
        </label>
        <label>
          <span>{t("Port and security")}</span>
          <span className="inline-row">
            <input
              type="number"
              min={1}
              max={65535}
              value={form.smtp_port}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, smtp_port: Number(e.target.value) })}
            />
            <select
              value={form.smtp_security}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, smtp_security: e.target.value })}
            >
              <option value="starttls">{t("STARTTLS")}</option>
              <option value="ssl">{t("SSL/TLS")}</option>
              <option value="none">{t("No encryption (internal relay only)")}</option>
            </select>
          </span>
        </label>
        <label>
          <span>{t("Username (leave empty for an open relay)")}</span>
          <input
            value={form.smtp_username}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, smtp_username: e.target.value })}
          />
        </label>
        <p className="text-muted">
          {t("The SMTP password is never stored here: it is read from the")}{" "}
          <code>{t("FC_SMTP_PASSWORD")}</code> {t("environment variable of the console service.")}{" "}
          {data?.settings.password_set
            ? t("It is set on this server.")
            : t("It is not set, so an internal relay without authentication is assumed.")}
        </p>
        <label>
          <span>{t("From address")}</span>
          <input
            value={form.mail_from}
            placeholder={t("fileguard@hospital.local")}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, mail_from: e.target.value })}
          />
        </label>
        <label>
          <span>{t("Recipients (comma separated)")}</span>
          <input
            value={form.recipients}
            placeholder={t("it@hospital.local, security@hospital.local")}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, recipients: e.target.value })}
          />
        </label>
        <label>
          <span>{t("Alert after this many seconds of silence (30 by default)")}</span>
          <input
            type="number"
            min={20}
            max={86400}
            value={form.offline_seconds}
            disabled={!canEdit}
            onChange={(e) =>
              setForm({ ...form, offline_seconds: Number(e.target.value) })
            }
          />
        </label>
        <label>
          <span>{t("Repeat at most every (minutes)")}</span>
          <input
            type="number"
            min={15}
            max={10080}
            value={form.cooldown_minutes}
            disabled={!canEdit}
            onChange={(e) =>
              setForm({ ...form, cooldown_minutes: Number(e.target.value) })
            }
          />
        </label>
        {canEdit && (
          <div className="inline-row">
            <button className="btn" disabled={busy}>
              <Save size={15} />
              {t("Save alerts")}
            </button>
            <button
              className="btn secondary"
              type="button"
              disabled={busy || !data?.settings.enabled}
              onClick={sendTest}
            >
              <Send size={15} />
              {t("Send test email")}
            </button>
          </div>
        )}
        <p className="text-muted">
          {t("Alerts are sent by the management worker, which checks every 30 seconds. The first message goes out after the configured silence; a machine that comes back gets one \"back online\" note.")}
        </p>
      </form>
    </section>
  );
}


const AD_DEFAULTS = {
  enabled: false,
  server: "",
  port: 636,
  transport: "ldaps",
  base_dn: "",
  bind_dn: "",
  ca_cert_file: "",
  group_map: {} as Record<string, string>,
  plaintext_acknowledged: false,
};

/** The port each transport expects, applied when the transport changes. */
const TRANSPORT_PORTS: Record<string, number> = { ldaps: 636, starttls: 389, ldap: 389 };

function space(bytes: number) {
  const value = Number(bytes || 0);
  if (value >= 1024 ** 4) return `${(value / 1024 ** 4).toFixed(2)} TB`;
  return `${(value / 1024 ** 3).toFixed(1)} GB`;
}

/** When the file server counts files per account, and what it skips while walking. */
/** Decoy files: planted by the file server, matched here on the paths the agent reports. */
function CanaryPanel() {
  const { t } = useLang();
  const [data, setData] = useState<any>(null);
  const [form, setForm] = useState<any>({ enabled: true, names_text: "" });
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const result = await api("/canaries");
      setData(result);
      setForm({
        enabled: result.settings.enabled,
        names_text: (result.settings.names || []).join("\n"),
      });
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function save() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api("/canaries", {
        method: "POST",
        body: JSON.stringify({
          enabled: form.enabled,
          names: String(form.names_text)
            .split("\n")
            .map((line: string) => line.trim())
            .filter(Boolean),
        }),
      });
      setData((current: any) => ({ ...current, settings: result.settings }));
      setNotice(t("Decoy settings saved.", "تم حفظ إعدادات ملفات الطُعم."));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function plant(device: string) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api("/canaries/plant", {
        method: "POST",
        body: JSON.stringify({ device }),
      });
      setNotice(
        result.queued
          ? t(
              `${result.queued} decoy file(s) queued for ${device}. The server plants them on its next heartbeat.`,
              `${result.queued} ملف تمويه في قائمة الانتظار للجهاز ${device}. يزرعها الخادم في أول نبضة قادمة.`,
            )
          : t(
              `${device} already has every decoy file queued or planted.`,
              `الجهاز ${device} لديه كل ملفات التمويه في القائمة أو مزروعة بالفعل.`,
            ),
      );
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const canEdit = Boolean(data?.can_edit);
  const items = data?.items || [];
  const devices = data?.devices || [];
  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("Decoy files")}</h2>
          <p>
            {t("Files nobody has a reason to open: payroll, salaries, a patient list. One touch is a decision rather than a statistic, so it alerts on its own and runs the response chain when the account is known.")}
          </p>
        </div>
        <ShieldOff size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {notice}
        </div>
      )}
      <form
        className="settings-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(form.enabled)}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
          />
          <span>{t("Watch decoy files and alert when one is opened")}</span>
        </label>
        <label>
          <span>{t("Decoy file names, one per line (a name, not a path)")}</span>
          <textarea
            rows={4}
            value={form.names_text}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, names_text: e.target.value })}
          />
        </label>
        {canEdit && (
          <div className="inline-row">
            <button className="btn" disabled={busy}>
              <Save size={15} />
              {t("Save decoy settings")}
            </button>
            <button className="btn secondary" type="button" disabled={busy} onClick={load}>
              <RefreshCw size={15} />
              {t("Reload")}
            </button>
          </div>
        )}
        <p className="text-muted">
          {t("The file server plants them, because only it can write to the share. Planting needs remote commands, which are on from install.")} {data?.remote_commands === false
            ? t(
                "Remote commands are off on this console, so planting will fail until they are on.",
                "الأوامر البعيدة متوقفة على هذه اللوحة، فسيفشل الزرع حتى تُشغَّل.",
              )
            : ""}
        </p>
      </form>
      {devices.length > 0 && (
        <div className="inline-row" style={{ marginTop: 12 }}>
          {devices.map((device: string) => (
            <button
              key={device}
              className="btn secondary"
              type="button"
              disabled={busy || !canEdit}
              onClick={() => void plant(device)}
            >
              <Plus size={14} />
              {t("Plant on")} {device}
            </button>
          ))}
        </div>
      )}
      {items.length > 0 && (
        <div className="table-scroll" style={{ marginTop: 16 }}>
          <table>
            <thead>
              <tr>
                <th>{t("SERVER")}</th>
                <th>{t("DECOY FILE")}</th>
                <th>{t("STATE")}</th>
                <th>{t("PLANTED")}</th>
                <th>{t("LAST TOUCHED")}</th>
              </tr>
            </thead>
            <tbody>
              {items.map((row: Row) => (
                <tr key={row.id}>
                  <td>{row.device}</td>
                  <td>
                    <code className="audit-code">{row.path}</code>
                  </td>
                  <td>
                    <span
                      className={`badge ${
                        row.state === "planted"
                          ? "green"
                          : row.state === "failed"
                            ? "rose"
                            : "muted"
                      }`}
                    >
                      {row.state}
                    </span>
                  </td>
                  <td className="text-muted nowrap">
                    {row.planted_at ? clock(row.planted_at) : "—"}
                  </td>
                  <td className="text-muted nowrap">
                    {row.last_touched_at ? clock(row.last_touched_at) : "never"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

const SIGNAL_DEFAULTS = {
  shadow_copy: true,
  extensions: true,
  entropy: true,
  processes: true,
  extension_text: "",
  process_text: "",
  entropy_threshold: 7.5,
};

/** The signals that do not need a count threshold, and the two lists behind them. */
function SignalsPanel() {
  const { t } = useLang();
  const [data, setData] = useState<any>(null);
  const [form, setForm] = useState<any>(SIGNAL_DEFAULTS);
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const result = await api("/signals");
      setData(result);
      setForm({
        shadow_copy: result.settings.shadow_copy,
        extensions: result.settings.extensions,
        entropy: result.settings.entropy,
        processes: result.settings.processes,
        extension_text: (result.settings.extension_list || []).join("\n"),
        process_text: (result.settings.process_list || []).join("\n"),
        entropy_threshold: result.settings.entropy_threshold,
      });
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function save() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api("/signals", {
        method: "POST",
        body: JSON.stringify({
          shadow_copy: form.shadow_copy,
          extensions: form.extensions,
          entropy: form.entropy,
          processes: form.processes,
          extension_list: String(form.extension_text)
            .split("\n")
            .map((line: string) => line.trim())
            .filter(Boolean),
          process_list: String(form.process_text)
            .split("\n")
            .map((line: string) => line.trim())
            .filter(Boolean),
          entropy_threshold: Number(form.entropy_threshold),
        }),
      });
      setData((current: any) => ({ ...current, settings: result.settings }));
      setNotice(t("Signal settings saved.", "تم حفظ إعدادات الإشارات."));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const canEdit = Boolean(data?.can_edit);
  const recent = data?.recent || [];
  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("Ransomware signals")}</h2>
          <p>
            {t("Things that mean something without waiting for a count. A deleted shadow copy or a file renamed to a known ransomware extension alerts on its own; random content and a listed process name only add weight to a burst.")}
          </p>
        </div>
        <ShieldAlert size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {notice}
        </div>
      )}
      <form
        className="settings-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(form.shadow_copy)}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, shadow_copy: e.target.checked })}
          />
          <span>
            {t("Shadow copy deleted or resized: alert immediately (a restore point is what a wipe removes first)")}
          </span>
        </label>
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(form.extensions)}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, extensions: e.target.checked })}
          />
          <span>
            {t("File renamed to a known ransomware extension: alert immediately, one file is enough")}
          </span>
        </label>
        <label>
          <span>{t("Known ransomware extensions, one per line")}</span>
          <textarea
            rows={5}
            value={form.extension_text}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, extension_text: e.target.value })}
          />
        </label>
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(form.entropy)}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, entropy: e.target.checked })}
          />
          <span>
            {t("Content turned random (high entropy): adds confidence to a burst, never alerts alone")}
          </span>
        </label>
        <label>
          <span>{t("Entropy threshold, bits per byte (5.0-8.0, 7.5 is a good start)")}</span>
          <input
            type="number"
            step="0.1"
            min={5}
            max={8}
            value={form.entropy_threshold}
            disabled={!canEdit}
            onChange={(e) =>
              setForm({ ...form, entropy_threshold: Number(e.target.value) })
            }
          />
        </label>
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(form.processes)}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, processes: e.target.checked })}
          />
          <span>
            {t("A listed process name doing the writes: adds confidence only, because a name is easy to copy")}
          </span>
        </label>
        <label>
          <span>{t("Suspicious process names, one per line")}</span>
          <textarea
            rows={4}
            value={form.process_text}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, process_text: e.target.value })}
          />
        </label>
        {canEdit && (
          <div className="inline-row">
            <button className="btn" disabled={busy}>
              <Save size={15} />
              {t("Save signals")}
            </button>
            <button className="btn secondary" type="button" disabled={busy} onClick={load}>
              <RefreshCw size={15} />
              {t("Reload")}
            </button>
          </div>
        )}
        <p className="text-muted">
          {t("High-confidence signals go out the same way a burst does: console, email and the audit trail. Entropy is measured on a sample of changed files, so it catches bulk encryption rather than a careful attacker working slowly, and a process name can be spoofed, which is why neither of those alerts on its own.")}
        </p>
      </form>
      {recent.length > 0 && (
        <div className="table-scroll" style={{ marginTop: 16 }}>
          <table>
            <thead>
              <tr>
                <th>{t("WHEN")}</th>
                <th>{t("SERVER")}</th>
                <th>{t("SIGNAL")}</th>
                <th>{t("ACCOUNT")}</th>
                <th>{t("FILE")}</th>
                <th>{t("ALERTED")}</th>
              </tr>
            </thead>
            <tbody>
              {recent.map((row: Row) => (
                <tr key={row.id}>
                  <td className="text-muted nowrap">{clock(row.ts)}</td>
                  <td>{row.device}</td>
                  <td>
                    <code className="audit-code">{row.kind}</code>
                  </td>
                  <td>{row.account || "—"}</td>
                  <td className="audit-target">{row.file || "—"}</td>
                  <td>{row.alert_id ? "yes" : t("confidence only")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

const WHATSAPP_DEFAULTS = {
  enabled: false,
  provider: "cloud_api",
  numbers_text: "",
  phone_number_id: "",
  template_name: "fileguard_alert",
  template_language: "ar",
  api_version: "v21.0",
  gateway_url: "",
  notify_burst: true,
  notify_signals: true,
};

/**
 * WhatsApp: the second channel for the two alerts that cannot wait for an email.
 *
 * Two providers behind one switch. The Cloud API is Meta's official route: a business account, an
 * approved utility template, a per-conversation fee. The gateway is a self-hosted sender on the
 * hospital network: no fee, no template approval, and the real risk that WhatsApp bans the number.
 */
/** Why a WhatsApp message would not go out, by the code the API sends beside the English sentence. */
const WHATSAPP_REASON: Record<string, [string, string]> = {
  disabled: ["WhatsApp alerts are off.", "تنبيهات واتساب متوقفة."],
  no_recipients: ["Add at least one WhatsApp number.", "أضف رقماً واحداً على الأقل."],
  missing_template: [
    "Fill in the phone number id and the template name.",
    "املأ معرّف رقم الهاتف واسم القالب.",
  ],
  missing_token: [
    "Set FC_WHATSAPP_TOKEN on the console host: the Cloud API token is not stored in the database.",
    "اضبط FC_WHATSAPP_TOKEN على خادم اللوحة: رمز Cloud API لا يُخزَّن في قاعدة البيانات.",
  ],
  missing_gateway: ["Enter the gateway address.", "أدخل عنوان البوابة."],
};

function WhatsAppPanel() {
  const { t } = useLang();
  const [data, setData] = useState<any>(null);
  const [form, setForm] = useState<any>(WHATSAPP_DEFAULTS);
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const result = await api("/whatsapp");
      setData(result);
      setForm({
        enabled: result.settings.enabled,
        provider: result.settings.provider,
        numbers_text: (result.settings.recipients || []).join("\n"),
        phone_number_id: result.settings.phone_number_id,
        template_name: result.settings.template_name,
        template_language: result.settings.template_language,
        api_version: result.settings.api_version,
        gateway_url: result.settings.gateway_url,
        notify_burst: result.settings.notify_burst,
        notify_signals: result.settings.notify_signals,
      });
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function save() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api("/whatsapp", {
        method: "POST",
        body: JSON.stringify({
          enabled: form.enabled,
          provider: form.provider,
          recipients: String(form.numbers_text)
            .split("\n")
            .map((line: string) => line.trim())
            .filter(Boolean),
          phone_number_id: form.phone_number_id,
          template_name: form.template_name,
          template_language: form.template_language,
          api_version: form.api_version,
          gateway_url: form.gateway_url,
          notify_burst: form.notify_burst,
          notify_signals: form.notify_signals,
        }),
      });
      setData((current: any) => ({
        ...current,
        settings: result.settings,
        ready: result.ready,
      }));
      setNotice(t("WhatsApp settings saved.", "تم حفظ إعدادات واتساب."));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function test() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api("/whatsapp/test", { method: "POST", body: "{}" });
      setNotice(
        t(
          `Test message sent to ${result.sent} number(s) through the ${result.provider === "cloud_api" ? "Cloud API" : "gateway"}.`,
          `أُرسلت رسالة تجريبية إلى ${result.sent} رقماً عبر ${result.provider === "cloud_api" ? "Cloud API" : "البوابة"}.`,
        ),
      );
      setData((current: any) => ({ ...current, recent: result.recent }));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const canEdit = Boolean(data?.can_edit);
  const recent = data?.recent || [];
  const ready = data?.ready;
  const gateway = form.provider === "gateway";
  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("WhatsApp alerts")}</h2>
          <p>
            {t("The burst and signal alerts, sent to a phone as well as to email. Off until you choose a provider and turn it on. Email alerts keep working either way.")}
          </p>
        </div>
        <Send size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {notice}
        </div>
      )}
      <form
        className="settings-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(form.enabled)}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
          />
          <span>{t("Send WhatsApp alerts")}</span>
        </label>
        <label>
          <span>{t("Provider")}</span>
          <select
            value={form.provider}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, provider: e.target.value })}
          >
            <option value="cloud_api">{t("WhatsApp Cloud API (Meta, official)")}</option>
            <option value="gateway">{t("Self-hosted gateway (HTTP, unofficial)")}</option>
          </select>
        </label>
        <label>
          <span>{t("Numbers, one per line, country code first")}</span>
          <textarea
            rows={3}
            placeholder="201234567890"
            value={form.numbers_text}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, numbers_text: e.target.value })}
          />
        </label>
        {gateway ? (
          <label>
            <span>{t("Gateway address")}</span>
            <input
              type="text"
              placeholder={t("http://10.0.0.20:3000/send")}
              value={form.gateway_url}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, gateway_url: e.target.value })}
            />
          </label>
        ) : (
          <>
            <label>
              <span>{t("Phone number id (Meta dashboard)")}</span>
              <input
                type="text"
                value={form.phone_number_id}
                disabled={!canEdit}
                onChange={(e) => setForm({ ...form, phone_number_id: e.target.value })}
              />
            </label>
            <div className="inline-row">
              <label>
                <span>{t("Template name")}</span>
                <input
                  type="text"
                  value={form.template_name}
                  disabled={!canEdit}
                  onChange={(e) => setForm({ ...form, template_name: e.target.value })}
                />
              </label>
              <label>
                <span>{t("Template language")}</span>
                <input
                  type="text"
                  value={form.template_language}
                  disabled={!canEdit}
                  onChange={(e) => setForm({ ...form, template_language: e.target.value })}
                />
              </label>
              <label>
                <span>{t("API version")}</span>
                <input
                  type="text"
                  value={form.api_version}
                  disabled={!canEdit}
                  onChange={(e) => setForm({ ...form, api_version: e.target.value })}
                />
              </label>
            </div>
          </>
        )}
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(form.notify_burst)}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, notify_burst: e.target.checked })}
          />
          <span>{t("Send burst alerts (possible ransomware on a file server)")}</span>
        </label>
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(form.notify_signals)}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, notify_signals: e.target.checked })}
          />
          <span>
            {t("Send the signals that stand alone: shadow copies deleted, a known ransomware extension, a decoy file opened")}
          </span>
        </label>
        {canEdit && (
          <div className="inline-row">
            <button className="btn" disabled={busy}>
              <Save size={15} />
              {t("Save WhatsApp settings")}
            </button>
            <button
              className="btn secondary"
              type="button"
              disabled={busy}
              onClick={() => void test()}
            >
              <Send size={15} />
              {t("Send a test message")}
            </button>
            <button className="btn secondary" type="button" disabled={busy} onClick={load}>
              <RefreshCw size={15} />
              {t("Reload")}
            </button>
          </div>
        )}
        {ready && (
          <p className={ready.ok ? "text-muted" : "form-error"} style={{ marginTop: 4 }}>
            {ready.ok
              ? t(
                  "Ready: a message would go out with these settings.",
                  "جاهز: ستخرج رسالة بهذه الإعدادات.",
                )
              : t(
                  WHATSAPP_REASON[ready.reason_code]?.[0] || `Not sending yet: ${ready.reason}`,
                  WHATSAPP_REASON[ready.reason_code]?.[1] || `لا إرسال بعد: ${ready.reason}`,
                )}
          </p>
        )}
        <p className="text-muted">
          {gateway
            ? t(
                "A self-hosted gateway is an unofficial WhatsApp connection: it needs no template approval and costs nothing per message, but WhatsApp can ban the number it runs on without warning. Use a spare number, never the hospital's main line. The gateway must accept a JSON POST of {to, message} and may ask for a bearer token.",
                "البوابة المستضافة ذاتياً اتصال واتساب غير رسمي: لا تحتاج موافقة قالب ولا تكلّف شيئاً لكل رسالة، لكن واتساب قد يحجب الرقم الذي تعمل عليه دون إنذار. استخدم رقماً احتياطياً، لا الخط الرئيسي للمستشفى. ويجب أن تقبل البوابة طلب JSON يحمل to و message، وقد تطلب رمز حامل.",
              )
            : t(
                "The Cloud API needs a Meta business account, an approved utility template with three body parameters (what happened, server, console link), and FC_WHATSAPP_TOKEN set on the console host. Meta charges per 24-hour conversation.",
                "يحتاج Cloud API حساب أعمال على Meta، وقالباً معتمداً بثلاثة معاملات (ما حدث، الخادم، رابط اللوحة)، وضبط FC_WHATSAPP_TOKEN على خادم اللوحة. وتحتسب Meta على كل محادثة خلال ٢٤ ساعة.",
              )}{" "}
          {data?.settings?.provider === "gateway"
            ? data?.settings?.gateway_token_set
              ? t("A gateway token is set.", "رمز البوابة مضبوط.")
              : t(
                  "No gateway token is set (FC_WHATSAPP_GATEWAY_TOKEN); the request goes out unauthenticated.",
                  "لا يوجد رمز بوابة (FC_WHATSAPP_GATEWAY_TOKEN)؛ يخرج الطلب دون مصادقة.",
                )
            : data?.settings?.token_set
              ? t("The Cloud API token is set.", "رمز Cloud API مضبوط.")
              : t("No Cloud API token is set (FC_WHATSAPP_TOKEN).", "لا يوجد رمز Cloud API (FC_WHATSAPP_TOKEN).")}
        </p>
      </form>
      {recent.length > 0 && (
        <div className="table-scroll" style={{ marginTop: 16 }}>
          <table>
            <thead>
              <tr>
                <th>{t("TIME")}</th>
                <th>{t("WHAT")}</th>
                <th>{t("SERVER")}</th>
                <th>{t("TO")}</th>
                <th>{t("STATE")}</th>
                <th>{t("DETAIL")}</th>
              </tr>
            </thead>
            <tbody>
              {recent.map((row: Row) => (
                <tr key={row.id}>
                  <td className="text-muted nowrap">{clock(row.ts)}</td>
                  <td>{row.kind}</td>
                  <td>{row.device || "—"}</td>
                  <td className="nowrap">+{row.recipient}</td>
                  <td>
                    <span className={`badge ${row.state === "sent" ? "green" : "rose"}`}>
                      {row.state}
                    </span>
                  </td>
                  <td className="text-muted">{row.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

const AFTERHOURS_DEFAULTS = {
  enabled: true,
  work_start_hour: 8,
  work_end_hour: 19,
  timezone: "Africa/Cairo",
  weekend_days: [4, 5],
  weekend_all_day: true,
  min_files: 5,
  cooldown_minutes: 120,
  attendance_grace_minutes: 15,
  allow_accounts_text: "",
  allow_machines_text: "",
  overrides: [] as Row[],
};

const DAY_LABELS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

/** The same seven days in Arabic, so the chip row is not the only Latin text on the page. */
const DAY_ARABIC: Record<string, string> = {
  Mon: "الاثنين",
  Tue: "الثلاثاء",
  Wed: "الأربعاء",
  Thu: "الخميس",
  Fri: "الجمعة",
  Sat: "السبت",
  Sun: "الأحد",
  Monday: "الاثنين",
  Tuesday: "الثلاثاء",
  Wednesday: "الأربعاء",
  Thursday: "الخميس",
  Friday: "الجمعة",
  Saturday: "السبت",
  Sunday: "الأحد",
};

/** Access while the hospital is closed: quiet when it is a night shift, loud when it is not. */
function AfterHoursPanel() {
  const { t } = useLang();
  const [data, setData] = useState<any>(null);
  const [form, setForm] = useState<any>(AFTERHOURS_DEFAULTS);
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const result = await api("/afterhours");
      setData(result);
      setForm({
        enabled: result.settings.enabled,
        work_start_hour: result.settings.work_start_hour,
        work_end_hour: result.settings.work_end_hour,
        timezone: result.settings.timezone,
        weekend_days: result.settings.weekend_days,
        weekend_all_day: result.settings.weekend_all_day,
        min_files: result.settings.min_files,
        cooldown_minutes: result.settings.cooldown_minutes,
        attendance_grace_minutes: result.settings.attendance_grace_minutes ?? 15,
        allow_accounts_text: (result.settings.allow_accounts || []).join("\n"),
        allow_machines_text: (result.settings.allow_machines || []).join("\n"),
        overrides: (result.settings.overrides || []).map((row: Row) => ({
          account: row.account,
          work_start_hour: row.work_start_hour,
          work_end_hour: row.work_end_hour,
          days_text: (row.weekend_days || []).join(","),
          note: row.note || "",
        })),
      });
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  function toggleDay(day: number) {
    const days = new Set<number>(form.weekend_days || []);
    if (days.has(day)) days.delete(day);
    else days.add(day);
    setForm({ ...form, weekend_days: [...days].sort((a, b) => a - b) });
  }

  async function save() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api("/afterhours", {
        method: "POST",
        body: JSON.stringify({
          enabled: form.enabled,
          work_start_hour: Number(form.work_start_hour),
          work_end_hour: Number(form.work_end_hour),
          timezone: form.timezone,
          weekend_days: form.weekend_days,
          weekend_all_day: form.weekend_all_day,
          min_files: Number(form.min_files),
          cooldown_minutes: Number(form.cooldown_minutes),
          attendance_grace_minutes: Number(form.attendance_grace_minutes),
          allow_accounts: String(form.allow_accounts_text)
            .split("\n")
            .map((line: string) => line.trim())
            .filter(Boolean),
          allow_machines: String(form.allow_machines_text)
            .split("\n")
            .map((line: string) => line.trim())
            .filter(Boolean),
          overrides: (form.overrides || [])
            .filter((row: Row) => String(row.account || "").trim())
            .map((row: Row) => ({
              account: String(row.account).trim(),
              work_start_hour: Number(row.work_start_hour),
              work_end_hour: Number(row.work_end_hour),
              weekend_days: String(row.days_text || "")
                .split(",")
                .map((day: string) => Number(day.trim()))
                .filter((day: number) => Number.isInteger(day) && day >= 0 && day <= 6),
              note: row.note || "",
            })),
        }),
      });
      setData((current: any) => ({ ...current, settings: result.settings }));
      setNotice(t("After-hours settings saved.", "تم حفظ إعدادات ما بعد ساعات العمل."));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const canEdit = Boolean(data?.can_edit);
  const recent = data?.recent || [];
  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("After-hours access")}</h2>
          <p>
            {t("Work outside the hospital's hours, by account and server. A burst is loud; an account reading two hundred patient files at 3 AM is quiet, and this is where it shows.")}
          </p>
        </div>
        <CalendarClock size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {notice}
        </div>
      )}
      <form
        className="settings-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(form.enabled)}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
          />
          <span>{t("Report access outside working hours")}</span>
        </label>
        <div className="inline-row">
          <label>
            <span>{t("Working day starts (hour, 0-23)")}</span>
            <input
              type="number"
              min={0}
              max={23}
              value={form.work_start_hour}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, work_start_hour: e.target.value })}
            />
          </label>
          <label>
            <span>{t("Ends")}</span>
            <input
              type="number"
              min={0}
              max={23}
              value={form.work_end_hour}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, work_end_hour: e.target.value })}
            />
          </label>
          <label>
            <span>{t("Time zone")}</span>
            <input
              type="text"
              value={form.timezone}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, timezone: e.target.value })}
            />
          </label>
        </div>
        <label>
          <span>{t("Weekend days")}</span>
          <div className="inline-row">
            {DAY_LABELS.map((name, index) => (
              <label key={name} className="inline-check">
                <input
                  type="checkbox"
                  checked={(form.weekend_days || []).includes(index)}
                  disabled={!canEdit}
                  onChange={() => toggleDay(index)}
                />
                <span>{t(name, DAY_ARABIC[name])}</span>
              </label>
            ))}
          </div>
        </label>
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(form.weekend_all_day)}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, weekend_all_day: e.target.checked })}
          />
          <span>{t("All weekend access counts, not only outside the hours above")}</span>
        </label>
        <div className="inline-row">
          <label>
            <span>{t("Files before it reports")}</span>
            <input
              type="number"
              min={1}
              value={form.min_files}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, min_files: e.target.value })}
            />
          </label>
          <label>
            <span>{t("Repeat at most every (minutes)")}</span>
            <input
              type="number"
              min={15}
              value={form.cooldown_minutes}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, cooldown_minutes: e.target.value })}
            />
          </label>
          <label>
            <span>{t("Grace around clocked hours (minutes)")}</span>
            <input
              type="number"
              min={0}
              max={180}
              value={form.attendance_grace_minutes}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, attendance_grace_minutes: e.target.value })}
            />
          </label>
        </div>
        <p className="text-muted">
          {t("When the attendance feed has a clock-in and a clock-out for the day, those hours decide instead of the hours above. The grace period is how far before the clock-in and after the clock-out still counts as at work: it absorbs a person clocking in a few minutes late, or staying to finish a handover.")}
        </p>
        <div>
          <span className="field-label">{t("Per-person shifts (each one replaces the hours above)")}</span>
          <div className="table-scroll" style={{ marginTop: 8 }}>
            <table>
              <thead>
                <tr>
                  <th>{t("ACCOUNT")}</th>
                  <th>{t("FROM")}</th>
                  <th>{t("TO")}</th>
                  <th>{t("WEEKEND DAYS")}</th>
                  <th>{t("NOTE")}</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {(form.overrides || []).map((row: Row, index: number) => (
                  <tr key={index}>
                    <td>
                      <input
                        type="text"
                        placeholder={t("NILEHOPE\\mona")}
                        value={row.account}
                        disabled={!canEdit}
                        onChange={(e) => {
                          const rows = [...(form.overrides || [])];
                          rows[index] = { ...rows[index], account: e.target.value };
                          setForm({ ...form, overrides: rows });
                        }}
                      />
                    </td>
                    <td>
                      <input
                        type="number"
                        min={0}
                        max={23}
                        value={row.work_start_hour}
                        disabled={!canEdit}
                        onChange={(e) => {
                          const rows = [...(form.overrides || [])];
                          rows[index] = { ...rows[index], work_start_hour: e.target.value };
                          setForm({ ...form, overrides: rows });
                        }}
                      />
                    </td>
                    <td>
                      <input
                        type="number"
                        min={0}
                        max={23}
                        value={row.work_end_hour}
                        disabled={!canEdit}
                        onChange={(e) => {
                          const rows = [...(form.overrides || [])];
                          rows[index] = { ...rows[index], work_end_hour: e.target.value };
                          setForm({ ...form, overrides: rows });
                        }}
                      />
                    </td>
                    <td>
                      <input
                        type="text"
                        placeholder="4,5"
                        value={row.days_text}
                        disabled={!canEdit}
                        onChange={(e) => {
                          const rows = [...(form.overrides || [])];
                          rows[index] = { ...rows[index], days_text: e.target.value };
                          setForm({ ...form, overrides: rows });
                        }}
                      />
                    </td>
                    <td>
                      <input
                        type="text"
                        placeholder={t("night shift")}
                        value={row.note}
                        disabled={!canEdit}
                        onChange={(e) => {
                          const rows = [...(form.overrides || [])];
                          rows[index] = { ...rows[index], note: e.target.value };
                          setForm({ ...form, overrides: rows });
                        }}
                      />
                    </td>
                    <td>
                      {canEdit && (
                        <button
                          className="btn secondary"
                          type="button"
                          onClick={() =>
                            setForm({
                              ...form,
                              overrides: (form.overrides || []).filter(
                                (_: Row, at: number) => at !== index,
                              ),
                            })
                          }
                        >
                          <X size={14} />
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {canEdit && (
            <button
              className="btn secondary"
              type="button"
              style={{ marginTop: 8 }}
              onClick={() =>
                setForm({
                  ...form,
                  overrides: [
                    ...(form.overrides || []),
                    {
                      account: "",
                      work_start_hour: 19,
                      work_end_hour: 7,
                      days_text: (form.weekend_days || []).join(","),
                      note: "",
                    },
                  ],
                })
              }
            >
              <Plus size={14} />
              {t("Add a shift")}
            </button>
          )}
        </div>
        <label>
          <span>{t("Accounts that are expected at night, one per line (backup jobs, night shift)")}</span>
          <textarea
            rows={3}
            placeholder={t("NILEHOPE\\svc-veeam")}
            value={form.allow_accounts_text}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, allow_accounts_text: e.target.value })}
          />
        </label>
        <label>
          <span>{t("Machines where night work is normal, one per line")}</span>
          <textarea
            rows={2}
            placeholder={t("HOSP-BACKUP01")}
            value={form.allow_machines_text}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, allow_machines_text: e.target.value })}
          />
        </label>
        {canEdit && (
          <div className="inline-row">
            <button className="btn" disabled={busy}>
              <Save size={15} />
              {t("Save after-hours settings")}
            </button>
            <button className="btn secondary" type="button" disabled={busy} onClick={load}>
              <RefreshCw size={15} />
              {t("Reload")}
            </button>
          </div>
        )}
        <p className="text-muted">
          {t("Times are read in the hospital's time zone, not the server's. Night shifts, month-end close and IT maintenance all look like this: the alert names the account, the server and the folder, and the decision stays with you.")}
        </p>
      </form>
      {recent.length > 0 && (
        <div className="table-scroll" style={{ marginTop: 16 }}>
          <table>
            <thead>
              <tr>
                <th>{t("WHEN")}</th>
                <th>{t("SERVER")}</th>
                <th>{t("WHAT WAS SEEN")}</th>
                <th>{t("NOTIFIED")}</th>
              </tr>
            </thead>
            <tbody>
              {recent.map((row: Row) => (
                <tr key={row.id}>
                  <td className="text-muted nowrap">{clock(row.ts)}</td>
                  <td>{row.device}</td>
                  <td>{row.detail}</td>
                  <td className="text-muted">{row.notified}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

const REMOVABLE_DEFAULTS = {
  enabled: true,
  alert_on_connect: true,
  min_files: 5,
  window_minutes: 10,
  cooldown_minutes: 60,
  allow_devices_text: "",
  allow_accounts_text: "",
};

/** Removable drives: the shortest way out of a hospital with a patient list. */
function RemovablePanel() {
  const { t } = useLang();
  const [data, setData] = useState<any>(null);
  const [form, setForm] = useState<any>(REMOVABLE_DEFAULTS);
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const result = await api("/removable");
      setData(result);
      setForm({
        enabled: result.settings.enabled,
        alert_on_connect: result.settings.alert_on_connect,
        min_files: result.settings.min_files,
        window_minutes: result.settings.window_minutes,
        cooldown_minutes: result.settings.cooldown_minutes,
        allow_devices_text: (result.settings.allow_devices || []).join("\n"),
        allow_accounts_text: (result.settings.allow_accounts || []).join("\n"),
      });
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function save() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api("/removable", {
        method: "POST",
        body: JSON.stringify({
          enabled: form.enabled,
          alert_on_connect: form.alert_on_connect,
          min_files: Number(form.min_files),
          window_minutes: Number(form.window_minutes),
          cooldown_minutes: Number(form.cooldown_minutes),
          allow_devices: String(form.allow_devices_text)
            .split("\n")
            .map((line: string) => line.trim())
            .filter(Boolean),
          allow_accounts: String(form.allow_accounts_text)
            .split("\n")
            .map((line: string) => line.trim())
            .filter(Boolean),
        }),
      });
      setData((current: any) => ({ ...current, settings: result.settings }));
      setNotice(t("Removable-media settings saved.", "تم حفظ إعدادات الوسائط القابلة للنقل."));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const canEdit = Boolean(data?.can_edit);
  const recent = data?.recent || [];
  const devices = data?.devices || [];
  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("Removable drives")}</h2>
          <p>
            {t("A stick plugged into a file server, and files landing on it. The agent reports the drive the moment it appears; the console counts what is copied to it.")}
          </p>
        </div>
        <HardDrive size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {notice}
        </div>
      )}
      <form
        className="settings-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(form.enabled)}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
          />
          <span>{t("Watch removable drives")}</span>
        </label>
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(form.alert_on_connect)}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, alert_on_connect: e.target.checked })}
          />
          <span>{t("Report a drive the moment it is plugged in")}</span>
        </label>
        <div className="inline-row">
          <label>
            <span>{t("Files before a copy is reported")}</span>
            <input
              type="number"
              min={1}
              value={form.min_files}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, min_files: e.target.value })}
            />
          </label>
          <label>
            <span>{t("Counted over (minutes)")}</span>
            <input
              type="number"
              min={1}
              value={form.window_minutes}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, window_minutes: e.target.value })}
            />
          </label>
          <label>
            <span>{t("Repeat at most every (minutes)")}</span>
            <input
              type="number"
              min={15}
              value={form.cooldown_minutes}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, cooldown_minutes: e.target.value })}
            />
          </label>
        </div>
        <label>
          <span>{t("Expected drives, one per line (label, serial or letter)")}</span>
          <textarea
            rows={2}
            placeholder={t("IT-BACKUP E:")}
            value={form.allow_devices_text}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, allow_devices_text: e.target.value })}
          />
        </label>
        <label>
          <span>{t("Accounts allowed to copy to a drive, one per line")}</span>
          <textarea
            rows={2}
            placeholder={t("NILEHOPE\\svc-veeam")}
            value={form.allow_accounts_text}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, allow_accounts_text: e.target.value })}
          />
        </label>
        {canEdit && (
          <div className="inline-row">
            <button className="btn" disabled={busy}>
              <Save size={15} />
              {t("Save removable-media settings")}
            </button>
            <button className="btn secondary" type="button" disabled={busy} onClick={load}>
              <RefreshCw size={15} />
              {t("Reload")}
            </button>
          </div>
        )}
        <p className="text-muted">
          {t("Plugging a drive in is reported by the agent within ten seconds. Counting what is copied needs the drive inside the agent's watched paths; without that, the connection is still reported and the copy is not.")}
        </p>
      </form>
      {devices.length > 0 && (
        <div className="table-scroll" style={{ marginTop: 16 }}>
          <table>
            <thead>
              <tr>
                <th>{t("SERVER")}</th>
                <th>{t("DRIVE")}</th>
                <th>{t("LABEL")}</th>
                <th>{t("SERIAL")}</th>
                <th>{t("FIRST SEEN")}</th>
                <th>{t("LAST SEEN")}</th>
              </tr>
            </thead>
            <tbody>
              {devices.map((row: Row) => (
                <tr key={row.id}>
                  <td>{row.device}</td>
                  <td>{row.volume}</td>
                  <td>{row.label || "—"}</td>
                  <td className="text-muted">{row.serial || "—"}</td>
                  <td className="text-muted nowrap">{clock(row.first_seen)}</td>
                  <td className="text-muted nowrap">{clock(row.last_seen)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {recent.length > 0 && (
        <div className="table-scroll" style={{ marginTop: 12 }}>
          <table>
            <thead>
              <tr>
                <th>{t("WHEN")}</th>
                <th>{t("SERVER")}</th>
                <th>{t("WHAT WAS SEEN")}</th>
                <th>{t("NOTIFIED")}</th>
              </tr>
            </thead>
            <tbody>
              {recent.map((row: Row) => (
                <tr key={row.id}>
                  <td className="text-muted nowrap">{clock(row.ts)}</td>
                  <td>{row.device}</td>
                  <td>{row.detail}</td>
                  <td className="text-muted">{row.notified}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

const SENSITIVE_DEFAULTS = {
  enabled: true,
  patterns_text: "",
  min_files: 10,
  window_minutes: 10,
  cooldown_minutes: 60,
  allow_accounts_text: "",
};

/** Sensitive file names: names, never contents. */
function SensitivePanel() {
  const { t } = useLang();
  const [data, setData] = useState<any>(null);
  const [form, setForm] = useState<any>(SENSITIVE_DEFAULTS);
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const result = await api("/sensitive");
      setData(result);
      setForm({
        enabled: result.settings.enabled,
        patterns_text: (result.settings.patterns || []).join("\n"),
        min_files: result.settings.min_files,
        window_minutes: result.settings.window_minutes,
        cooldown_minutes: result.settings.cooldown_minutes,
        allow_accounts_text: (result.settings.allow_accounts || []).join("\n"),
      });
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function save() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api("/sensitive", {
        method: "POST",
        body: JSON.stringify({
          enabled: form.enabled,
          patterns: String(form.patterns_text)
            .split("\n")
            .map((line: string) => line.trim())
            .filter(Boolean),
          min_files: Number(form.min_files),
          window_minutes: Number(form.window_minutes),
          cooldown_minutes: Number(form.cooldown_minutes),
          allow_accounts: String(form.allow_accounts_text)
            .split("\n")
            .map((line: string) => line.trim())
            .filter(Boolean),
        }),
      });
      setData((current: any) => ({ ...current, settings: result.settings }));
      setNotice(t("Sensitive-file settings saved.", "تم حفظ إعدادات الملفات الحساسة."));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const canEdit = Boolean(data?.can_edit);
  const recent = data?.recent || [];
  const top = data?.top_patterns || [];
  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("Sensitive file names")}</h2>
          <p>
            {t("Patient lists, payroll, passports, lab results: the files a hospital cannot afford to lose quietly. Names only, never contents.")}
          </p>
        </div>
        <ShieldAlert size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {notice}
        </div>
      )}
      <form
        className="settings-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(form.enabled)}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
          />
          <span>{t("Watch file names for sensitive patterns")}</span>
        </label>
        <label>
          <span>{t("Patterns, one per line (a name fragment, or re: for a regular expression)")}</span>
          <textarea
            rows={6}
            value={form.patterns_text}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, patterns_text: e.target.value })}
          />
        </label>
        <div className="inline-row">
          <label>
            <span>{t("Files before it reports")}</span>
            <input
              type="number"
              min={1}
              value={form.min_files}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, min_files: e.target.value })}
            />
          </label>
          <label>
            <span>{t("Counted over (minutes)")}</span>
            <input
              type="number"
              min={1}
              value={form.window_minutes}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, window_minutes: e.target.value })}
            />
          </label>
          <label>
            <span>{t("Repeat at most every (minutes)")}</span>
            <input
              type="number"
              min={15}
              value={form.cooldown_minutes}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, cooldown_minutes: e.target.value })}
            />
          </label>
        </div>
        <label>
          <span>{t("Accounts that work with these files all day, one per line")}</span>
          <textarea
            rows={2}
            placeholder={t("NILEHOPE\\hr.team")}
            value={form.allow_accounts_text}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, allow_accounts_text: e.target.value })}
          />
        </label>
        {canEdit && (
          <div className="inline-row">
            <button className="btn" disabled={busy}>
              <Save size={15} />
              {t("Save sensitive-file settings")}
            </button>
            <button className="btn secondary" type="button" disabled={busy} onClick={load}>
              <RefreshCw size={15} />
              {t("Reload")}
            </button>
          </div>
        )}
        <p className="text-muted">
          {t("Only the file name is read, never the file. One account reading ten patient files in ten minutes can be a ward round or a copy being taken; the account and the folder tell you which.")}
        </p>
      </form>
      {top.length > 0 && (
        <div className="inline-row" style={{ marginTop: 12 }}>
          {top.map((row: Row) => (
            <span key={row.pattern} className="badge muted">
              {row.pattern}: {row.files} {t("in 7 days")}
            </span>
          ))}
        </div>
      )}
      {recent.length > 0 && (
        <div className="table-scroll" style={{ marginTop: 12 }}>
          <table>
            <thead>
              <tr>
                <th>{t("WHEN")}</th>
                <th>{t("SERVER")}</th>
                <th>{t("WHAT WAS SEEN")}</th>
                <th>{t("NOTIFIED")}</th>
              </tr>
            </thead>
            <tbody>
              {recent.map((row: Row) => (
                <tr key={row.id}>
                  <td className="text-muted nowrap">{clock(row.ts)}</td>
                  <td>{row.device}</td>
                  <td>{row.detail}</td>
                  <td className="text-muted">{row.notified}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

/** The weekly note to hospital management: plain words, counts only. */
function ManagementPanel() {
  const { t } = useLang();
  const [data, setData] = useState<any>(null);
  const [form, setForm] = useState<any>({
    enabled: false,
    weekday: 0,
    hour: 8,
    recipients_text: "",
  });
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const result = await api("/management");
      setData(result);
      setForm({
        enabled: result.settings.enabled,
        weekday: result.settings.weekday,
        hour: result.settings.hour,
        recipients_text: (result.settings.recipients || []).join("\n"),
      });
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function save() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api("/management", {
        method: "POST",
        body: JSON.stringify({
          enabled: form.enabled,
          weekday: Number(form.weekday),
          hour: Number(form.hour),
          recipients: String(form.recipients_text)
            .split("\n")
            .map((line: string) => line.trim())
            .filter(Boolean),
        }),
      });
      setNotice(t("Management summary settings saved.", "تم حفظ إعدادات ملخص الإدارة."));
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function sendNow() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api("/management/send", { method: "POST", body: JSON.stringify({}) });
      setNotice(t("The summary was sent to the management recipients.", "أُرسل الملخص إلى مستلمي الإدارة."));
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const canEdit = Boolean(data?.can_edit);
  const days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("Management summary")}</h2>
          <p>
            {t("One plain-language page a week for the hospital's directors: how many records were protected, what was brought back, what IT handled, and whether anything is waiting. Counts only - it names no patient, no file and no account, and it goes to its own list, not the IT alert list.")}
          </p>
        </div>
        <Mail size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {notice}
        </div>
      )}
      <form
        className="settings-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(form.enabled)}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
          />
          <span>{t("Send the management summary every week")}</span>
        </label>
        <div className="inline-row">
          <label>
            <span>{t("Day")}</span>
            <select
              value={form.weekday}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, weekday: e.target.value })}
            >
              {days.map((day, index) => (
                <option key={day} value={index}>
                  {t(day, DAY_ARABIC[day])}
                </option>
              ))}
            </select>
          </label>
          <label>
            <span>{t("Hour (server time, 0-23)")}</span>
            <input
              type="number"
              min={0}
              max={23}
              value={form.hour}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, hour: e.target.value })}
            />
          </label>
        </div>
        <label>
          <span>{t("Recipients, one email address per line")}</span>
          <textarea
            rows={3}
            placeholder={t("medical.director@hospital.example")}
            value={form.recipients_text}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, recipients_text: e.target.value })}
          />
        </label>
        {canEdit && (
          <div className="inline-row">
            <button className="btn" disabled={busy}>
              <Save size={15} />
              {t("Save management summary settings")}
            </button>
            <button className="btn secondary" type="button" disabled={busy} onClick={sendNow}>
              <Send size={15} />
              {t("Send it now")}
            </button>
            <button className="btn secondary" type="button" disabled={busy} onClick={load}>
              <RefreshCw size={15} />
              {t("Reload")}
            </button>
          </div>
        )}
      </form>
      {data?.body && (
        <div style={{ marginTop: 12 }}>
          <h3 style={{ marginBottom: 6 }}>{t("What the next note will say")}</h3>
          <pre className="report-preview">{data.body}</pre>
        </div>
      )}
    </section>
  );
}

/** Two-factor authentication: your own code, and the rollout across accounts. */
function TwoFactorPanel({ session }: { session: any }) {
  const { t } = useLang();
  const [data, setData] = useState<any>(null);
  const [enrol, setEnrol] = useState<any>(null);
  const [code, setCode] = useState("");
  const [codes, setCodes] = useState<string[]>([]);
  const [rollout, setRollout] = useState<any>({ enabled: false, enforce_after_days: 0 });
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const result = await api("/2fa");
      setData(result);
      setRollout(result.rollout);
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function start() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      setEnrol(await api("/2fa/start", { method: "POST", body: JSON.stringify({}) }));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function confirm() {
    setBusy(true);
    setError("");
    try {
      const result = await api("/2fa/confirm", {
        method: "POST",
        body: JSON.stringify({ code }),
      });
      setCodes(result.recovery_codes || []);
      setEnrol(null);
      setCode("");
      setNotice(t("Two-factor authentication is on for this account. Store the recovery codes now.", "التحقق بخطوتين مُفعَّل لهذا الحساب. احفظ رموز الاستعادة الآن."));
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function disable() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api("/2fa/disable", { method: "POST", body: JSON.stringify({}) });
      setCodes([]);
      setNotice(t("Two-factor authentication is off for this account.", "التحقق بخطوتين متوقف لهذا الحساب."));
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function saveRollout() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api("/2fa/settings", {
        method: "POST",
        body: JSON.stringify({
          enabled: rollout.enabled,
          enforce_after_days: Number(rollout.enforce_after_days),
        }),
      });
      setNotice(t("Two-factor rollout saved.", "تم حفظ تعميم التحقق بخطوتين."));
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const mine = data?.mine;
  const accounts = data?.accounts || [];
  const isAdmin = session?.role === "admin";
  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("Two-factor authentication")}</h2>
          <p>
            {t("A six-digit code from an authenticator app, on top of the password, for the accounts that can approve deletions and cut sessions. It ships off: no account is asked for a code until the rollout is switched on and that account has confirmed its own enrolment.")}
          </p>
        </div>
        <KeyRound size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {notice}
        </div>
      )}
      <div className="inline-row" style={{ marginTop: 8 }}>
        <span className="badge muted">
          {mine?.confirmed ? t("on for this account") : t("not set up for this account")}
        </span>
        {mine?.confirmed && (
          <span className="badge muted">{mine.recovery_codes_left} {t("recovery codes left")}</span>
        )}
      </div>
      {!mine?.confirmed && !enrol && (
        <div className="inline-row" style={{ marginTop: 10 }}>
          <button className="btn" type="button" disabled={busy} onClick={start}>
            <KeyRound size={15} />
            {t("Set up two-factor for my account")}
          </button>
        </div>
      )}
      {enrol && (
        <div className="settings-form" style={{ marginTop: 12 }}>
          <p className="text-muted">
            {t("Add this key to your authenticator app, then enter the code it shows. The key is shown once; if it is lost before the code is confirmed, start again.")}
          </p>
          <label>
            <span>{t("Key for the authenticator app")}</span>
            <input type="text" readOnly value={enrol.secret} onFocus={(e) => e.target.select()} />
          </label>
          <label>
            <span>{t("Or the full link, for a phone that scans it")}</span>
            <input type="text" readOnly value={enrol.uri} onFocus={(e) => e.target.select()} />
          </label>
          <div className="inline-row">
            <label>
              <span>{t("Code from the app")}</span>
              <input
                type="text"
                inputMode="numeric"
                value={code}
                onChange={(e) => setCode(e.target.value)}
                placeholder="123456"
              />
            </label>
            <button className="btn" type="button" disabled={busy || code.length < 6} onClick={confirm}>
              <Check size={15} />
              {t("Confirm and switch it on")}
            </button>
          </div>
        </div>
      )}
      {codes.length > 0 && (
        <div className="purge-notice" role="status" style={{ display: "block" }}>
          <strong>{t("Recovery codes, shown once:")}</strong>
          <div style={{ marginTop: 6, fontFamily: "monospace" }}>
            {codes.map((one) => (
              <div key={one}>{one}</div>
            ))}
          </div>
          <p className="text-muted" style={{ marginTop: 6 }}>
            {t("Each one works once, in place of a code from the app. Keep them somewhere that is not the phone.")}
          </p>
        </div>
      )}
      {mine?.confirmed && (
        <div className="inline-row" style={{ marginTop: 10 }}>
          <button className="btn secondary" type="button" disabled={busy} onClick={disable}>
            <X size={15} />
            {t("Turn it off for my account")}
          </button>
        </div>
      )}
      {isAdmin && (
        <>
          <div className="settings-form" style={{ marginTop: 16 }}>
            <label className="inline-check">
              <input
                type="checkbox"
                checked={Boolean(rollout.enabled)}
                onChange={(e) => setRollout({ ...rollout, enabled: e.target.checked })}
              />
              <span>{t("Ask enrolled accounts for a code at sign-in")}</span>
            </label>
            <label>
              <span>{t("Grace period for the remaining accounts (days, 0 means no deadline)")}</span>
              <input
                type="number"
                min={0}
                max={90}
                value={rollout.enforce_after_days}
                onChange={(e) => setRollout({ ...rollout, enforce_after_days: e.target.value })}
              />
            </label>
            <div className="inline-row">
              <button className="btn" type="button" disabled={busy} onClick={saveRollout}>
                <Save size={15} />
                {t("Save the rollout")}
              </button>
              <button className="btn secondary" type="button" disabled={busy} onClick={load}>
                <RefreshCw size={15} />
                {t("Reload")}
              </button>
            </div>
          </div>
          {accounts.length > 0 && (
            <div className="table-scroll" style={{ marginTop: 12 }}>
              <table>
                <thead>
                  <tr>
                    <th>{t("ACCOUNT")}</th>
                    <th>{t("ROLE")}</th>
                    <th>{t("SECOND FACTOR")}</th>
                    <th>{t("CONFIRMED")}</th>
                  </tr>
                </thead>
                <tbody>
                  {accounts.map((row: Row) => (
                    <tr key={row.id}>
                      <td>{row.username}</td>
                      <td className="text-muted">{row.role}</td>
                      <td>
                        <span className={`badge ${row.enrolled ? "" : "muted"}`}>
                          {row.enrolled ? "enrolled" : t("not set up")}
                        </span>
                      </td>
                      <td className="text-muted nowrap">{row.confirmed_at ? clock(row.confirmed_at) : "-"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </section>
  );
}

/** Per-account behavioural baseline: the fixed threshold's sharper companion. */
function BaselinePanel() {
  const { t } = useLang();
  const [data, setData] = useState<any>(null);
  const [form, setForm] = useState<any>({
    enabled: true,
    learning_days: 14,
    multiplier: 8,
    min_files: 200,
  });
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const result = await api("/baseline");
      setData(result);
      setForm({
        enabled: result.settings.enabled,
        learning_days: result.settings.learning_days,
        multiplier: result.settings.multiplier,
        min_files: result.settings.min_files,
      });
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function save() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api("/baseline", {
        method: "POST",
        body: JSON.stringify({
          enabled: form.enabled,
          learning_days: Number(form.learning_days),
          multiplier: Number(form.multiplier),
          min_files: Number(form.min_files),
        }),
      });
      setNotice(t("Baseline settings saved.", "تم حفظ إعدادات خط الأساس."));
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const canEdit = Boolean(data?.can_edit);
  const profiles = data?.profiles || [];
  const recent = data?.recent || [];
  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("Behavioural baseline per account")}</h2>
          <p>
            {t("What a normal day looks like for each account, learned from its own history, so a day that is far outside it raises its own alert. It sits beside the fixed burst threshold: the threshold asks how many files is too many for anyone, this asks how many is too many for this account.")}
          </p>
        </div>
        <UserCheck size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {notice}
        </div>
      )}
      <form
        className="settings-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(form.enabled)}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
          />
          <span>{t("Compare each account with its own normal day")}</span>
        </label>
        <div className="inline-row">
          <label>
            <span>{t("Learn from the last (days)")}</span>
            <input
              type="number"
              min={3}
              max={90}
              value={form.learning_days}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, learning_days: e.target.value })}
            />
          </label>
          <label>
            <span>{t("Alert at (times the usual day)")}</span>
            <input
              type="number"
              min={2}
              max={50}
              step={0.5}
              value={form.multiplier}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, multiplier: e.target.value })}
            />
          </label>
          <label>
            <span>{t("Never alert below (files in a day)")}</span>
            <input
              type="number"
              min={20}
              max={200000}
              value={form.min_files}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, min_files: e.target.value })}
            />
          </label>
        </div>
        {canEdit && (
          <div className="inline-row">
            <button className="btn" disabled={busy}>
              <Save size={15} />
              {t("Save baseline settings")}
            </button>
            <button className="btn secondary" type="button" disabled={busy} onClick={load}>
              <RefreshCw size={15} />
              {t("Reload")}
            </button>
          </div>
        )}
        <p className="text-muted">
          {t("Only finished days are learned, and an account with fewer than three learned days stays quiet instead of alerting on a history that is too short. The comparison uses the median, so one already-unusual day does not raise the bar for the next.")}
        </p>
      </form>
      {profiles.length > 0 && (
        <div className="table-scroll" style={{ marginTop: 12 }}>
          <table>
            <thead>
              <tr>
                <th>{t("ACCOUNT")}</th>
                <th>{t("TODAY")}</th>
                <th>{t("USUAL DAY")}</th>
                <th>{t("TIMES")}</th>
                <th>{t("LEARNED FROM")}</th>
              </tr>
            </thead>
            <tbody>
              {profiles.map((row: Row) => (
                <tr key={row.account}>
                  <td>{row.account}</td>
                  <td className="nowrap">{row.today}</td>
                  <td className="text-muted nowrap">{row.usual}</td>
                  <td className="nowrap">
                    <span className={`badge ${Number(row.times) >= Number(form.multiplier) ? "" : "muted"}`}>
                      {row.times}x
                    </span>
                  </td>
                  <td className="text-muted nowrap">{row.days} days</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {recent.length > 0 && (
        <div className="table-scroll" style={{ marginTop: 12 }}>
          <table>
            <thead>
              <tr>
                <th>{t("WHEN")}</th>
                <th>{t("WHAT WAS SEEN")}</th>
                <th>{t("NOTIFIED")}</th>
              </tr>
            </thead>
            <tbody>
              {recent.map((row: Row) => (
                <tr key={row.id}>
                  <td className="text-muted nowrap">{clock(row.ts)}</td>
                  <td>{row.detail}</td>
                  <td className="text-muted">{row.notified}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

/** Fire-drill mode: prove the alarm chain on decoy files, touching nothing real. */
function DrillPanel() {
  const { t } = useLang();
  const [data, setData] = useState<any>(null);
  const [form, setForm] = useState<any>({
    enabled: false,
    file_count: 500,
    account: "NILEHOPE\\fire-drill",
    device: "DRILL-DECOY-01",
    send_email: true,
  });
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const result = await api("/drill");
      setData(result);
      setForm({
        enabled: result.settings.enabled,
        file_count: result.settings.file_count,
        account: result.settings.account,
        device: result.settings.device,
        send_email: result.settings.send_email,
      });
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function save() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api("/drill", {
        method: "POST",
        body: JSON.stringify({ ...form, file_count: Number(form.file_count) }),
      });
      setNotice(t("Fire-drill settings saved.", "تم حفظ إعدادات التجربة."));
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function runNow() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api("/drill/run", { method: "POST", body: JSON.stringify({}) });
      setNotice(
        result.run.result === "pass"
          ? t(
              "Drill passed. The alert chain fired end to end on decoy files only.",
              "نجح الفحص: سلسلة التنبيه عملت من أولها إلى آخرها على ملفات الطُعم فقط.",
            )
          : t(
              "Drill did not pass. The step that failed is marked below.",
              "لم ينجح الفحص: الخطوة التي فشلت معلَّمة أدناه.",
            ),
      );
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const canEdit = Boolean(data?.can_edit);
  const last = data?.last_run;
  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("Fire-drill mode")}</h2>
          <p>
            {t("A simulated ransomware burst against decoy file names on a drill machine. It runs the real detection, the real alert, the real email and the real response decision, records what the response would have done, and touches no real file or account.")}
          </p>
        </div>
        <ShieldCheck size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {notice}
        </div>
      )}
      <form
        className="settings-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(form.enabled)}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
          />
          <span>{t("Allow fire drills")}</span>
        </label>
        <div className="inline-row">
          <label>
            <span>{t("Decoy files deleted in the drill")}</span>
            <input
              type="number"
              min={10}
              max={5000}
              value={form.file_count}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, file_count: e.target.value })}
            />
          </label>
          <label>
            <span>{t("Account named in the drill record")}</span>
            <input
              type="text"
              value={form.account}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, account: e.target.value })}
            />
          </label>
          <label>
            <span>{t("Drill machine (must start with DRILL)")}</span>
            <input
              type="text"
              value={form.device}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, device: e.target.value })}
            />
          </label>
        </div>
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(form.send_email)}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, send_email: e.target.checked })}
          />
          <span>{t("Send the drill alert and response email, marked DRILL")}</span>
        </label>
        {canEdit && (
          <div className="inline-row">
            <button className="btn" disabled={busy}>
              <Save size={15} />
              {t("Save fire-drill settings")}
            </button>
            <button
              className="btn secondary"
              type="button"
              disabled={busy || !form.enabled}
              onClick={runNow}
            >
              <RotateCcw size={15} />
              {t("Run a drill now")}
            </button>
            <button className="btn secondary" type="button" disabled={busy} onClick={load}>
              <RefreshCw size={15} />
              {t("Reload")}
            </button>
          </div>
        )}
        <p className="text-muted">
          {t("The drill proves detection, alerting, the response decision and the audit trail. It does not prove that a real machine reports events or that a real restore returns real bytes: those are the isolated-machine simulation and the recovery lab.")}
        </p>
      </form>
      {last && (
        <div className="table-scroll" style={{ marginTop: 12 }}>
          <table>
            <thead>
              <tr>
                <th>{t("STEP")}</th>
                <th>{t("RESULT")}</th>
                <th>{t("WHAT HAPPENED")}</th>
              </tr>
            </thead>
            <tbody>
              {(last.steps || []).map((step: Row) => (
                <tr key={step.id}>
                  <td className="nowrap">{step.name}</td>
                  <td className="nowrap">
                    <span className={`badge ${step.state === "pass" ? "" : "muted"}`}>
                      {t(
                        { pass: "Passed", fail: "Failed" }[String(step.state)] || String(step.state),
                        { pass: "ناجح", fail: "فاشل" }[String(step.state)] || String(step.state),
                      )}
                    </span>
                  </td>
                  <td className="text-muted">{step.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {last && (
        <p className="text-muted" style={{ marginTop: 10 }}>
          {t("Last drill")} {clock(last.ts)} by {last.actor}: {last.file_count} {t("decoy files, result")}{" "}
          {last.result}.
        </p>
      )}
    </section>
  );
}

/** GAHAR evidence pack: the record a surveyor reads, standard by standard. */
function DigestPanel() {
  const { t } = useLang();
  const [state, setState] = useState<any>(null);
  const [summary, setSummary] = useState<any>(null);
  const [preview, setPreview] = useState("");
  const [previewAr, setPreviewAr] = useState("");
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const value = await api("/digest");
      setState(value.settings);
      setSummary(value.summary);
      setPreview(value.preview || "");
      setPreviewAr(value.preview_ar || "");
      setError("");
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function save(values: Record<string, unknown>) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      setState(
        await api("/digest", {
          method: "POST",
          body: JSON.stringify({
            enabled: state?.enabled,
            hour: state?.hour,
            timezone: state?.timezone,
            language: state?.language || "en",
            ...values,
          }),
        }),
      );
      setNotice(t("Morning note settings saved.", "تم حفظ إعدادات ملاحظة الصباح."));
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function sendNow() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api("/digest/send", { method: "POST", body: JSON.stringify({}) });
      setNotice(result.sent ? "The morning note was sent." : "The note was not sent.");
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("Morning note")}</h2>
          <p>
            {t("One short email at the start of the day instead of a night's worth of alerts to reconstruct: what happened since the evening before, what is still open, and what is simply fine. It goes out once a day at the hour below, and says nothing when there is nothing to say.")}
          </p>
        </div>
        <Mail size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {t(notice)}
        </div>
      )}
      <form
        className="settings-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save({});
        }}
      >
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(state?.enabled)}
            onChange={(e) => void save({ enabled: e.target.checked })}
          />
          <span>{t("Send a morning note every day")}</span>
        </label>
        <label>
          {t("Send it at")}
          <input
            type="number"
            min={0}
            max={23}
            value={Number(state?.hour ?? 7)}
            onChange={(e) => setState({ ...state, hour: Number(e.target.value) })}
            onBlur={(e) => void save({ hour: Number(e.target.value) })}
          />
        </label>
        <label>
          {t("Time zone")}
          <input
            value={state?.timezone || ""}
            onChange={(e) => setState({ ...state, timezone: e.target.value })}
            onBlur={(e) => void save({ timezone: e.target.value })}
          />
        </label>
        <label>
          {t("Language of the note")}
          <select
            value={state?.language || "en"}
            onChange={(e) => void save({ language: e.target.value })}
          >
            {REPORT_LANGUAGES.map(([value, label]) => (
              <option key={value} value={value}>
                {t(label)}
              </option>
            ))}
          </select>
        </label>
        <div className="form-actions">
          <button className="btn save-digest" disabled={busy}>
            <Save size={15} /> {t("Save morning note settings")}
          </button>
          <button
            type="button"
            className="btn ghost send-digest"
            disabled={busy}
            onClick={() => void sendNow()}
          >
            <Send size={15} /> {t("Send the note now")}
          </button>
        </div>
      </form>
      {summary && (
        <div className="report-preview">
          <h3>{t("What this morning's note says right now")}</h3>
          <p className="text-muted">
            {t("Overnight alerts")}: {summary.alert_total} · {t("still unacknowledged")}:{" "}
            {summary.unacknowledged} · {t("machines not reporting")}: {(summary.offline || []).length}
            {summary.last_sent_date ? ` · ${t("last sent")}: ${summary.last_sent_date}` : ""}
          </p>
          <pre className="digest-text">{preview}</pre>
        </div>
      )}
      {previewAr && (
        <div className="report-preview" dir="rtl">
          <h3>{t("The same note in Arabic")}</h3>
          <pre className="digest-text report-ar">{previewAr}</pre>
        </div>
      )}
    </section>
  );
}

function AttendancePanel() {
  const { t } = useLang();
  const [state, setState] = useState<any>(null);
  const [mapping, setMapping] = useState<any[]>([]);
  const [unmapped, setUnmapped] = useState<any[]>([]);
  const [names, setNames] = useState<Record<string, string>>({});
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const value = await api("/attendance");
      setState(value.settings);
      setMapping(value.mapping || []);
      setUnmapped(value.unmapped || []);
      setError("");
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function save(values: Record<string, unknown>) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      setState(
        await api("/attendance", {
          method: "POST",
          body: JSON.stringify({
            enabled: state?.enabled,
            folder: state?.folder,
            pattern: state?.pattern,
            keep_days: state?.keep_days,
            ...values,
          }),
        }),
      );
      setNotice(t("Attendance settings saved.", "تم حفظ إعدادات الحضور."));
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function importNow() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const value = await api("/attendance/import", { method: "POST", body: JSON.stringify({}) });
      setNotice(value.result?.result || "Import finished.");
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function mapClock(clockId: string) {
    const account = (names[clockId] || "").trim();
    if (!account) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const value = await api("/attendance/map", {
        method: "POST",
        body: JSON.stringify({ clock_id: clockId, account }),
      });
      setMapping(value.mapping || []);
      setUnmapped(value.unmapped || []);
      setNotice(`${clockId} is now ${account}.`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("Attendance feed")}</h2>
          <p>
            {t("After-hours watching needs to know when each person is really at work. The fingerprint terminals already know. Their software writes an attendance export on a schedule, and this reads that folder: no database password, no connection to the terminal itself. A clocking ID without a name is kept and listed below, never guessed.")}
          </p>
        </div>
        <CalendarClock size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {t(notice)}
        </div>
      )}
      <form
        className="settings-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save({});
        }}
      >
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(state?.enabled)}
            onChange={(e) => void save({ enabled: e.target.checked })}
          />
          <span>{t("Read the attendance export")}</span>
        </label>
        <label>
          {t("Folder the export lands in")}
          <input
            value={state?.folder || ""}
            placeholder="\\\\SRV01\\Attendance"
            onChange={(e) => setState({ ...state, folder: e.target.value })}
            onBlur={(e) => void save({ folder: e.target.value })}
          />
        </label>
        <label>
          {t("File patterns, comma separated")}
          <input
            value={state?.pattern || ""}
            onChange={(e) => setState({ ...state, pattern: e.target.value })}
            onBlur={(e) => void save({ pattern: e.target.value })}
          />
        </label>
        <label>
          {t("Keep attendance for (days)")}
          <input
            type="number"
            min={7}
            max={3650}
            value={Number(state?.keep_days ?? 90)}
            onChange={(e) => setState({ ...state, keep_days: Number(e.target.value) })}
            onBlur={(e) => void save({ keep_days: Number(e.target.value) })}
          />
        </label>
        <div className="form-actions">
          <button className="btn save-attendance" disabled={busy}>
            <Save size={15} /> {t("Save attendance settings")}
          </button>
          <button
            type="button"
            className="btn ghost import-attendance"
            disabled={busy}
            onClick={() => void importNow()}
          >
            <RefreshCw size={15} /> {t("Read the folder now")}
          </button>
        </div>
        {state?.last_import_at ? (
          <p className="muted">
            {t("Last read")}: {clock(state.last_import_at)} · {state.last_result}
          </p>
        ) : null}
      </form>

      {unmapped.length > 0 && (
        <>
          <h3>{t("Clocking IDs waiting for a name")}</h3>
          <table className="recovery-table">
            <thead>
              <tr>
                <th>{t("Clocking ID")}</th>
                <th>{t("Punches")}</th>
                <th>{t("Last seen")}</th>
                <th>{t("Windows account")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {unmapped.map((row) => (
                <tr key={row.clock_id}>
                  <td>
                    <code>{row.clock_id}</code>
                  </td>
                  <td>{row.punches}</td>
                  <td>{clock(row.last)}</td>
                  <td>
                    <input
                      value={names[row.clock_id] || ""}
                      placeholder="NILEHOPE\\ahmed"
                      onChange={(e) => setNames({ ...names, [row.clock_id]: e.target.value })}
                    />
                  </td>
                  <td>
                    <button
                      type="button"
                      className="btn ghost map-clock"
                      disabled={busy}
                      onClick={() => void mapClock(row.clock_id)}
                    >
                      {t("Map")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
      {mapping.length > 0 && (
        <p className="muted">
          {t("Mapped")}: {mapping.map((row) => `${row.clock_id} → ${row.account}`).join(" · ")}
        </p>
      )}
    </section>
  );
}

function SnoopPanel() {
  const { t } = useLang();
  const [state, setState] = useState<any>(null);
  const [recent, setRecent] = useState<any[]>([]);
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const value = await api("/snooping");
      setState(value.settings);
      setRecent(value.recent || []);
      setError("");
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function save(values: Record<string, unknown>) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      setState(
        await api("/snooping", {
          method: "POST",
          body: JSON.stringify({
            enabled: state?.enabled,
            window_minutes: state?.window_minutes,
            threshold_files: state?.threshold_files,
            cooldown_minutes: state?.cooldown_minutes,
            lookback_days: state?.lookback_days,
            allow_accounts: (state?.allow_accounts || []).join("\n"),
            allow_folders: (state?.allow_folders || []).join("\n"),
            ...values,
          }),
        }),
      );
      setNotice(t("Cross-folder settings saved.", "تم حفظ إعدادات العبور بين المجلدات."));
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function setList(field: "allow_accounts" | "allow_folders", text: string) {
    setState({ ...state, [field]: text.split("\n").map((line) => line.trim()).filter(Boolean) });
  }

  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("Cross-folder access")}</h2>
          <p>
            {t("A finance account opening patient files is not a burst and it is not after hours: it is one folder at a time, in the middle of the day, and it looks like work. FileGuard takes the folder each person works in most as their own, counts what they touch anywhere else, and says so when the count is high enough to be worth a look. It names both folders, so a doctor covering another clinic is told apart from an account rummaging.")}
          </p>
        </div>
        <ShieldAlert size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {t(notice)}
        </div>
      )}
      <form
        className="settings-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save({});
        }}
      >
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(state?.enabled)}
            onChange={(e) => void save({ enabled: e.target.checked })}
          />
          <span>{t("Watch for work in other folders")}</span>
        </label>
        <label>
          {t("Count files over (minutes)")}
          <input
            type="number"
            min={5}
            max={1440}
            value={Number(state?.window_minutes ?? 60)}
            onChange={(e) => setState({ ...state, window_minutes: Number(e.target.value) })}
          />
        </label>
        <label>
          {t("Files in another folder before it alerts")}
          <input
            type="number"
            min={1}
            max={5000}
            value={Number(state?.threshold_files ?? 20)}
            onChange={(e) => setState({ ...state, threshold_files: Number(e.target.value) })}
          />
        </label>
        <label>
          {t("Repeat at most every (minutes)")}
          <input
            type="number"
            min={15}
            max={10080}
            value={Number(state?.cooldown_minutes ?? 240)}
            onChange={(e) => setState({ ...state, cooldown_minutes: Number(e.target.value) })}
          />
        </label>
        <label>
          {t("Learn each person's folder from the last (days)")}
          <input
            type="number"
            min={1}
            max={365}
            value={Number(state?.lookback_days ?? 30)}
            onChange={(e) => setState({ ...state, lookback_days: Number(e.target.value) })}
          />
        </label>
        <label>
          {t("Accounts never reported, one per line")}
          <textarea
            rows={3}
            value={(state?.allow_accounts || []).join("\n")}
            onChange={(e) => setList("allow_accounts", e.target.value)}
          />
        </label>
        <label>
          {t("Shared folders everyone may use, one per line")}
          <textarea
            rows={3}
            value={(state?.allow_folders || []).join("\n")}
            onChange={(e) => setList("allow_folders", e.target.value)}
          />
        </label>
        <div className="form-actions">
          <button className="btn save-snooping" disabled={busy}>
            <Save size={15} /> {t("Save cross-folder settings")}
          </button>
        </div>
      </form>
      {recent.length > 0 && (
        <div className="recovery-table-scroll">
          <table className="recovery-table">
            <thead>
              <tr>
                <th>{t("When")}</th>
                <th>{t("Account")}</th>
                <th>{t("Folder")}</th>
                <th>{t("Files")}</th>
              </tr>
            </thead>
            <tbody>
              {recent.map((row, index) => (
                <tr key={`${row.account}-${row.folder}-${index}`}>
                  <td>{clock(row.alerted_at)}</td>
                  <td>{row.account}</td>
                  <td>{row.folder}</td>
                  <td>{row.files}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {recent.length === 0 && (
        <div className="recovery-empty">
          {t("Nobody has crossed into another folder yet. The check reads permissions and file activity the agents already send; it blocks nothing.")}
        </div>
      )}
    </section>
  );
}

function AdAlertsPanel() {
  const { t } = useLang();
  const [state, setState] = useState<any>(null);
  const [conn, setConn] = useState<any>(null);
  const [connState, setConnState] = useState<any>(null);
  const [events, setEvents] = useState<any[]>([]);
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const value = await api("/ad/alerts");
      setState(value.settings);
      setEvents(value.events || []);
      setError("");
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function save(values: Record<string, unknown>) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      setState(await api("/ad/alerts", {
        method: "POST",
        body: JSON.stringify({ enabled: state?.enabled, watch: state?.watch, ...values }),
      }));
      setNotice(t("Directory alert settings saved.", "تم حفظ إعدادات تنبيهات الدليل."));
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    void (async () => {
      try {
        const value = await api("/ad/connection");
        setConn(value.settings);
        setConnState(value.state);
      } catch {
        /* the panel still works without the connection block */
      }
    })();
  }, []);

  async function saveConnection(values: Record<string, unknown>) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      setConn(
        await api("/ad/connection", {
          method: "POST",
          body: JSON.stringify({
            enabled: conn?.enabled,
            check_seconds: conn?.check_seconds,
            repeat_minutes: conn?.repeat_minutes,
            ...values,
          }),
        }),
      );
      setNotice(t("Directory connection settings saved.", "تم حفظ إعدادات اتصال الدليل."));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function checkConnection() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const value = await api("/ad/connection/check", {
        method: "POST",
        body: JSON.stringify({}),
      });
      setConnState(value.state);
      setNotice(
        value.result?.ok
          ? "The directory answered."
          : "The directory did not answer. The alert follows the settings below.",
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const watched: number[] = state?.watch || [];
  const known: Record<string, number[]> = state?.known || {};
  const titles: Record<string, string> = {
    privileged_group_change: "An account was added to a group",
    account_created: "A directory account was created",
    account_disabled_or_deleted: "An account was disabled, deleted or locked out",
    password_reset: "A password was changed or reset",
  };

  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("Directory alerts")}</h2>
          <p>
            {t("Some of the worst days start in the directory, not in the files: an account added to a group at two in the morning, an account created and used before anyone notices, an account disabled and quietly re-enabled, an administrator resetting someone else's password. The agent forwards those Windows Security log events and they arrive here as alerts.")}
          </p>
        </div>
        <KeyRound size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {t(notice)}
        </div>
      )}
      <form
        className="settings-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save({});
        }}
      >
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(state?.enabled)}
            onChange={(e) => void save({ enabled: e.target.checked })}
          />
          <span>{t("Alert on directory changes")}</span>
        </label>
        {Object.keys(titles).map((kind) => (
          <label className="inline-check" key={kind}>
            <input
              type="checkbox"
              checked={(known[kind] || []).every((id) => watched.includes(id))}
              onChange={(e) => {
                const ids = known[kind] || [];
                const next = e.target.checked
                  ? Array.from(new Set([...watched, ...ids]))
                  : watched.filter((id) => !ids.includes(id));
                void save({ watch: next });
              }}
            />
            <span>
              {t(titles[kind])} <small className="muted">{(known[kind] || []).join(", ")}</small>
            </span>
          </label>
        ))}
        <button className="btn save-ad-alerts" disabled={busy}>
          <Save size={15} /> {t("Save directory alert settings")}
        </button>
      </form>
      <div className="conn-block">
        <h3>{t("The connection itself")}</h3>
        <p className="muted">
          {t("Every directory feature depends on this connection. When it drops, sign-in, the hygiene check and the alerts below go quiet without saying so, so the worker asks the directory a cheap read-only question on a cadence and says when the answer stops.")}
        </p>
        <p className="conn-state">
          <strong>{t("Now")}: </strong>
          {connState?.state === "down"
            ? `${t("down since")} ${clock(connState.since)}`
            : connState?.state === "up"
              ? `${t("connected")}${connState?.last_ok_at ? `, ${t("last answer")} ${clock(connState.last_ok_at)}` : ""}`
              : t("not checked yet")}
          {connState?.error ? <span className="muted"> - {connState.error}</span> : null}
        </p>
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(conn?.enabled)}
            onChange={(e) => void saveConnection({ enabled: e.target.checked })}
          />
          <span>{t("Alert me when the directory connection drops")}</span>
        </label>
        <label>
          {t("Check every (seconds)")}
          <input
            type="number"
            min={30}
            max={3600}
            value={Number(conn?.check_seconds ?? 120)}
            onChange={(e) => setConn({ ...conn, check_seconds: Number(e.target.value) })}
            onBlur={(e) => void saveConnection({ check_seconds: Number(e.target.value) })}
          />
        </label>
        <label>
          {t("Repeat every (minutes) while it stays down")}
          <input
            type="number"
            min={5}
            max={1440}
            value={Number(conn?.repeat_minutes ?? 60)}
            onChange={(e) => setConn({ ...conn, repeat_minutes: Number(e.target.value) })}
            onBlur={(e) => void saveConnection({ repeat_minutes: Number(e.target.value) })}
          />
        </label>
        <div className="form-actions">
          <button type="button" className="btn ghost check-connection" disabled={busy} onClick={() => void checkConnection()}>
            <RefreshCw size={15} /> {t("Check the connection now")}
          </button>
        </div>
      </div>
      {events.length > 0 && (
        <div className="recovery-table-scroll">
          <table className="recovery-table">
            <thead>
              <tr>
                <th>{t("When")}</th>
                <th>{t("Machine")}</th>
                <th>{t("Event")}</th>
                <th>{t("Who did it")}</th>
                <th>{t("Who it was done to")}</th>
                <th>{t("Alerted")}</th>
              </tr>
            </thead>
            <tbody>
              {events.map((row) => (
                <tr key={row.id}>
                  <td>{clock(row.ts)}</td>
                  <td>
                    <code>{row.host}</code>
                  </td>
                  <td>{row.event_id}</td>
                  <td>{row.actor || "—"}</td>
                  <td>{row.target || "—"}</td>
                  <td>
                    <span className={`badge ${row.alerted ? "orange" : "blue"}`}>
                      {row.alerted ? t("Alerted") : t("Stored only")}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {events.length === 0 && (
        <div className="recovery-empty">
          {t("Nothing from the directory yet. Once the agent forwards Security log events, they appear here and the watched ones alert.")}
        </div>
      )}
    </section>
  );
}

function AdHygienePanel() {
  const { t } = useLang();
  const [report, setReport] = useState<any>(null);
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false);

  async function check() {
    setBusy(true);
    setError("");
    try {
      setReport(await api("/ad/hygiene"));
    } catch (e) {
      setReport(null);
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("Directory hygiene")}</h2>
          <p>
            {t("FileGuard leans on the directory three ways: a group decides who may sign in, an account is what the response disables, and an owner is what the share scan attributes files to. This reads the directory and says where those three no longer line up. It only reads.")}
          </p>
        </div>
        <Building2 size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      <div className="probe-row">
        <button type="button" className="btn secondary" onClick={check} disabled={busy}>
          <RefreshCw size={15} className={busy ? "spin" : ""} /> {t("Check the directory now")}
        </button>
        {report && (
          <small>
            {report.users} {t("accounts")} · {report.groups} {t("groups read")} ·{" "}
            {t("checked")} {clock(report.summary.checked_at)}
          </small>
        )}
      </div>
      {report && report.summary.clean && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {t("Nothing to fix: the groups the console trusts exist, and the accounts it holds are backed by the directory.")}
        </div>
      )}
      {report && !report.summary.clean && (
        <div className="hygiene-findings">
          {report.items.map((item: any) => (
            <div className="hygiene-finding" key={item.code}>
              <div className="hygiene-head">
                <span className={`badge ${item.severity === "high" ? "rose" : item.severity === "medium" ? "orange" : "blue"}`}>
                  {t(item.severity === "high" ? "Act now" : item.severity === "medium" ? "Worth a look" : "Note")}
                </span>
                <b>{t(item.title)}</b>
                <small>{item.count}</small>
              </div>
              <p>{t(item.detail)}</p>
              <ul>
                {item.items.map((entry: string) => (
                  <li key={entry}>
                    <code>{entry}</code>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      )}
      {!report && !error && (
        <div className="recovery-empty">
          {t("Run the check to see whether the groups and accounts FileGuard depends on still exist in the directory.")}
        </div>
      )}
    </section>
  );
}

function SophosPanel() {
  const { t } = useLang();
  const [state, setState] = useState<any>(null);
  const [events, setEvents] = useState<any[]>([]),
    [summary, setSummary] = useState<any>(null);
  const [window, setWindow] = useState(60);
  const [fresh, setFresh] = useState("");
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const [settings, feed] = await Promise.all([api("/sophos/settings"), api("/sophos/events")]);
      setState(settings);
      setWindow(Number(settings.window_minutes || 60));
      setEvents(feed.items || []);
      setSummary(feed.summary || null);
      setError("");
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function save(values: Record<string, unknown>) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const saved = await api("/sophos/settings", {
        method: "POST",
        body: JSON.stringify({ enabled: state?.enabled, window_minutes: window, ...values }),
      });
      setState(saved);
      if (saved.token) {
        setFresh(saved.token);
        setNotice(t("A new token was created. Copy it into Sophos Central now: it is shown once and cannot be read again.", "أُنشئ رمز جديد. انسخه إلى Sophos Central الآن: يُعرض مرة واحدة ولا يُقرأ بعدها."));
      } else setNotice(t("Sophos correlation settings saved.", "تم حفظ إعدادات الربط مع Sophos."));
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("Sophos correlation")}</h2>
          <p>
            {t("FileGuard sees a burst of file changes; Sophos sees what caused it. A detection from Sophos Central is kept here and shown beside any FileGuard alert on the same machine inside the window, so one incident reads as one story instead of two records in two systems.")}
          </p>
        </div>
        <ShieldAlert size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {t(notice)}
        </div>
      )}
      {fresh && (
        <div className="token-reveal">
          <code>{fresh}</code>
          <small>{t("Send it as the X-Sophos-Token header. Keep it in Sophos Central: it is not shown again.")}</small>
        </div>
      )}
      <form
        className="settings-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save({});
        }}
      >
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(state?.enabled)}
            onChange={(e) => void save({ enabled: e.target.checked })}
          />
          <span>{t("Keep Sophos detections beside FileGuard alerts")}</span>
        </label>
        <label>
          <span>{t("Minutes either side of an alert to look for a detection")}</span>
          <input
            type="number"
            min={state?.min_window || 1}
            max={state?.max_window || 1440}
            value={window}
            onChange={(e) => setWindow(Number(e.target.value))}
          />
        </label>
        <div className="sophos-feed">
          <p className="muted">
            {t("Sophos Central posts detections to")} <code>{state?.ingest_url || "/api/sophos/events"}</code>{" "}
            {t("with the header")} <code>X-Sophos-Token</code>.{" "}
            {state?.token_set
              ? `${t("Current token")}: ${state.token_masked}`
              : t("No token yet; one is created when correlation is switched on.")}
          </p>
          <button type="button" className="btn secondary" onClick={() => void save({ rotate_token: true })} disabled={busy}>
            <KeyRound size={15} /> {t("Create a new token")}
          </button>
        </div>
        <button className="btn save-sophos" disabled={busy}>
          <Save size={15} /> {t("Save Sophos settings")}
        </button>
      </form>
      {summary && (
        <p className="muted sophos-summary">
          {summary.recent} {t("detections kept")} · {summary.corroborated} {t("corroborated by a FileGuard alert")} ·{" "}
          {summary.unmatched} {t("without one")}
        </p>
      )}
      {events.length > 0 && (
        <div className="recovery-table-scroll">
          <table className="recovery-table">
            <thead>
              <tr>
                <th>{t("When")}</th>
                <th>{t("Machine")}</th>
                <th>{t("Threat")}</th>
                <th>{t("Sophos action")}</th>
                <th>{t("FileGuard side")}</th>
              </tr>
            </thead>
            <tbody>
              {events.map((row) => (
                <tr key={row.id}>
                  <td>{clock(row.ts)}</td>
                  <td>
                    <code>{row.host}</code>
                    {row.account && <small>{row.account}</small>}
                  </td>
                  <td>
                    {row.threat}
                    {row.path && <small>{row.path}</small>}
                  </td>
                  <td>{row.action || "—"}</td>
                  <td>
                    {row.alerts.length === 0 ? (
                      <span className="badge blue">{t("No alert on this machine in the window")}</span>
                    ) : (
                      row.alerts.map((alert: any) => (
                        <div key={alert.id}>
                          <span className="badge orange">{t(alert.kind === "burst" ? "Burst" : alert.kind)}</span>
                          <small className="recovery-message">
                            {alert.file_count} {t("files")} · {clock(alert.ts)}
                          </small>
                        </div>
                      ))
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {events.length === 0 && (
        <div className="recovery-empty">
          {t("No Sophos detections yet. Once the token is in Sophos Central, detections arrive here and pair themselves with FileGuard alerts on the same machine.")}
        </div>
      )}
    </section>
  );
}

function RestorePanel() {
  const { t } = useLang();
  const [data, setData] = useState<any>(null);
  const [form, setForm] = useState({
    enabled: false,
    window_days: 30,
    daily_files: 20,
    approval_over: 20,
    folder: "Restored",
  });
  const [scopes, setScopes] = useState<Record<string, string>>({});
  const [account, setAccount] = useState(""),
    [prefixes, setPrefixes] = useState("");
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const value = await api("/restore/settings");
      setData(value);
      setForm({
        enabled: Boolean(value.settings.enabled),
        window_days: Number(value.settings.window_days || 30),
        daily_files: Number(value.settings.daily_files || 20),
        approval_over: Number(value.settings.approval_over || 20),
        folder: value.settings.folder || "Restored",
      });
      const grouped: Record<string, string[]> = {};
      for (const row of value.scopes || [])
        grouped[row.account] = [...(grouped[row.account] || []), row.prefix];
      setScopes(Object.fromEntries(Object.entries(grouped).map(([name, list]) => [name, list.join(", ")])));
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  function addScope() {
    const name = account.trim();
    if (!name) return;
    setScopes({ ...scopes, [name]: prefixes });
    setAccount("");
    setPrefixes("");
  }

  async function save() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const payload: Record<string, string[]> = {};
      for (const [name, list] of Object.entries(scopes))
        payload[name] = list
          .split(",")
          .map((value) => value.trim())
          .filter(Boolean);
      await api("/restore/settings", {
        method: "POST",
        body: JSON.stringify({ ...form, scopes: payload }),
      });
      setNotice(t("Restore settings saved. Each person sees their new folders on their next visit.", "تم حفظ إعدادات الاستعادة. يرى كل شخص مجلداته الجديدة في زيارته التالية."));
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("Self-service restore")}</h2>
          <p>
            {t("A person brings back their own deleted file from a page of their own, without asking IT. They only ever see the folders mapped to their account, and only inside the window below. Past the daily allowance the request waits for an approver instead.")}
          </p>
        </div>
        <Undo2 size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {t(notice)}
        </div>
      )}
      <form
        className="settings-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <label className="inline-check">
          <input
            type="checkbox"
            checked={form.enabled}
            onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
          />
          <span>{t("Let people restore their own files")}</span>
        </label>
        <label>
          <span>{t("How many days back a person may restore")}</span>
          <input
            type="number"
            min={1}
            max={data?.settings?.max_window || 365}
            value={form.window_days}
            onChange={(e) => setForm({ ...form, window_days: Number(e.target.value) })}
          />
        </label>
        <label>
          <span>{t("Files a person may restore a day")}</span>
          <input
            type="number"
            min={1}
            max={data?.settings?.max_daily_files || 500}
            value={form.daily_files}
            onChange={(e) => setForm({ ...form, daily_files: Number(e.target.value) })}
          />
        </label>
        <label>
          <span>{t("Above this many in a day, an approver decides")}</span>
          <input
            type="number"
            min={1}
            max={data?.settings?.max_daily_files || 500}
            value={form.approval_over}
            onChange={(e) => setForm({ ...form, approval_over: Number(e.target.value) })}
          />
        </label>
        <label>
          <span>{t("Folder the restored copy lands in")}</span>
          <input
            value={form.folder}
            onChange={(e) => setForm({ ...form, folder: e.target.value })}
            placeholder="Restored"
          />
        </label>
        <div className="scope-editor">
          <h3>{t("Which folders each account may recover")}</h3>
          <p className="muted">
            {t("An account with no folder mapped sees an empty page. Paths are relative to the protected share, and a scope covers everything below it.")}
          </p>
          <table className="recovery-table">
            <thead>
              <tr>
                <th>{t("Account")}</th>
                <th>{t("Folder scopes, separated by commas")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {Object.entries(scopes).map(([name, list]) => (
                <tr key={name}>
                  <td>
                    <code>{name}</code>
                  </td>
                  <td>
                    <input
                      aria-label={`${name} ${t("folder scopes")}`}
                      value={list}
                      onChange={(e) => setScopes({ ...scopes, [name]: e.target.value })}
                    />
                  </td>
                  <td>
                    <button
                      type="button"
                      className="btn secondary"
                      onClick={() => {
                        const next = { ...scopes };
                        delete next[name];
                        setScopes(next);
                      }}
                    >
                      {t("Remove")}
                    </button>
                  </td>
                </tr>
              ))}
              <tr>
                <td>
                  <input
                    aria-label={t("Account to add")}
                    placeholder={t("Account, e.g. ahmed")}
                    value={account}
                    onChange={(e) => setAccount(e.target.value)}
                  />
                </td>
                <td>
                  <input
                    aria-label={t("Folders for the new account")}
                    placeholder={t("Finance, Finance/2026")}
                    value={prefixes}
                    onChange={(e) => setPrefixes(e.target.value)}
                  />
                </td>
                <td>
                  <button type="button" className="btn secondary" onClick={addScope}>
                    {t("Add")}
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <button className="btn save-restore" disabled={busy}>
          <Undo2 size={15} /> {t("Save restore settings")}
        </button>
      </form>
      <p className="muted restore-note">
        {t("The console never touches the file. A restore is queued for the file server, which performs it on its next heartbeat and reports back whether the copy verified. Every request is in the audit trail under the person's own name.")}
      </p>
    </section>
  );
}

function EnrollmentPanel() {
  const { t } = useLang();
  const [data, setData] = useState<any>(null);
  const [hours, setHours] = useState(24);
  const [token, setToken] = useState("");
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const value = await api("/enrollment");
      setData(value);
      setHours(Number(value.default_hours || 24));
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function open() {
    setBusy(true);
    setError("");
    setNotice("");
    setToken("");
    try {
      const window = await api("/enrollment/open", {
        method: "POST",
        body: JSON.stringify({ hours }),
      });
      setToken(window.token || "");
      setData(window);
      setNotice(t("Enrollment is open. Copy the token now: it is shown once and never again.", "التسجيل مفتوح. انسخ الرمز الآن: يُعرض مرة واحدة ولا يُعرض ثانية."));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function close() {
    setBusy(true);
    setError("");
    try {
      setData(await api("/enrollment/close", { method: "POST" }));
      setToken("");
      setNotice(t("Enrollment is closed. New agents cannot join until you open it again.", "التسجيل مغلق. لا يمكن لوكلاء جدد الانضمام حتى تفتحه مرة أخرى."));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("Agent enrollment")}</h2>
          <p>
            {t("Enrollment is closed unless you open it here. While it is open, a new agent can join with the token below. It closes itself when the window ends, and opening it again replaces the token.")}
          </p>
        </div>
        <UserCheck size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {t(notice)}
        </div>
      )}
      <p className="text-muted">
        {data?.open
          ? `${t("Open now. Closes at")} ${clock(data.expires_at)} (${data.minutes_remaining} ${t("minutes left")})`
          : t("Closed. No new agent can enroll.")}
      </p>
      {token && (
        <div className="probe-results">
          <div className="probe-result">
            <div>
              <b>{t("Enrollment token (shown once)")}</b>
            </div>
            <pre>{token}</pre>
            <small>
              {t("Paste it into the installer on the server you are adding. It cannot be read again; open enrollment again for a new one.")}
            </small>
          </div>
        </div>
      )}
      <form
        className="settings-form"
        onSubmit={(e) => {
          e.preventDefault();
          void open();
        }}
      >
        <label>
          <span>{t("Stay open for (hours)")}</span>
          <input
            type="number"
            min={1}
            max={data?.max_hours || 168}
            value={hours}
            onChange={(e) => setHours(Number(e.target.value))}
          />
        </label>
        <div className="form-actions">
          <button className="btn" type="submit" disabled={busy}>
            <KeyRound size={15} /> {t("Open enrollment")}
          </button>
          <button
            type="button"
            className="btn secondary"
            disabled={busy || !data?.open}
            onClick={() => void close()}
          >
            <X size={15} /> {t("Close enrollment now")}
          </button>
        </div>
        {data?.updated_by && (
          <p className="text-muted">
            {t("Last changed by")} {data.updated_by}
            {data.updated_at ? ` — ${clock(data.updated_at)}` : ""}
          </p>
        )}
      </form>
    </section>
  );
}

function RepositoryPanel() {
  const { t } = useLang();
  const [data, setData] = useState<any>(null);
  const [path, setPath] = useState("");
  const [name, setName] = useState("");
  const [override, setOverride] = useState("");
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const value = await api("/repository");
      setData(value);
      setPath(value.repository_root || "");
      setName(value.repository_name || "");
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function test() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api("/repository/test", {
        method: "POST",
        body: JSON.stringify({ repository_root: path }),
      });
      setData(result);
      setNotice(t("Test finished. Each check below shows the machine it ran on.", "انتهى الفحص. كل اختبار أدناه يبيّن الجهاز الذي جرى عليه."));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function save() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const saved = await api("/repository", {
        method: "POST",
        body: JSON.stringify({ repository_root: path, repository_name: name, override_reason: override }),
      });
      setData(saved);
      setOverride("");
      setNotice(t("Repository location saved.", "تم حفظ موقع المستودع."));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const tests: any[] = data?.tests || [];
  const newest = new Map<string, any>();
  for (const row of tests) if (!newest.has(row.check_name)) newest.set(row.check_name, row);
  const order = ["ping", "traceroute", "resolve", "write"];
  const label: Record<string, string> = {
    ping: "Ping",
    traceroute: "Traceroute",
    resolve: "Path resolves",
    write: "Write check",
  };

  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("Repository location")}</h2>
          <p>
            {t("The folder the recovery copies live in. Test it before saving: ping, traceroute, then the path resolve and a write check, each shown with the machine it ran from. Nothing is saved unless the test passes.")}
          </p>
        </div>
        <Archive size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {t(notice)}
        </div>
      )}
      <form
        className="settings-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <label>
          <span>{t("Display name (a label only, you can rename it any time)")}</span>
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="" />
        </label>
        <label>
          <span>{t("Repository storage path (absolute path, UNC share, or a share by IP)")}</span>
          <input
            value={path}
            onChange={(e) => setPath(e.target.value)}
            placeholder="\\192.168.1.10\FileGuardRepository"
          />
        </label>
        <p className="text-muted">
          {t("The name is only what you read on this page: renaming it keeps the path and does not re-run the test.")}
        </p>
        <p className="text-muted">
          {t("It cannot sit inside the protected hospital share, inside the FileGuard state folder, or inside the repository itself, and it cannot be reached through a shortcut (reparse point).")}
        </p>
        {data?.repository_root && (
          <p className="text-muted">
            {data.repository_name ? data.repository_name + " — " : ""}
            {t("Current location")}: <code>{data.repository_root}</code>
            {data.verified_at ? ` — ${t("tested")} ${clock(data.verified_at)}` : ""}
            {data.updated_by ? ` — ${t("set by")} ${data.updated_by}` : ""}
          </p>
        )}
        <div className="form-actions">
          <button
            type="button"
            className="btn secondary"
            disabled={busy || !path.trim()}
            onClick={() => void test()}
          >
            <Activity size={15} /> {t("Test the destination")}
          </button>
          <button className="btn" type="submit" disabled={busy || !path.trim()}>
            <Save size={15} /> {t("Save repository location")}
          </button>
        </div>
        <label>
          <span>{t("Override reason (only if a check failed and you are saving anyway)")}</span>
          <input value={override} onChange={(e) => setOverride(e.target.value)} placeholder="" />
        </label>
      </form>
      {order.filter((name) => newest.has(name)).length > 0 && (
        <div className="probe-results">
          {order
            .filter((name) => newest.has(name))
            .map((name) => {
              const row = newest.get(name);
              return (
                <div className="probe-result" key={name}>
                  <div>
                    <b>{t(label[name])}</b>{" "}
                    <span
                      className={`badge ${row.status === "ok" ? "green" : row.status === "skipped" ? "blue" : "orange"}`}
                    >
                      {row.status === "ok" ? t("Passed") : row.status === "skipped" ? t("Not run") : t("Failed")}
                    </span>{" "}
                    <small>
                      {t("ran from")} <code>{row.ran_from}</code>
                      {row.elapsed_ms ? ` · ${row.elapsed_ms} ms` : ""}
                    </small>
                  </div>
                  {row.detail && <pre>{row.detail}</pre>}
                </div>
              );
            })}
        </div>
      )}
    </section>
  );
}

function OffsitePanel() {
  const { t } = useLang();
  const [data, setData] = useState<any>(null);
  const [form, setForm] = useState({
    enabled: false,
    destination_root: "",
    key_file: "",
    interval_minutes: 60,
    max_files_per_run: 2000,
    verify_everything: false,
  });
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);
  const [probes, setProbes] = useState<any[]>([]),
    [probeNotice, setProbeNotice] = useState("");

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const value = await api("/offsite");
      api("/offsite/probes")
        .then((list) => setProbes(list.items || []))
        .catch(() => setProbes([]));
      setData(value);
      setForm({
        enabled: Boolean(value.enabled),
        destination_root: value.destination_root || "",
        key_file: value.key_file || "",
        interval_minutes: Number(value.interval_minutes || 60),
        max_files_per_run: Number(value.max_files_per_run || 2000),
        verify_everything: Boolean(value.verify_everything),
      });
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function runProbe(kind: "ping" | "traceroute") {
    setProbeNotice("");
    setError("");
    try {
      const queued = await api("/offsite/probe", {
        method: "POST",
        body: JSON.stringify({ kind, destination: form.destination_root }),
      });
      setProbeNotice(
        `${kind === "ping" ? "Ping" : "Traceroute"} queued for ${queued.device}: ${queued.target}. The result appears here when the file server runs it.`,
      );
      let waited = 0;
      const timer = setInterval(async () => {
        waited += 1;
        const list = await api("/offsite/probes").catch(() => null);
        if (list) setProbes(list.items || []);
        const answer = (list?.items || []).find((row: any) => row.id === queued.id);
        if ((answer && answer.status !== "pending") || waited > 20) clearInterval(timer);
      }, 3000);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function save() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api("/offsite", { method: "POST", body: JSON.stringify(form) });
      setNotice(t("Off-site copy settings saved. The file server picks them up on its next heartbeat.", "تم حفظ إعدادات النسخة الخارجية. يلتقطها خادم الملفات في نبضته التالية."));
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("Off-site copy")}</h2>
          <p>
            {t("A second, encrypted copy of the recovery repository on another machine, a NAS, or a drive that leaves the building. Every object is copied as its own encrypted file and checked against its hash before the run counts it. The key stays on the file server: this page names the file, never the key.")}
          </p>
        </div>
        <HardDrive size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {t(notice)}
        </div>
      )}
      <form
        className="settings-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <label className="inline-check">
          <input
            type="checkbox"
            checked={form.enabled}
            onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
          />
          <span>{t("Keep an encrypted copy off this server")}</span>
        </label>
        <label>
          <span>{t("Destination (absolute path or UNC share)")}</span>
          <input
            value={form.destination_root}
            onChange={(e) => setForm({ ...form, destination_root: e.target.value })}
            placeholder="E:\FileGuardOffsite"
          />
        </label>
        <label>
          <span>{t("Key file on the file server")}</span>
          <input
            value={form.key_file}
            onChange={(e) => setForm({ ...form, key_file: e.target.value })}
            placeholder="C:\ProgramData\NileHopeFileGuard\offsite.key"
          />
        </label>
        <label>
          <span>{t("Copy every (minutes)")}</span>
          <input
            type="number"
            min={data?.min_interval || 1}
            max={data?.max_interval || 1440}
            value={form.interval_minutes}
            onChange={(e) => setForm({ ...form, interval_minutes: Number(e.target.value) })}
          />
        </label>
        <label>
          <span>{t("Most objects in one run")}</span>
          <input
            type="number"
            min={1}
            value={form.max_files_per_run}
            onChange={(e) => setForm({ ...form, max_files_per_run: Number(e.target.value) })}
          />
        </label>
        <label className="inline-check">
          <input
            type="checkbox"
            checked={form.verify_everything}
            onChange={(e) => setForm({ ...form, verify_everything: e.target.checked })}
          />
          <span>{t("Re-check every object off site on each run (slower, worth it after a disk problem)")}</span>
        </label>
        <p className="text-muted">
          {t("The result of the last copy appears beside the agent status: objects copied, already there, and anything that failed with its reason. A copy refused for a missing key or a destination inside the repository says so there rather than quietly doing nothing.")}
        </p>
        <div className="form-actions">
          <button className="btn" type="submit" disabled={busy}>
            <Save size={15} /> {t("Save off-site settings")}
          </button>
        </div>
      </form>
      <div className="probe-row">
        <button
          type="button"
          className="btn secondary"
          disabled={busy || !form.destination_root.trim()}
          onClick={() => void runProbe("ping")}
        >
          <Activity size={15} /> {t("Ping the destination")}
        </button>
        <button
          type="button"
          className="btn secondary"
          disabled={busy || !form.destination_root.trim()}
          onClick={() => void runProbe("traceroute")}
        >
          <Route size={15} /> {t("Traceroute to it")}
        </button>
        <small>
          {t("Runs on the file server, the machine that does the copying, and answers here. A local path such as E: has no host to test; a UNC share does.")}
        </small>
      </div>
      {probeNotice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {t(probeNotice)}
        </div>
      )}
      {probes.length > 0 && (
        <div className="probe-results">
          {probes.slice(0, 3).map((probe) => (
            <div className="probe-result" key={probe.id}>
              <div>
                <b>{probe.kind === "ping" ? t("Ping") : t("Traceroute")}</b>{" "}
                <code>{probe.target}</code>{" "}
                <span
                  className={`badge ${probe.status === "ok" ? "green" : probe.status === "pending" ? "blue" : "orange"}`}
                >
                  {probe.status === "ok"
                    ? t("Reachable")
                    : probe.status === "pending"
                      ? t("Running on the file server…")
                      : t("No answer")}
                </span>
              </div>
              {probe.output && <pre>{probe.output}</pre>}
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

function LockdownPanel() {
  const { t } = useLang();
  const [data, setData] = useState<any>(null);
  const [form, setForm] = useState({
    cut_sessions: true,
    disable_accounts: true,
    allow_machines: "",
    allow_accounts: "",
  });
  const [engage, setEngage] = useState({ reason: "", accounts: "", devices: "" });
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const value = await api("/lockdown");
      setData(value);
      const settings = value.settings || {};
      setForm({
        cut_sessions: Boolean(settings.cut_sessions),
        disable_accounts: Boolean(settings.disable_accounts),
        allow_machines: (settings.allow_machines || []).join(", "),
        allow_accounts: (settings.allow_accounts || []).join(", "),
      });
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function save() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api("/lockdown", { method: "POST", body: JSON.stringify(form) });
      setNotice(t("Panic button settings saved.", "تم حفظ إعدادات زر الطوارئ."));
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function start() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api("/lockdown/engage", {
        method: "POST",
        body: JSON.stringify({
          reason: engage.reason,
          accounts: engage.accounts,
          devices: engage.devices.trim() ? engage.devices : null,
        }),
      });
      setNotice(
        `${result.run.devices_cut} machine(s) cut, ${result.run.accounts_disabled} account(s) disabled.`,
      );
      setConfirming(false);
      setEngage({ reason: "", accounts: "", devices: "" });
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function lift() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api("/lockdown/lift", { method: "POST", body: JSON.stringify({}) });
      setNotice(t("Lockdown lifted. The accounts this run disabled are re-enabled.", "رُفع الإغلاق. أُعيد تفعيل الحسابات التي أوقفتها هذه الجلسة."));
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const active = data?.active;
  const steps = active?.steps || [];
  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("Panic button")}</h2>
          <p>
            {t("One action for the minute a share is being encrypted: every enrolled file server closes its SMB sessions and the accounts you name are disabled in the directory. Machines and accounts on the allowlist are never touched, and every step - including the ones it did not take - is written down with the reason you give here.")}
          </p>
        </div>
        <ShieldAlert size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {notice}
        </div>
      )}

      {active && (
        <div className="lockdown-active" role="alert">
          <h3>
            {t("Lockdown active")} · {clock(active.started_at)}
          </h3>
          <p>
            {t("Pressed by")} <code>{active.started_by}</code> · {active.reason}
          </p>
          <p className="text-muted">
            {active.devices_cut} {t("machine(s) cut")} · {active.accounts_disabled}{" "}
            {t("account(s) disabled")}
          </p>
          <button className="btn secondary" onClick={() => void lift()} disabled={busy}>
            <RotateCcw size={15} /> {t("Lift the lockdown")}
          </button>
          {steps.length > 0 && (
            <div className="table-scroll" style={{ marginTop: 12 }}>
              <table>
                <thead>
                  <tr>
                    <th>{t("TARGET")}</th>
                    <th>{t("Kind")}</th>
                    <th>{t("STATE")}</th>
                    <th>{t("Detail")}</th>
                  </tr>
                </thead>
                <tbody>
                  {steps.map((step: Row) => (
                    <tr key={step.id}>
                      <td>
                        <code>{step.target}</code>
                      </td>
                      <td>{step.kind}</td>
                      <td>
                        <span
                          className={`badge ${
                            step.state === "queued" || step.state === "disabled"
                              ? "green"
                              : step.state === "failed" || step.state === "re-enable failed"
                                ? "red"
                                : "muted"
                          }`}
                        >
                          {step.state}
                        </span>
                      </td>
                      <td className="text-muted">{step.detail}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      <form
        className="settings-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <label className="inline-check">
          <input
            type="checkbox"
            checked={form.cut_sessions}
            onChange={(e) => setForm({ ...form, cut_sessions: e.target.checked })}
          />
          <span>{t("Close every session on the file servers")}</span>
        </label>
        <label className="inline-check">
          <input
            type="checkbox"
            checked={form.disable_accounts}
            onChange={(e) => setForm({ ...form, disable_accounts: e.target.checked })}
          />
          <span>{t("Disable the accounts named below in the directory")}</span>
        </label>
        <label>
          <span>{t("Machines never cut (comma separated)")}</span>
          <input
            value={form.allow_machines}
            onChange={(e) => setForm({ ...form, allow_machines: e.target.value })}
            placeholder="HOSP-BACKUP01"
          />
        </label>
        <label>
          <span>{t("Accounts never disabled (comma separated)")}</span>
          <input
            value={form.allow_accounts}
            onChange={(e) => setForm({ ...form, allow_accounts: e.target.value })}
            placeholder="svc-veeam, NILEHOPE\backup"
          />
        </label>
        <div className="form-actions">
          <button className="btn" type="submit" disabled={busy}>
            <Save size={15} /> {t("Save panic-button settings")}
          </button>
        </div>
      </form>

      {!active && (
        <div className="lockdown-engage">
          <h3>{t("Lock down now")}</h3>
          <p className="text-muted">
            {t("This cuts every enrolled file server and disables the accounts you list. It asks once more before it runs.")}
          </p>
          <label>
            <span>{t("Why (goes into the audit trail)")}</span>
            <input
              value={engage.reason}
              onChange={(e) => setEngage({ ...engage, reason: e.target.value })}
              placeholder={t("Encryption notes appearing on the finance share")}
            />
          </label>
          <label>
            <span>{t("Accounts to disable, one per line")}</span>
            <textarea
              rows={2}
              value={engage.accounts}
              onChange={(e) => setEngage({ ...engage, accounts: e.target.value })}
              placeholder="NILEHOPE\ahmed"
            />
          </label>
          <label>
            <span>{t("Machines (empty means every enrolled server)")}</span>
            <textarea
              rows={2}
              value={engage.devices}
              onChange={(e) => setEngage({ ...engage, devices: e.target.value })}
            />
          </label>
          {confirming ? (
            <div className="lockdown-confirm" role="alert">
              <p>
                {t("Press once more: every enrolled file server drops its sessions and the named accounts are disabled.")}
              </p>
              <button className="btn danger" onClick={() => void start()} disabled={busy}>
                <ShieldAlert size={15} /> {t("Yes, lock down now")}
              </button>
              <button className="btn secondary" onClick={() => setConfirming(false)} disabled={busy}>
                {t("Cancel")}
              </button>
            </div>
          ) : (
            <div className="form-actions">
              <button className="btn danger" onClick={() => setConfirming(true)} disabled={busy}>
                <ShieldAlert size={15} /> {t("Lock down now")}
              </button>
            </div>
          )}
        </div>
      )}
    </section>
  );
}

function VeeamPanel() {
  const { t } = useLang();
  const [data, setData] = useState<any>(null);
  const [form, setForm] = useState<any>({
    enabled: false,
    base_url: "",
    username: "",
    poll_minutes: 30,
    verify_tls: true,
  });
  const [report, setReport] = useState<any>({ subject: "", body: "" });
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const result = await api("/veeam");
      setData(result);
      setForm({
        enabled: Boolean(result.settings.enabled),
        base_url: result.settings.base_url,
        username: result.settings.username,
        poll_minutes: result.settings.poll_minutes,
        verify_tls: Boolean(result.settings.verify_tls),
      });
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function save() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api("/veeam", {
        method: "POST",
        body: JSON.stringify({
          enabled: Boolean(form.enabled),
          base_url: form.base_url,
          username: form.username,
          poll_minutes: Number(form.poll_minutes),
          verify_tls: Boolean(form.verify_tls),
        }),
      });
      setNotice(t("Veeam settings saved.", "تم حفظ إعدادات Veeam."));
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function pollNow() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api("/veeam/poll", { method: "POST", body: "{}" });
      if (result?.result?.error) setError(result.result.error);
      else setNotice(t("Asked the Veeam server for its jobs.", "طُلب من خادم Veeam قائمة مهامه."));
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function ingest() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api("/veeam/report", {
        method: "POST",
        body: JSON.stringify({ subject: report.subject, body: report.body }),
      });
      setNotice(t("Job report read.", "قُرئ تقرير المهمة."));
      setReport({ subject: "", body: "" });
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const canEdit = Boolean(data?.can_edit);
  const settings = data?.settings;
  const summary = data?.summary;
  const rows = summary?.rows || [];
  const unknown = summary?.unknown_fields || [];
  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("Veeam backup jobs")}</h2>
          <p>
            {t("Every Veeam job with its schedule and its last result, read from the Veeam server or from the job report it emails. Failed jobs sort first. Fields the reader does not recognise are listed rather than guessed at.")}
          </p>
        </div>
        <HardDrive size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {notice}
        </div>
      )}
      <form
        className="settings-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(form.enabled)}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
          />
          <span>{t("Read Veeam job results")}</span>
        </label>
        <div className="field-row">
          <label>
            <span>{t("Veeam server address")}</span>
            <input
              placeholder="https://veeam01.nilehope.local:9419"
              value={form.base_url}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, base_url: e.target.value })}
            />
          </label>
          <label>
            <span>{t("Read-only account")}</span>
            <input
              placeholder="NILEHOPE\\svc-fileguard"
              value={form.username}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, username: e.target.value })}
            />
          </label>
        </div>
        <div className="field-row">
          <label>
            <span>{t("Ask every (minutes)")}</span>
            <input
              type="number"
              min={settings?.min_poll ?? 5}
              max={settings?.max_poll ?? 1440}
              value={form.poll_minutes}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, poll_minutes: e.target.value })}
            />
          </label>
          <label className="inline-check">
            <input
              type="checkbox"
              checked={Boolean(form.verify_tls)}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, verify_tls: e.target.checked })}
            />
            <span>{t("Check the server certificate")}</span>
          </label>
        </div>
        <p className="hint">
          {settings?.password_set
            ? t("The service account password is set on the console host.")
            : `${t("Set the service account password in")} ${data?.password_env || "FC_VEEAM_PASSWORD"} ${t("on the console host. It is never stored here.")}`}
        </p>
        {canEdit && (
          <div className="inline-row">
            <button className="btn" disabled={busy}>
              <Save size={15} />
              {t("Save Veeam settings")}
            </button>
            <button className="btn secondary" type="button" disabled={busy} onClick={pollNow}>
              <RefreshCw size={15} />
              {t("Ask Veeam now")}
            </button>
          </div>
        )}
      </form>
      <h3 className="burst-alerts-title">{t("Jobs and their last result")}</h3>
      <p className="hint">
        {t("Jobs:")} {summary?.jobs ?? 0} · {t("failed:")} {summary?.failed ?? 0} ·{" "}
        {t("warning:")} {summary?.warning ?? 0} · {t("last read:")}{" "}
        {summary?.last_poll ? relative(summary.last_poll) : t("never")}
        {unknown.length ? ` · ${t("unrecognised fields:")} ${unknown.join(", ")}` : ""}
      </p>
      {rows.length ? (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>{t("JOB")}</th>
                <th>{t("TYPE")}</th>
                <th>{t("LAST RESULT")}</th>
                <th>{t("LAST RUN")}</th>
                <th>{t("TOOK")}</th>
                <th>{t("NEXT RUN")}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((job: any) => (
                <tr key={job.name}>
                  <td>
                    <b>{job.name}</b>
                  </td>
                  <td className="text-muted">{job.type || "-"}</td>
                  <td>{job.last_result}</td>
                  <td className="text-muted">{job.last_run || "-"}</td>
                  <td className="text-muted">
                    {job.duration_seconds ? `${Math.round(job.duration_seconds / 60)} min` : "-"}
                  </td>
                  <td className="text-muted">{job.next_run || "-"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="hint">{t("No Veeam jobs read yet.")}</p>
      )}
      <h3 className="burst-alerts-title">{t("Read a job report email")}</h3>
      <form
        className="settings-form"
        onSubmit={(e) => {
          e.preventDefault();
          void ingest();
        }}
      >
        <label>
          <span>{t("Subject")}</span>
          <input
            placeholder="[Failed] File servers nightly"
            value={report.subject}
            disabled={!canEdit}
            onChange={(e) => setReport({ ...report, subject: e.target.value })}
          />
        </label>
        <label>
          <span>{t("Report body")}</span>
          <textarea
            rows={5}
            placeholder={"Job name: File servers nightly\nJob status: Success\nDuration: 0:42:30"}
            value={report.body}
            disabled={!canEdit}
            onChange={(e) => setReport({ ...report, body: e.target.value })}
          />
        </label>
        {canEdit && (
          <div className="inline-row">
            <button className="btn secondary" disabled={busy}>
              <FileText size={15} />
              {t("Read this report")}
            </button>
          </div>
        )}
      </form>
    </section>
  );
}

function VerifyPanel() {
  const { t } = useLang();
  const [data, setData] = useState<any>(null);
  const [form, setForm] = useState<any>({ enabled: false, cadence_days: 90, folder: "FileGuard-Verification" });
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const result = await api("/verify");
      setData(result);
      setForm({
        enabled: Boolean(result.settings.enabled),
        cadence_days: result.settings.cadence_days,
        folder: result.settings.folder,
      });
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function save() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api("/verify", {
        method: "POST",
        body: JSON.stringify({
          enabled: Boolean(form.enabled),
          cadence_days: Number(form.cadence_days),
          folder: form.folder,
        }),
      });
      setNotice(t("Restore verification settings saved.", "تم حفظ إعدادات التحقق من الاستعادة."));
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function runNow() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api("/verify/run", { method: "POST", body: JSON.stringify({}) });
      setNotice(t("Verification requested. The file server picks it up on its next heartbeat.", "طُلب التحقق. يلتقطه خادم الملفات في نبضته التالية."));
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const canEdit = Boolean(data?.can_edit);
  const settings = data?.settings;
  const log = data?.log || [];
  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("Scheduled restore verification")}</h2>
          <p>
            {t("A copy nobody has restored is a promise, not evidence. On the cadence below the console asks the file server to bring one stored copy back into a verification folder, and records what came back. This is the log EHA-IMT-12 asks for.")}
          </p>
        </div>
        <RotateCcw size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {notice}
        </div>
      )}
      <form
        className="settings-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(form.enabled)}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
          />
          <span>{t("Verify a restore on a schedule")}</span>
        </label>
        <div className="field-row">
          <label>
            <span>{t("Every (days)")}</span>
            <input
              type="number"
              min={settings?.min_days ?? 7}
              max={settings?.max_days ?? 365}
              value={form.cadence_days}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, cadence_days: e.target.value })}
            />
          </label>
          <label>
            <span>{t("Folder beside the original to restore into")}</span>
            <input
              value={form.folder}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, folder: e.target.value })}
            />
          </label>
        </div>
        <p className="hint">
          {t("Last run:")} {settings?.last_run ? relative(settings.last_run) : t("never")}
          {settings?.last_result ? ` (${settings.last_result})` : ""} · {t("Next due:")}{" "}
          {settings?.next_due || t("switched off")}
          {settings?.waiting ? ` · ${t("one waiting for the file server")}` : ""}
        </p>
        {canEdit && (
          <div className="inline-row">
            <button className="btn" disabled={busy}>
              <Save size={15} />
              {t("Save verification settings")}
            </button>
            <button className="btn secondary" type="button" disabled={busy} onClick={runNow}>
              <RotateCcw size={15} />
              {t("Verify a restore now")}
            </button>
            <button className="btn secondary" type="button" disabled={busy} onClick={load}>
              <RefreshCw size={15} />
              {t("Reload")}
            </button>
          </div>
        )}
      </form>
      <h3 className="burst-alerts-title">{t("Verification log")}</h3>
      {log.length ? (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>{t("QUEUED")}</th>
                <th>{t("FINISHED")}</th>
                <th>{t("SERVER")}</th>
                <th>{t("FILE")}</th>
                <th>{t("RESULT")}</th>
              </tr>
            </thead>
            <tbody>
              {log.map((row: any) => (
                <tr key={row.id}>
                  <td className="text-muted">
                    <bdi dir="ltr">{row.queued_at}</bdi>
                  </td>
                  <td className="text-muted">{row.finished_at || "-"}</td>
                  <td>{row.server}</td>
                  <td className="text-muted">{row.path}</td>
                  <td>{row.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="hint">{t("No verification has run yet.")}</p>
      )}
    </section>
  );
}

function RetentionPanel() {
  const { t } = useLang();
  const [data, setData] = useState<any>(null);
  const [form, setForm] = useState<any>({ mode: "forever", days: 3650, record_paths: "" });
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const result = await api("/retention");
      setData(result);
      setForm({
        mode: result.settings.mode,
        days: result.settings.days || result.settings.record_floor_days,
        record_paths: (result.settings.record_paths || []).join("\n"),
      });
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function save() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api("/retention", {
        method: "POST",
        body: JSON.stringify({
          mode: form.mode,
          days: Number(form.days),
          record_paths: String(form.record_paths)
            .split("\n")
            .map((line: string) => line.trim())
            .filter(Boolean),
        }),
      });
      setData((current: any) => ({ ...current, settings: result.settings }));
      setNotice(t("Retention policy saved.", "تم حفظ سياسة الاستبقاء."));
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const canEdit = Boolean(data?.can_edit);
  const settings = data?.settings;
  const holding = settings?.record_folders_protected || [];
  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("How long recovery copies are kept")}</h2>
          <p>
            {t("The electronic medical record is kept and never disposed of, so keeping copies forever is the default. A period is for shares that hold no patient record, and a period shorter than the record floor is refused while a record folder is protected.")}
          </p>
        </div>
        <Archive size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {notice}
        </div>
      )}
      <form
        className="settings-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <div className="field-row">
          <label>
            <span>{t("Retention")}</span>
            <select
              value={form.mode}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, mode: e.target.value })}
            >
              <option value="forever">{t("Keep copies forever (records)")}</option>
              <option value="days">{t("Keep for a number of days (non-record shares)")}</option>
            </select>
          </label>
          <label>
            <span>{t("Days to keep")}</span>
            <input
              type="number"
              min={settings?.min_days ?? 365}
              max={settings?.max_days ?? 36500}
              value={form.days}
              disabled={!canEdit || form.mode !== "days"}
              onChange={(e) => setForm({ ...form, days: e.target.value })}
            />
          </label>
        </div>
        <label>
          <span>{t("Folders that hold medical records, one per line (a period below the floor is refused for these)")}</span>
          <textarea
            rows={3}
            placeholder={"D:\\Shares\\Medical Records"}
            value={form.record_paths}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, record_paths: e.target.value })}
          />
        </label>
        <p className="hint">
          {t("The shortest period a record folder may be given is")} {settings?.record_floor_days ?? 3650}{" "}
          {t("days. Copies stay in the worker's own repository on the file server; the console keeps only their metadata.")}
        </p>
        {holding.length > 0 && (
          <p className="hint">
            {t("Protected record folders:")} {holding.join(", ")}
          </p>
        )}
        {canEdit && (
          <div className="inline-row">
            <button className="btn" disabled={busy}>
              <Save size={15} />
              {t("Save retention policy")}
            </button>
            <button className="btn secondary" type="button" disabled={busy} onClick={load}>
              <RefreshCw size={15} />
              {t("Reload")}
            </button>
          </div>
        )}
      </form>
    </section>
  );
}

function GaharPanel() {
  const { t } = useLang();
  const [data, setData] = useState<any>(null);
  const [form, setForm] = useState<any>({ hospital_name: "", refs_text: "", period_days: 30 });
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const result = await api("/gahar");
      setData(result);
      setForm({
        hospital_name: result.settings.hospital_name,
        refs_text: (result.settings.policy_refs || []).join("\n"),
        period_days: result.settings.period_days,
      });
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function save() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api("/gahar", {
        method: "POST",
        body: JSON.stringify({
          hospital_name: form.hospital_name,
          policy_refs: String(form.refs_text)
            .split("\n")
            .map((line: string) => line.trim())
            .filter(Boolean),
          period_days: Number(form.period_days),
        }),
      });
      setData((current: any) => ({ ...current, settings: result.settings }));
      setNotice(t("GAHAR pack settings saved.", "تم حفظ إعدادات حزمة GAHAR."));
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const canEdit = Boolean(data?.can_edit);
  const preview = data?.preview;
  const sections = preview?.sections || [];
  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("GAHAR evidence pack")}</h2>
          <p>
            {t("One PDF for the accreditation survey: what FileGuard recorded in the period, standard by standard, with the hospital's policy reference on each page. It shows the record; it does not claim a standard is met.")}
          </p>
        </div>
        <FileText size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {notice}
        </div>
      )}
      <form
        className="settings-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <div className="inline-row">
          <label>
            <span>{t("Hospital name as it appears on the pack")}</span>
            <input
              type="text"
              value={form.hospital_name}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, hospital_name: e.target.value })}
            />
          </label>
          <label>
            <span>{t("Period the pack covers (days)")}</span>
            <input
              type="number"
              min={1}
              max={366}
              value={form.period_days}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, period_days: e.target.value })}
            />
          </label>
        </div>
        <label>
          <span>{t("Policy references, one per line as STANDARD=your reference (optional)")}</span>
          <textarea
            rows={4}
            placeholder={"IMT.05=QM-07\nIMT.06=QM-11\nQPI.10=IC-02"}
            value={form.refs_text}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, refs_text: e.target.value })}
          />
        </label>
        {canEdit && (
          <div className="inline-row">
            <button className="btn" disabled={busy}>
              <Save size={15} />
              {t("Save GAHAR pack settings")}
            </button>
            <a className="btn secondary" href={`/api/console/gahar/pdf?days=${form.period_days}`} download>
              <Download size={15} />
              {t("Download the pack (PDF)")}
            </a>
            <button className="btn secondary" type="button" disabled={busy} onClick={load}>
              <RefreshCw size={15} />
              {t("Reload")}
            </button>
          </div>
        )}
        <p className="text-muted">
          {t("The standards in the pack:")} {sections.map((s: any) => s.standard).join(", ") || "loading"}{t(". A policy reference is optional; without one the page says so rather than inventing a number.")}
        </p>
      </form>
      {sections.length > 0 && (
        <div className="table-scroll" style={{ marginTop: 12 }}>
          <table>
            <thead>
              <tr>
                <th>{t("STANDARD")}</th>
                <th>{t("WHAT IT ASKS")}</th>
                <th>{t("WHAT WILL BE PRINTED")}</th>
              </tr>
            </thead>
            <tbody>
              {sections.map((section: any) => (
                <tr key={section.standard}>
                  <td className="nowrap">
                    <strong>{section.standard}</strong>
                    <div className="text-muted">{section.ref || t("no policy ref")}</div>
                  </td>
                  <td className="text-muted">{section.asks}</td>
                  <td>
                    {section.metrics
                      .slice(0, 3)
                      .map((m: any) => `${m[0]}: ${m[1]}`)
                      .join(" · ")}
                    {section.metrics.length > 3 && ` · +${section.metrics.length - 3} more`}
                    <div className="text-muted">
                      {section.table_title.toLowerCase()} ({section.row_count})
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {preview && (
        <p className="text-muted" style={{ marginTop: 10 }}>
          {t("The next pack covers")} <bdi dir="ltr">{String(preview.since).slice(0, 10)}</bdi>{" "}
          {t("to", "إلى")} <bdi dir="ltr">{String(preview.generated).slice(0, 10)}</bdi>
          {t(", for", "، لمستشفى")} <bdi dir="auto">{preview.hospital}</bdi>.
        </p>
      )}
    </section>
  );
}

function ScanPanel() {
  const { t } = useLang();
  const [data, setData] = useState<any>(null);
  const [form, setForm] = useState<any>({
    enabled: true,
    interval_hours: 24,
    start_hour: 2,
    exclude_text: "",
  });
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const result = await api("/usage-settings");
      setData(result);
      setForm({
        enabled: result.settings.enabled,
        interval_hours: result.settings.interval_hours,
        start_hour: result.settings.start_hour,
        exclude_text: (result.settings.exclude_names || []).join("\n"),
      });
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function save() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api("/usage-settings", {
        method: "POST",
        body: JSON.stringify({
          enabled: form.enabled,
          interval_hours: Number(form.interval_hours),
          start_hour: Number(form.start_hour),
          exclude_names: String(form.exclude_text)
            .split("\n")
            .map((line: string) => line.trim())
            .filter(Boolean),
        }),
      });
      setData((current: any) => ({ ...current, settings: result.settings }));
      setForm((current: any) => ({
        ...current,
        exclude_text: (result.settings.exclude_names || []).join("\n"),
      }));
      setNotice(t("Scan schedule saved.", "تم حفظ موعد الفحص."));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const canEdit = Boolean(data?.can_edit);
  const scope = data?.scope || [];
  const scans = data?.scans || [];
  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("Share usage scan")}</h2>
          <p>
            {t("The file server counts files and space per account so the console can show who keeps what. It reads names, sizes and owners, never file contents, and it walks on its own schedule so a 25 TB share does not slow the watcher.")}
          </p>
        </div>
        <PieChart size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {notice}
        </div>
      )}
      <form
        className="settings-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(form.enabled)}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
          />
          <span>{t("Count share usage on a schedule")}</span>
        </label>
        <label>
          <span>{t("How often (hours, 1-168)")}</span>
          <input
            type="number"
            min={1}
            max={168}
            value={form.interval_hours}
            disabled={!canEdit}
            onChange={(e) =>
              setForm({ ...form, interval_hours: Number(e.target.value) })
            }
          />
        </label>
        <label>
          <span>{t("Not before (server hour, 0-23)")}</span>
          <input
            type="number"
            min={0}
            max={23}
            value={form.start_hour}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, start_hour: Number(e.target.value) })}
          />
        </label>
        <label>
          <span>{t("Folders to skip, one name per line (skipped at any depth)")}</span>
          <textarea
            rows={4}
            value={form.exclude_text}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, exclude_text: e.target.value })}
          />
        </label>
        {canEdit && (
          <div className="inline-row">
            <button className="btn" disabled={busy}>
              <Save size={15} />
              {t("Save scan settings")}
            </button>
            <button className="btn secondary" type="button" disabled={busy} onClick={load}>
              <RefreshCw size={15} />
              {t("Reload")}
            </button>
          </div>
        )}
        <p className="text-muted">
          {t("Scope follows the shares registered for monitoring:")} {scope.length} share
          {scope.length === 1 ? "" : "s"} {t("right now. Register or remove a share on the Shares page and the scan follows it; there is no second list to keep in step. A scan that cannot read every folder says so, and its totals cover what it could read.")}
        </p>
      </form>
      <div className="table-scroll" style={{ marginTop: 16 }}>
        <table>
          <thead>
            <tr>
              <th>{t("SERVER")}</th>
              <th>{t("LAST SCAN FINISHED")}</th>
              <th>{t("ACCOUNTS")}</th>
              <th>{t("FILES")}</th>
              <th>{t("SPACE")}</th>
            </tr>
          </thead>
          <tbody>
            {scans.map((scan: Row) => (
              <tr key={scan.id}>
                <td>{scan.device}</td>
                <td className="text-muted nowrap">{clock(scan.finished_at)}</td>
                <td>{Number(scan.owner_count).toLocaleString()}</td>
                <td>{Number(scan.file_count).toLocaleString()}</td>
                <td>{space(scan.byte_count)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!scans.length && (
        <p className="text-muted" style={{ marginTop: 12 }}>
          {t("No file server has reported a scan yet. The first one runs on the file server after its next heartbeat, inside the window above.")}
        </p>
      )}
    </section>
  );
}

function DirectoryPanel() {
  const { t } = useLang();
  const [data, setData] = useState<any>(null);
  const [form, setForm] = useState<any>(AD_DEFAULTS);
  const [groupDn, setGroupDn] = useState(""),
    [groupRole, setGroupRole] = useState("viewer");
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const result = await api("/ad");
      setData(result);
      setForm({ ...AD_DEFAULTS, ...result.settings });
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  function addGroup() {
    const dn = groupDn.trim();
    if (!dn) return;
    setForm({ ...form, group_map: { ...form.group_map, [dn]: groupRole } });
    setGroupDn("");
  }
  async function save() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api("/ad", { method: "POST", body: JSON.stringify(form) });
      setData((current: any) => ({ ...current, settings: result.settings }));
      setForm({ ...AD_DEFAULTS, ...result.settings });
      setNotice(t("Directory settings saved.", "تم حفظ إعدادات الدليل."));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const canEdit = Boolean(data?.can_edit);
  const groups: [string, string][] = Object.entries(
    (form.group_map || {}) as Record<string, string>,
  );
  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{t("Directory sign-in")}</h2>
          <p>
            {t("People sign in with their Active Directory account over the connection you configure below, LDAPS by default. Their groups decide the console role. Local accounts keep working, so a broken directory never locks you out.")}
          </p>
        </div>
        <UserCheck size={22} />
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {notice}
        </div>
      )}
      <form
        className="settings-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <label className="inline-check">
          <input
            type="checkbox"
            checked={Boolean(form.enabled)}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
          />
          <span>{t("Accept directory sign-in")}</span>
        </label>
        <label>
          <span>{t("Server")}</span>
          <input
            value={form.server}
            placeholder="dc01.hospital.local"
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, server: e.target.value })}
          />
        </label>
        <label>
          <span>{t("Port and encryption")}</span>
          <span className="inline-row">
            <input
              type="number"
              min={1}
              max={65535}
              value={form.port}
              disabled={!canEdit}
              onChange={(e) => setForm({ ...form, port: Number(e.target.value) })}
            />
            <select
              value={form.transport}
              disabled={!canEdit}
              onChange={(e) => {
                const transport = e.target.value;
                setForm({
                  ...form,
                  transport,
                  port: TRANSPORT_PORTS[transport] ?? form.port,
                  plaintext_acknowledged:
                    transport === "ldap" ? form.plaintext_acknowledged : false,
                });
              }}
            >
              <option value="ldaps">{t("LDAPS (636)")}</option>
              <option value="starttls">{t("StartTLS (389)")}</option>
              <option value="ldap">{t("Plain LDAP (389, unencrypted)")}</option>
            </select>
          </span>
        </label>
        {form.transport === "ldap" && (
          <div className="plaintext-warning" role="alert">
            <ShieldAlert size={18} />
            <div>
              <b>{t("Plain LDAP sends the bind password across the network unencrypted.")}</b>
              <p>
                {t("Anyone on the path between this console and the domain controller can read the service account password and the password of every person who signs in. Use it only on an isolated management network, and only while a certificate is being sorted out. LDAPS on 636 is the default for this reason.")}
              </p>
              <label className="inline-check">
                <input
                  type="checkbox"
                  checked={Boolean(form.plaintext_acknowledged)}
                  disabled={!canEdit}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      plaintext_acknowledged: e.target.checked,
                    })
                  }
                />
                <span>
                  {t("I understand the risk and want plain LDAP anyway. This choice is written to the audit trail.")}
                </span>
              </label>
            </div>
          </div>
        )}
        <label>
          <span>{t("Base DN")}</span>
          <input
            value={form.base_dn}
            placeholder={t("DC=hospital,DC=local")}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, base_dn: e.target.value })}
          />
        </label>
        <label>
          <span>{t("Service account bind DN (read-only)")}</span>
          <input
            value={form.bind_dn}
            placeholder={t("CN=svc-fileguard,OU=Service,DC=hospital,DC=local")}
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, bind_dn: e.target.value })}
          />
        </label>
        <label>
          <span>{t("CA certificate file (optional, for a private CA)")}</span>
          <input
            value={form.ca_cert_file}
            placeholder="/etc/ssl/certs/hospital-ca.pem"
            disabled={!canEdit}
            onChange={(e) => setForm({ ...form, ca_cert_file: e.target.value })}
          />
        </label>
        <p className="text-muted">
          {t("The service account password is read from")} <code>{t("FC_LDAP_PASSWORD")}</code> {t("in the console's environment, never from this page.")}{" "}
          {data?.settings.bind_password_set
            ? t("It is set on this server.")
            : t("It is not set yet, so directory sign-in cannot bind.")}
        </p>
        <div>
          <span className="field-label">{t("Groups and the role they grant")}</span>
          <div className="ext-list" style={{ padding: "8px 0 0" }}>
            {groups.length === 0 && (
              <span className="text-muted">{t("No group is mapped yet.")}</span>
            )}
            {groups.map(([dn, role]) => (
              <span className="ext-chip" key={dn} title={dn}>
                {role}: {dn.split(",")[0].replace(/^CN=/i, "")}
                {canEdit && (
                  <button
                    type="button"
                    aria-label={`Remove ${dn}`}
                    onClick={() => {
                      const next = { ...form.group_map };
                      delete next[dn];
                      setForm({ ...form, group_map: next });
                    }}
                  >
                    <X size={12} />
                  </button>
                )}
              </span>
            ))}
          </div>
          {canEdit && (
            <div className="purge-form extension-add">
              <input
                aria-label={t("Group distinguished name")}
                placeholder={t("CN=FileGuard-IT,OU=Groups,DC=hospital,DC=local")}
                value={groupDn}
                onChange={(e) => setGroupDn(e.target.value)}
              />
              <select
                aria-label={t("Role for this group")}
                value={groupRole}
                onChange={(e) => setGroupRole(e.target.value)}
              >
                {(data?.roles || ["viewer", "approver", "admin"]).map((role: string) => (
                  <option key={role} value={role}>
                    {role}
                  </option>
                ))}
              </select>
              <button className="btn secondary" type="button" onClick={addGroup}>
                <Plus size={15} />
                {t("Add group")}
              </button>
            </div>
          )}
        </div>
        {canEdit && (
          <div>
            <button
              className="btn"
              disabled={
                busy ||
                (form.transport === "ldap" && !form.plaintext_acknowledged)
              }
            >
              <Save size={15} />
              {t("Save directory settings")}
            </button>
          </div>
        )}
        <p className="text-muted">
          {t("LDAPS on 636 is the default. StartTLS upgrades a 389 connection before the bind. An account whose groups map to nothing is refused and the attempt is audited.")}
        </p>
      </form>
    </section>
  );
}


/**
 * The page is thirty-three panels long, so it carries its own index.
 *
 * The panels are sections of one page, each with its own heading; this reads those headings after
 * the page renders and turns them into a sticky index. It adds nothing to a panel and works in
 * either language, because it uses the heading the panel already renders.
 */
function SettingsNav() {
  const { t, lang } = useLang();
  const [sections, setSections] = useState<{ id: string; label: string }[]>([]);
  const [active, setActive] = useState("");

  useEffect(() => {
    const collect = () => {
      const found: { id: string; label: string }[] = [];
      document.querySelectorAll("section.panel").forEach((panel, index) => {
        const heading = panel.querySelector("h2");
        if (!heading) return;
        const id = `settings-section-${index}`;
        panel.id = id;
        found.push({ id, label: heading.textContent || "" });
      });
      setSections(found);
    };
    const first = window.setTimeout(collect, 60);
    const second = window.setTimeout(collect, 600);
    return () => {
      window.clearTimeout(first);
      window.clearTimeout(second);
    };
  }, [lang]);

  if (sections.length < 4) return null;

  function go(id: string) {
    setActive(id);
    const target = document.getElementById(id);
    if (target) target.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  return (
    <nav
      aria-label={t("Settings sections", "أقسام الإعدادات")}
      style={{
        position: "sticky",
        top: 0,
        zIndex: 3,
        marginBottom: 16,
        padding: "10px 12px",
        borderRadius: 12,
        background: "var(--surface, #fff)",
        border: "1px solid rgba(0,0,0,0.08)",
        boxShadow: "0 6px 18px rgba(0,0,0,0.06)",
      }}
    >
      <div
        style={{
          display: "flex",
          gap: 8,
          overflowX: "auto",
          paddingBottom: 2,
          scrollbarWidth: "thin",
        }}
      >
        {sections.map((section) => {
          const current = section.id === active;
          return (
            <button
              key={section.id}
              type="button"
              onClick={() => go(section.id)}
              style={{
                whiteSpace: "nowrap",
                fontSize: 13,
                padding: "6px 12px",
                borderRadius: 999,
                cursor: "pointer",
                border: current ? "1px solid var(--primary, #8a1c4a)" : "1px solid rgba(0,0,0,0.12)",
                background: current ? "var(--primary, #8a1c4a)" : "transparent",
                color: current ? "#fff" : "inherit",
              }}
            >
              {section.label}
            </button>
          );
        })}
      </div>
    </nav>
  );
}

export default function Settings({ session }: { session: any }) {
  const { t } = useLang();
  const [data, setData] = useState<any>(null);
  const [draft, setDraft] = useState<{ include: string[]; exclude: string[] }>({
    include: [],
    exclude: [],
  });
  const [error, setError] = useState(""),
    [saved, setSaved] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const result = await api("/worker-settings");
      setData(result);
      setDraft({
        include: result.settings.include_extensions,
        exclude: result.settings.exclude_extensions,
      });
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function save() {
    setBusy(true);
    setError("");
    setSaved("");
    try {
      const result = await api("/worker-settings", {
        method: "POST",
        body: JSON.stringify({
          include_extensions: draft.include,
          exclude_extensions: draft.exclude,
        }),
      });
      setData((current: any) => ({ ...current, ...result }));
      setDraft({
        include: result.settings.include_extensions,
        exclude: result.settings.exclude_extensions,
      });
      setSaved(
        `Saved as version ${result.settings.version}. Connected workers pick it up on their next heartbeat.`,
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const canEdit = Boolean(data?.can_edit);
  const changed =
    data &&
    (JSON.stringify(draft.include) !== JSON.stringify(data.settings.include_extensions) ||
      JSON.stringify(draft.exclude) !== JSON.stringify(data.settings.exclude_extensions));
  const agents: Row[] = data?.agents || [];
  const pending = agents.filter((agent) => agent.online && !agent.applied).length;

  return (
    <>
      <div className="page-heading">
        <div>
          <div className="eyebrow">{t("SETTINGS")}</div>
          <h1>{t("Settings")}</h1>
          <p>
            {t("What the workers protect and how you sign in. Changes are recorded in the audit trail.")}
          </p>
        </div>
        <button className="btn secondary" onClick={load} disabled={busy}>
          <RefreshCw size={15} className={busy ? "spin" : ""} />
          {t("Refresh")}
        </button>
      </div>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {saved && (
        <div className="purge-notice" role="status">
          <Check size={16} /> {saved}
        </div>
      )}

      <SettingsNav />

      <section className="panel">
        <div className="panel-heading">
          <div>
            <h2>{t("File types the workers protect")}</h2>
            <p>
              {t("Everything is captured and recoverable except the excluded types. A type that is skipped here is counted in the agent status and never reported as a fault.")}
              {data?.settings.configured
                ? t(" These lists replace anything written in a worker profile.")
                : t(" No lists have been saved yet, so workers use their local profile.")}
            </p>
          </div>
          <ShieldCheck size={22} />
        </div>

        <ExtensionList
          title={t("Always skipped")}
          description={t("Video by default: it is most of the bytes on a mixed share and rarely needs per-file restore. Remove an entry to protect that type.")}
          values={draft.exclude}
          editable={canEdit}
          placeholder={t("Add a type to skip, e.g. .iso")}
          onChange={(exclude) => setDraft({ ...draft, exclude })}
        />
        <ExtensionList
          title={t("Only these types (optional)")}
          description={t("Leave empty to protect every type that is not skipped. If you list types here, everything else is skipped as well.")}
          values={draft.include}
          editable={canEdit}
          placeholder={t("Add a type to protect, e.g. .csv")}
          onChange={(include) => setDraft({ ...draft, include })}
        />

        {canEdit ? (
          <>
            <div className="purge-form">
              <button
                className="btn secondary"
                type="button"
                disabled={busy || !data}
                onClick={() =>
                  setDraft({
                    include: data.settings.default_include,
                    exclude: data.settings.default_exclude,
                  })
                }
              >
                <RotateCcw size={15} />
                {t("Restore defaults")}
              </button>
              <button className="btn" disabled={busy || !changed} onClick={save}>
                <Save size={15} />
                {t("Save to workers")}
              </button>
            </div>
            <p className="text-muted" style={{ marginTop: 10 }}>
              {t("Applied on the next heartbeat, usually within seconds; no restart and no config file edit. A file captured before the change keeps its stored versions. The size limit stays in each worker's local profile.")}
            </p>
          </>
        ) : (
          <p className="text-muted" style={{ marginTop: 14 }}>
            {t("Your role is read-only. An approver or an administrator can change these lists.")}
          </p>
        )}

        <div className="recovery-table-scroll" style={{ marginTop: 18 }}>
          <table className="recovery-table">
            <thead>
              <tr>
                <th>{t("Worker")}</th>
                <th>{t("State")}</th>
                <th>{t("Running version")}</th>
                <th>{t("Reported")}</th>
              </tr>
            </thead>
            <tbody>
              {agents.map((agent) => (
                <tr key={agent.device}>
                  <td>
                    <code>{agent.device}</code>
                  </td>
                  <td>
                    <span className={`badge ${agent.online ? "green" : "orange"}`}>
                      {agent.online ? t("online", "متصل") : t("offline", "غير متصل")}
                    </span>
                  </td>
                  <td>
                    {agent.config_version === null
                      ? "local profile"
                      : `v${agent.config_version}`}
                    {agent.online && !agent.applied && (
                      <small className="recovery-message">{t("update on next heartbeat")}</small>
                    )}
                  </td>
                  <td>{relative(agent.reported_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {agents.length === 0 && (
          <div className="recovery-empty">
            <ShieldCheck size={28} />
            <h3>{t("No workers have reported yet")}</h3>
            <p>
              {t("Install the recovery worker on the file server; it appears here after its first heartbeat.")}
            </p>
          </div>
        )}
        {pending > 0 && (
          <p className="text-muted" style={{ marginTop: 10 }}>
            {pending} {pending === 1 ? t("connected worker is", "عامل متصل") : t("connected workers are", "عوامل متصلة")} {t("still on the previous lists.")}
          </p>
        )}
      </section>

      <DirectoryPanel />

      <AlertsPanel />

      <BurstPanel />

      <ResponsePanel />

      <LockdownPanel />

      <SignalsPanel />

      <WhatsAppPanel />

      <AfterHoursPanel />

      <RemovablePanel />

      <SensitivePanel />

      <GaharPanel />

      <RetentionPanel />

      <VerifyPanel />

      <VeeamPanel />

      <EnrollmentPanel />

      <RepositoryPanel />

      <OffsitePanel />

      <SophosPanel />

      <AdHygienePanel />

      <AdAlertsPanel />

      <SnoopPanel />

      <AttendancePanel />

      <RestorePanel />

      <DrillPanel />

      <BaselinePanel />

      <TwoFactorPanel session={session} />

      <ManagementPanel />

      <CanaryPanel />

      <ScanPanel />

      <ReportPanel />

      <DigestPanel />

      <section className="panel">
        <div className="panel-heading">
          <div>
            <h2>{t("My account")}</h2>
            <p>
              {t("Signed in as")} <code>{session.user}</code> · {session.role}{t(". Changing your password is recorded in the audit trail; the password itself is not.")}
            </p>
          </div>
          <KeyRound size={22} />
        </div>
        <ChangePasswordForm />
      </section>
    </>
  );
}
