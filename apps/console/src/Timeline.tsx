import { AUDIT_ACTION, AUDIT_OUTCOME } from "./auditActions";
import { useCallback, useEffect, useState } from "react";
import { Download, Search, Timer } from "lucide-react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import MenuItem from "@mui/material/MenuItem";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { api, clock, type Row } from "./api";
import { useLang } from "./lang";

const SOURCE: Record<string, [string, string, "info" | "secondary" | "warning" | "success"]> = {
  files: ["Files", "الملفات", "info"],
  recovery: ["Recovery", "نسخ الاستعادة", "secondary"],
  alerts: ["Alerts", "التنبيهات", "warning"],
  responses: ["Responses", "الاستجابات", "warning"],
  restores: ["Restores", "الاستعادات", "success"],
  directory: ["Directory", "الدليل", "secondary"],
  console: ["Console", "اللوحة", "info"],
};

const PERIODS = [6, 24, 72, 168, 720];

export const FILE_ACTION: Record<string, [string, string]> = {
  Delete: ["Deleted", "حذف"],
  Write: ["Wrote", "كتابة"],
  Rename: ["Renamed", "إعادة تسمية"],
  Read: ["Read", "قراءة"],
  Create: ["Created", "إنشاء"],
  Move: ["Moved", "نقل"],
  Modify: ["Modified", "تعديل"],
  SetSecurity: ["Changed permissions", "تغيير صلاحيات"],
};

const RECOVERY: Record<string, [string, string]> = {
  version_captured: ["Copy stored", "نسخة محفوظة"],
  delete_observed: ["Deletion seen", "رُصد حذف"],
  restored: ["Restored", "استُعيد"],
  restore_failed: ["Restore failed", "فشلت الاستعادة"],
  restore_conflict: ["Restore conflict", "تعارض في الاستعادة"],
};

const RESTORE_STATE: Record<string, [string, string]> = {
  pending: ["Queued", "في الانتظار"],
  awaiting_approval: ["Waiting for approval", "بانتظار موافقة"],
  done: ["Restored", "تمت"],
  failed: ["Failed", "فشلت"],
  rejected: ["Refused", "مرفوضة"],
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

  function period(value: number) {
    return {
      6: t("last 6 hours", "آخر ٦ ساعات"),
      24: t("last 24 hours", "آخر ٢٤ ساعة"),
      72: t("last 3 days", "آخر ٣ أيام"),
      168: t("last 7 days", "آخر ٧ أيام"),
      720: t("last 30 days", "آخر ٣٠ يوماً"),
    }[value];
  }

  // The API sends the facts behind each line; the sentence is written here, in the console's language.
  function describe(row: Row): { title: string; detail: string } {
    const join = (value: unknown) => (value === null || value === undefined ? "" : String(value));
    if (row.source === "files" && row.action)
      return {
        title: `${t(FILE_ACTION[row.action]?.[0] || row.action, FILE_ACTION[row.action]?.[1])} ${join(row.file)}`.trim(),
        detail: `${t("by", "بواسطة")} ${join(row.user) || t("unknown", "غير معروف")} ${t("on", "على")} ${join(row.device)}`.trim(),
      };
    if (row.source === "recovery" && row.path !== undefined)
      return {
        title: `${t(RECOVERY[row.kind]?.[0] || row.kind, RECOVERY[row.kind]?.[1])}: ${join(row.path)}`,
        detail: join(row.message),
      };
    if (row.source === "restores" && row.path !== undefined)
      return {
        title: `${t("Restore of", "استعادة")} ${join(row.path)}: ${t(RESTORE_STATE[row.status]?.[0] || row.status, RESTORE_STATE[row.status]?.[1])}`,
        detail: `${t("asked for by", "طلبها")} ${join(row.requested_by)}${
          row.decided_by ? `${t(", decided by", "، وقررها")} ${join(row.decided_by)}` : ""
        }`,
      };
    if (row.source === "responses")
      return {
        title: `${t("Response on", "استجابة على")} ${join(row.device)}: ${t("account", "الحساب")} ${join(row.account)}`,
        detail: `${join(row.file_count)} ${t("file(s)", "ملفاً")} · SMB ${join(row.smb_state)} · AD ${join(row.ad_state)} · ${t("first file", "أول ملف")} ${join(row.trigger_file)}`,
      };
    if (row.source === "directory")
      return {
        title: `${join(row.actor) || t("unknown", "غير معروف")} ${t("changed", "غيّر")} ${join(row.target) || t("unknown", "غير معروف")}`,
        detail: `${join(row.note)}${row.alerted ? ` · ${t("alerted", "أُرسل تنبيه")}` : ` · ${t("stored only", "مخزّن فقط")}`}`,
      };
    if (row.source === "console") {
      // The trail stores the action code; the sentence names it in the console's language.
      const label = AUDIT_ACTION[row.action];
      return {
        title: `${t(label?.[0] || row.action, label?.[1])}${row.target ? `: ${join(row.target)}` : ""}`,
        detail: row.outcome
          ? t(AUDIT_OUTCOME[row.outcome]?.[0] || row.outcome, AUDIT_OUTCOME[row.outcome]?.[1])
          : "",
      };
    }
    if (row.source === "alerts")
      return {
        title: join(row.text) || join(row.summary),
        detail: row.acknowledged_by
          ? `${t("acknowledged by", "أقرّه")} ${join(row.acknowledged_by)}`
          : t("not acknowledged", "لم يُقرّ"),
      };
    return { title: join(row.summary), detail: join(row.detail) };
  }

  return (
    <Box>
      <Stack
        direction={{ xs: "column", sm: "row" }}
        spacing={2}
        alignItems={{ xs: "flex-start", sm: "flex-end" }}
        sx={{ mb: 3 }}
      >
        <Box sx={{ flex: 1 }}>
          <Typography variant="overline" sx={{ color: "primary.main" }}>
            {t("ONE NAME, ONE STORY", "اسم واحد وقصة واحدة")}
          </Typography>
          <Typography variant="h1" component="h1" sx={{ mt: 0.5 }}>
            {t("Forensic timeline", "الخط الزمني الجنائي")}
          </Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
            {t(
              "One account or one machine, everything FileGuard knows about it in the order it happened: file activity, recovery copies, alerts, responses, restores, directory changes and console actions. Every line names its source, so nothing here is taken on trust.",
              "حساب واحد أو جهاز واحد، كل ما تعرفه FileGuard عنه بترتيب حدوثه: نشاط الملفات ونسخ الاستعادة والتنبيهات والاستجابات والاستعادات وتغييرات الدليل وإجراءات اللوحة. كل سطر يذكر مصدره، فلا شيء هنا مأخوذ على الثقة.",
            )}
          </Typography>
        </Box>
        <Box sx={{ color: "primary.main", display: "flex", pb: 0.5 }}>
          <Timer size={26} />
        </Box>
      </Stack>

      {error && (
        <Alert severity="error" sx={{ mb: 2 }} role="alert">
          {error}
        </Alert>
      )}

      <Paper variant="outlined" sx={{ p: 2, mb: 2, borderRadius: 3 }}>
        <Box
          component="form"
          onSubmit={(e) => {
            e.preventDefault();
            void load(subject, hours);
          }}
          sx={{
            display: "grid",
            gridTemplateColumns: { xs: "1fr", md: "1.6fr 1fr auto" },
            gap: 1.5,
            alignItems: "start",
          }}
        >
          <TextField
            label={t("Account or machine", "الحساب أو الجهاز")}
            value={subject}
            placeholder="NILEHOPE\\ahmed or HOSP-FS01"
            onChange={(e) => setSubject(e.target.value)}
            slotProps={{ htmlInput: { dir: "auto" } }}
          />
          <TextField
            select
            label={t("Period", "المدة")}
            value={hours}
            onChange={(e) => setHours(Number(e.target.value))}
          >
            {PERIODS.map((value) => (
              <MenuItem key={value} value={value}>
                {period(value)}
              </MenuItem>
            ))}
          </TextField>
          <Stack direction="row" spacing={1} sx={{ flexWrap: "wrap", gap: 1 }}>
            <Button type="submit" variant="contained" disabled={busy} startIcon={<Search size={15} />} sx={{ minHeight: 40 }}>
              {t("Build the timeline", "أنشئ الخط الزمني")}
            </Button>
            {text && (
              <Button type="button" variant="outlined" onClick={download} startIcon={<Download size={15} />} sx={{ minHeight: 40 }}>
                {t("Save as a text file", "حفظ كملف نصي")}
              </Button>
            )}
          </Stack>
        </Box>
        {summary && (
          <Typography variant="caption" sx={{ display: "block", mt: 1.5 }}>
            <bdi dir="auto">{summary.total}</bdi> {t("entries for", "سجلاً لـ")}{" "}
            <bdi dir="auto">{summary.subject}</bdi>
            {summary.total ? ` · ${clock(summary.first)} → ${clock(summary.last)}` : ""}
          </Typography>
        )}
      </Paper>

      {rows.length > 0 && (
        <Paper variant="outlined" sx={{ p: 2, borderRadius: 3 }}>
          <Box component="ol" sx={{ listStyle: "none", m: 0, p: 0 }}>
            {rows.map((row, index) => {
              const source = SOURCE[row.source] || [row.source, row.source, "info"];
              const line = describe(row);
              return (
                <Box
                  component="li"
                  key={`${row.ts}-${index}`}
                  sx={{
                    display: "grid",
                    gridTemplateColumns: { xs: "1fr", sm: "132px 132px 1fr" },
                    gap: { xs: 0.5, sm: 1.5 },
                    alignItems: "baseline",
                    py: 1.25,
                    borderBottom: "1px solid",
                    borderColor: "divider",
                    "&:last-of-type": { borderBottom: 0 },
                  }}
                >
                  <Typography variant="caption" sx={{ whiteSpace: "nowrap" }}>
                    {clock(row.ts)}
                  </Typography>
                  <Box>
                    <Chip size="small" variant="outlined" color={source[2]} label={t(source[0], source[1])} />
                  </Box>
                  <Box sx={{ minWidth: 0 }}>
                    <Typography variant="body2" sx={{ fontWeight: 600 }}>
                      <bdi dir="auto">{line.title}</bdi>
                    </Typography>
                    {line.detail ? (
                      <Typography variant="caption" sx={{ display: "block" }}>
                        <bdi dir="auto">{line.detail}</bdi>
                      </Typography>
                    ) : null}
                  </Box>
                </Box>
              );
            })}
          </Box>
        </Paper>
      )}

      {asked && !busy && rows.length === 0 && (
        <Paper variant="outlined" sx={{ p: 4, borderRadius: 3, textAlign: "center" }}>
          <Timer size={26} color="#7c7280" />
          <Typography variant="h4" component="h2" sx={{ mt: 1 }}>
            {t("Nothing recorded for this name", "لا سجلات بهذا الاسم")}
          </Typography>
          <Typography variant="body2" color="text.secondary">
            {t(
              "A name that appears in FileGuard is written the way the agent saw it, so try the domain prefix or the machine name.",
              "الاسم داخل FileGuard مكتوب كما رآه العميل، فجرّب بادئة الدومين أو اسم الجهاز.",
            )}
          </Typography>
        </Paper>
      )}
    </Box>
  );
}
