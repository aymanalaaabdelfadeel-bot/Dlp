import { useCallback, useEffect, useState } from "react";
import { Download, Search, Timer } from "lucide-react";
import { api, clock, type Row } from "./api";
import { useLang } from "./lang";

const tone: Record<string, string> = {
  files: "blue",
  recovery: "purple",
  alerts: "orange",
  responses: "orange",
  restores: "green",
  directory: "purple",
  console: "blue",
};

export default function Timeline() {
  const { t } = useLang();
  const [subject, setSubject] = useState("");
  const [hours, setHours] = useState(24);
  const [rows, setRows] = useState<Row[]>([]);
  const [summary, setSummary] = useState<any>(null);
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [asked, setAsked] = useState("");

  const load = useCallback(async (who: string, over: number) => {
    if (!who.trim()) {
      setRows([]);
      setSummary(null);
      setText("");
      setAsked("");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const value = await api(`/timeline?subject=${encodeURIComponent(who.trim())}&hours=${over}`);
      setRows(value.rows || []);
      setSummary(value.summary || null);
      setText(value.text || "");
      setAsked(who.trim());
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    // A link from a device or an alert can carry the name, so the page opens on the timeline itself.
    const fromLink = new URLSearchParams(window.location.search).get("subject");
    if (fromLink) {
      setSubject(fromLink);
      void load(fromLink, hours);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (asked) void load(asked, hours);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hours]);

  function download() {
    const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `fileguard-timeline-${asked.replace(/[^a-z0-9]+/gi, "-").toLowerCase()}.txt`;
    link.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>{t("Forensic timeline")}</h1>
          <p>
            {t("One account or one machine, everything FileGuard knows about it in the order it happened: file activity, recovery copies, alerts, responses, restores, directory changes and console actions. Every line names its source, so nothing here is taken on trust.")}
          </p>
        </div>
        <Timer size={26} />
      </header>

      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}

      <section className="panel">
        <form
          className="settings-form timeline-search"
          onSubmit={(e) => {
            e.preventDefault();
            void load(subject, hours);
          }}
        >
          <label>
            {t("Account or machine")}
            <input
              value={subject}
              placeholder="NILEHOPE\\ahmed or HOSP-FS01"
              onChange={(e) => setSubject(e.target.value)}
            />
          </label>
          <label>
            {t("Period")}
            <select value={hours} onChange={(e) => setHours(Number(e.target.value))}>
              <option value={6}>{t("last 6 hours")}</option>
              <option value={24}>{t("last 24 hours")}</option>
              <option value={72}>{t("last 3 days")}</option>
              <option value={168}>{t("last 7 days")}</option>
              <option value={720}>{t("last 30 days")}</option>
            </select>
          </label>
          <div className="form-actions">
            <button className="btn" disabled={busy}>
              <Search size={15} /> {t("Build the timeline")}
            </button>
            {text && (
              <button type="button" className="btn ghost" onClick={download}>
                <Download size={15} /> {t("Save as a text file")}
              </button>
            )}
          </div>
        </form>
        {summary && (
          <p className="muted">
            {summary.total} {t("entries for")} {summary.subject}
            {summary.total ? ` · ${String(summary.first).slice(0, 16)} → ${String(summary.last).slice(0, 16)}` : ""}
          </p>
        )}
      </section>

      {rows.length > 0 && (
        <section className="panel">
          <ol className="timeline-list">
            {rows.map((row, index) => (
              <li key={`${row.ts}-${index}`}>
                <span className="timeline-time">{clock(row.ts)}</span>
                <span className={`badge ${tone[row.source] || "blue"}`}>{t(row.source)}</span>
                <span className="timeline-body">
                  <strong>{row.summary}</strong>
                  {row.detail ? <small className="muted"> {row.detail}</small> : null}
                </span>
              </li>
            ))}
          </ol>
        </section>
      )}
      {asked && !busy && rows.length === 0 && (
        <section className="panel">
          <div className="recovery-empty">
            {t("Nothing recorded for this name in the period. A name that appears in FileGuard is written the way the agent saw it, so try the domain prefix or the machine name.")}
          </div>
        </section>
      )}
    </div>
  );
}
