import { useCallback, useEffect, useState } from "react";
import {
  Check,
  KeyRound,
  Plus,
  RefreshCw,
  RotateCcw,
  Save,
  ShieldCheck,
  X,
} from "lucide-react";
import { api, relative, type Row } from "./api";

/** Set or change your own password. The current one is always required. */
export function ChangePasswordForm({ onDone }: { onDone?: () => void }) {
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
          <Check size={16} /> Your password was changed. Use the new one next time you
          sign in.
        </div>
      )}
      <label>
        <span>Current password</span>
        <input
          type="password"
          autoComplete="current-password"
          value={form.current_password}
          onChange={(e) => setForm({ ...form, current_password: e.target.value })}
          required
        />
      </label>
      <label>
        <span>New password (at least 12 characters)</span>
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
        <span>Confirm the new password</span>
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
          Save password
        </button>
      </div>
    </form>
  );
}

/** First sign-in with a generated password: nothing else opens until it is replaced. */
export function PasswordGate({ session, onDone }: { session: any; onDone: () => void }) {
  return (
    <div className="password-gate">
      <section className="panel">
        <div className="panel-heading">
          <div>
            <div className="eyebrow">FIRST SIGN-IN</div>
            <h2>Set your own password</h2>
            <p>
              <strong>{session.user}</strong> signed in with a generated password. It
              was shown once to whoever created the account, so replace it before you
              use the console.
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
        {values.length === 0 && <span className="text-muted">Nothing listed.</span>}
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
            Add
          </button>
        </div>
      )}
    </div>
  );
}

export default function Settings({ session }: { session: any }) {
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
          <div className="eyebrow">SETTINGS</div>
          <h1>Settings</h1>
          <p>
            What the workers protect and how you sign in. Changes are recorded in the
            audit trail.
          </p>
        </div>
        <button className="btn secondary" onClick={load} disabled={busy}>
          <RefreshCw size={15} className={busy ? "spin" : ""} />
          Refresh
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

      <section className="panel">
        <div className="panel-heading">
          <div>
            <h2>File types the workers protect</h2>
            <p>
              Everything is captured and recoverable except the excluded types. A type
              that is skipped here is counted in the agent status and never reported as a
              fault.
              {data?.settings.configured
                ? " These lists replace anything written in a worker profile."
                : " No lists have been saved yet, so workers use their local profile."}
            </p>
          </div>
          <ShieldCheck size={22} />
        </div>

        <ExtensionList
          title="Always skipped"
          description="Video by default: it is most of the bytes on a mixed share and rarely needs per-file restore. Remove an entry to protect that type."
          values={draft.exclude}
          editable={canEdit}
          placeholder="Add a type to skip, e.g. .iso"
          onChange={(exclude) => setDraft({ ...draft, exclude })}
        />
        <ExtensionList
          title="Only these types (optional)"
          description="Leave empty to protect every type that is not skipped. If you list types here, everything else is skipped as well."
          values={draft.include}
          editable={canEdit}
          placeholder="Add a type to protect, e.g. .csv"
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
                Restore defaults
              </button>
              <button className="btn" disabled={busy || !changed} onClick={save}>
                <Save size={15} />
                Save to workers
              </button>
            </div>
            <p className="text-muted" style={{ marginTop: 10 }}>
              Applied on the next heartbeat, usually within seconds; no restart and no
              config file edit. A file captured before the change keeps its stored
              versions. The size limit stays in each worker's local profile.
            </p>
          </>
        ) : (
          <p className="text-muted" style={{ marginTop: 14 }}>
            Your role is read-only. An approver or an administrator can change these
            lists.
          </p>
        )}

        <div className="recovery-table-scroll" style={{ marginTop: 18 }}>
          <table className="recovery-table">
            <thead>
              <tr>
                <th>Worker</th>
                <th>State</th>
                <th>Running version</th>
                <th>Reported</th>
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
                      {agent.online ? "online" : "offline"}
                    </span>
                  </td>
                  <td>
                    {agent.config_version === null
                      ? "local profile"
                      : `v${agent.config_version}`}
                    {agent.online && !agent.applied && (
                      <small className="recovery-message">update on next heartbeat</small>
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
            <h3>No workers have reported yet</h3>
            <p>
              Install the recovery worker on the file server; it appears here after its
              first heartbeat.
            </p>
          </div>
        )}
        {pending > 0 && (
          <p className="text-muted" style={{ marginTop: 10 }}>
            {pending} connected {pending === 1 ? "worker is" : "workers are"} still on
            the previous lists.
          </p>
        )}
      </section>

      <section className="panel">
        <div className="panel-heading">
          <div>
            <h2>My account</h2>
            <p>
              Signed in as <code>{session.user}</code> · {session.role}. Changing your
              password is recorded in the audit trail; the password itself is not.
            </p>
          </div>
          <KeyRound size={22} />
        </div>
        <ChangePasswordForm />
      </section>
    </>
  );
}
