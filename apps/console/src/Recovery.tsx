import { useCallback, useEffect, useState } from "react";
import {
  ArrowDownToLine,
  CheckCircle2,
  FileClock,
  RefreshCw,
  Search,
  ShieldCheck,
  Trash2,
  TriangleAlert,
} from "lucide-react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import IconButton from "@mui/material/IconButton";
import InputAdornment from "@mui/material/InputAdornment";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Table from "@mui/material/Table";
import TableBody from "@mui/material/TableBody";
import TableCell from "@mui/material/TableCell";
import TableContainer from "@mui/material/TableContainer";
import TableHead from "@mui/material/TableHead";
import TableRow from "@mui/material/TableRow";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { api, clock, type Row } from "./api";
import { useLang } from "./lang";

/** What each recovery event means, in both languages. The console never shows the raw kind. */
const KINDS: Record<string, [string, string]> = {
  version_captured: ["Version preserved", "نُسخة محفوظة"],
  restored: ["Restored and verified", "استُعيدت وتحققت"],
  restore_failed: ["Restore failed", "فشلت الاستعادة"],
  restore_conflict: ["Conflict preserved", "تعارض محفوظ"],
  loop_suppressed: ["Restore limit reached", "بلغ حد الاستعادة"],
  delete_observed: ["Deletion observed", "حُذف الملف"],
  scan_failed: ["Scan paused", "توقف الفحص"],
  delete_approved: ["Approved delete", "حذف معتمد"],
};

const STATE: Record<string, [string, string, "success" | "info" | "warning"]> = {
  applied: ["Applied", "طُبّق", "success"],
  approved: ["Approved", "معتمد", "info"],
  expired: ["Expired", "منتهٍ", "warning"],
};

const outcomeTone = (kind: string): "success" | "info" | "warning" | "default" =>
  kind === "restored" || kind === "delete_approved"
    ? "success"
    : kind === "version_captured"
      ? "info"
      : "warning";

export default function Recovery() {
  const { t } = useLang();
  const [data, setData] = useState<any>(null),
    [query, setQuery] = useState("");
  const [purges, setPurges] = useState<any>(null);
  const [draft, setDraft] = useState({ device: "", path: "", reason: "" }),
    [notice, setNotice] = useState("");
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const [history, approved] = await Promise.all([
        api(`/recovery?q=${encodeURIComponent(query)}`),
        api("/recovery/purges"),
      ]);
      setData(history);
      setPurges(approved);
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, [query]);

  useEffect(() => {
    const debounce = setTimeout(load, 200),
      interval = setInterval(load, 5000);
    return () => {
      clearTimeout(debounce);
      clearInterval(interval);
    };
  }, [load]);

  async function approve(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setNotice("");
    try {
      const created = await api("/recovery/purges", {
        method: "POST",
        body: JSON.stringify(draft),
      });
      setNotice(
        t(
          `Approved until ${clock(created.expires_at)}. The agent stops protecting that file and drops its stored copies; delete the file itself as usual.`,
          `تمت الموافقة حتى ${clock(created.expires_at)}. يتوقف العميل عن حماية هذا الملف ويسقط نسخه المحفوظة، ثم تحذف الملف نفسه كالمعتاد.`,
        ),
      );
      setDraft({ device: "", path: "", reason: "" });
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function revoke(grant: string) {
    setBusy(true);
    setNotice("");
    try {
      await api(`/recovery/purges/${grant}/revoke`, { method: "POST" });
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const metrics = [
    {
      label: t("Protected versions", "نسخ محفوظة"),
      value: data?.stats.versions,
      icon: FileClock,
      detail: t("Stable copies reported by agents", "نسخ مستقرة أبلغ عنها العملاء"),
    },
    {
      label: t("Verified restores", "استعادات متحققة"),
      value: data?.stats.restored,
      icon: CheckCircle2,
      detail: t("Content hash verified by the agent", "تحقق العميل من بصمة المحتوى"),
    },
    {
      label: t("Review events", "أحداث تحتاج مراجعة"),
      value: data?.stats.issues,
      icon: TriangleAlert,
      detail: t("Failures, conflicts, and paused scans", "إخفاقات وتعارضات وفحوص متوقفة"),
    },
  ];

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
            {t("FILEGUARD RECOVERY LAB", "مختبر الاستعادة")}
          </Typography>
          <Typography variant="h1" component="h1" sx={{ mt: 0.5 }}>
            {t("Every version. A way back.", "كل نسخة. وطريق للرجوع.")}
          </Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
            {t(
              "Follow protected copies, deleted-file recovery, and integrity results.",
              "تابع النسخ المحفوظة واستعادة الملفات المحذوفة ونتائج التحقق.",
            )}
          </Typography>
        </Box>
        <Button
          variant="outlined"
          onClick={load}
          disabled={busy}
          startIcon={<RefreshCw size={15} className={busy ? "spin" : ""} />}
        >
          {t("Refresh", "تحديث")}
        </Button>
      </Stack>

      <Paper variant="outlined" sx={{ p: 2, mb: 2, borderRadius: 3 }}>
        <Stack direction="row" spacing={1.5} alignItems="flex-start">
          <ShieldCheck size={26} color="#9a1a5f" />
          <Box sx={{ flex: 1 }}>
            <Typography variant="h3" component="h2">
              {t("Recover after deletion", "الاستعادة بعد الحذف")}
            </Typography>
            <Typography variant="body2" color="text.secondary">
              {t(
                "The agent preserves stable file content and checks SHA-256 before and after restoration. Existing destinations are never silently overwritten.",
                "يحتفظ العميل بمحتوى الملف المستقر ويتحقق من SHA-256 قبل الاستعادة وبعدها. لا يُستبدل أي ملف موجود في الوجهة بصمت.",
              )}
            </Typography>
          </Box>
          <Chip size="small" color="info" variant="outlined" label={t("Disposable lab data", "بيانات مختبر")} />
        </Stack>
      </Paper>

      {error && (
        <Paper variant="outlined" sx={{ p: 1.5, mb: 2, borderColor: "error.main" }} role="alert">
          <Typography variant="body2" color="error">
            {error}
          </Typography>
        </Paper>
      )}

      <Box
        sx={{
          display: "grid",
          gridTemplateColumns: { xs: "1fr", sm: "repeat(3, 1fr)" },
          gap: 2,
          mb: 2,
        }}
      >
        {metrics.map((metric) => (
          <Paper key={metric.label} variant="outlined" sx={{ p: 2, borderRadius: 3 }}>
            <Stack direction="row" alignItems="flex-start" spacing={1}>
              <Typography variant="overline" sx={{ flex: 1 }}>
                {metric.label}
              </Typography>
              <metric.icon size={18} color="#9a1a5f" />
            </Stack>
            <Typography variant="h1" component="div" sx={{ fontSize: 28, mt: 0.5 }}>
              <bdi dir="auto">{metric.value ?? "—"}</bdi>
            </Typography>
            <Typography variant="caption">{metric.detail}</Typography>
          </Paper>
        ))}
      </Box>

      {purges?.enabled && (
        <Paper variant="outlined" sx={{ p: 2, mb: 2, borderRadius: 3 }}>
          <Typography variant="h3" component="h2">
            {t("Approved delete", "حذف معتمد")}
          </Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
            {t(
              "Authorise one file for deletion without recovery. This console never deletes the file: the agent drops its stored copies and stops protecting it, and the file is then deleted as usual.",
              "اعتمد ملفاً واحداً للحذف بدون استعادة. هذه اللوحة لا تحذف الملف: العميل يسقط نسخه المحفوظة ويتوقف عن حمايته، ثم يُحذف الملف كالمعتاد.",
            )}
          </Typography>
          <Box
            component="form"
            onSubmit={approve}
            sx={{
              display: "grid",
              gridTemplateColumns: { xs: "1fr", md: "1fr 1fr 1fr auto" },
              gap: 1,
              alignItems: "center",
            }}
          >
            <TextField
              label={t("Agent hostname", "اسم جهاز العميل")}
              placeholder={t("Agent hostname, e.g. FILEGUARD-LAB01", "مثال: FILEGUARD-LAB01")}
              value={draft.device}
              onChange={(e) => setDraft({ ...draft, device: e.target.value })}
              required
            />
            <TextField
              label={t("Relative file path", "مسار الملف النسبي")}
              placeholder={t("Relative path, e.g. department/wrong.docx", "مثال: department/wrong.docx")}
              value={draft.path}
              onChange={(e) => setDraft({ ...draft, path: e.target.value })}
              required
            />
            <TextField
              label={t("Reason", "السبب")}
              placeholder={t("Reason (recorded in the audit log)", "السبب (يُسجل في سجل التدقيق)")}
              value={draft.reason}
              onChange={(e) => setDraft({ ...draft, reason: e.target.value })}
              required
            />
            <Button type="submit" variant="contained" disabled={busy} startIcon={<Trash2 size={15} />}>
              {t("Approve delete", "اعتماد الحذف")}
            </Button>
          </Box>
          {notice && (
            <Typography variant="body2" sx={{ mt: 1.5 }} role="status">
              {notice}
            </Typography>
          )}
          {purges.items.length > 0 ? (
            <TableContainer sx={{ mt: 1.5 }}>
              <Table>
                <TableHead>
                  <TableRow>
                    <TableCell>{t("File / agent", "الملف / الجهاز")}</TableCell>
                    <TableCell>{t("State", "الحالة")}</TableCell>
                    <TableCell>{t("Approved by", "اعتمده")}</TableCell>
                    <TableCell>{t("Window ends", "تنتهي المهلة")}</TableCell>
                    <TableCell />
                  </TableRow>
                </TableHead>
                <TableBody>
                  {purges.items.map((grant: Row) => {
                    const state = STATE[grant.state] || [grant.state, grant.state, "warning"];
                    return (
                      <TableRow key={grant.grant_key}>
                        <TableCell>
                          <Typography variant="body2">
                            <bdi dir="auto">{grant.relative_path}</bdi>
                          </Typography>
                          <Typography variant="caption">
                            <bdi dir="auto">
                              {grant.device} · {grant.reason}
                            </bdi>
                          </Typography>
                        </TableCell>
                        <TableCell>
                          <Chip size="small" color={state[2]} variant="outlined" label={t(state[0], state[1])} />
                          {grant.applied_at && (
                            <Typography variant="caption" sx={{ display: "block" }}>
                              {t("Applied", "طُبّق")} {clock(grant.applied_at)}
                            </Typography>
                          )}
                        </TableCell>
                        <TableCell>{grant.actor}</TableCell>
                        <TableCell>{clock(grant.expires_at)}</TableCell>
                        <TableCell align="right">
                          {grant.state === "approved" && (
                            <Button
                              size="small"
                              variant="outlined"
                              onClick={() => revoke(grant.grant_key)}
                              disabled={busy}
                            >
                              {t("Revoke", "إلغاء")}
                            </Button>
                          )}
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            </TableContainer>
          ) : (
            <Box sx={{ textAlign: "center", py: 3 }}>
              <Trash2 size={26} color="#7c7280" />
              <Typography variant="h4" component="h3" sx={{ mt: 1 }}>
                {t("No approved deletes", "لا حذف معتمد")}
              </Typography>
              <Typography variant="body2" color="text.secondary">
                {t(
                  "An approved delete only affects the agent it names, expires on its own, and is recorded in the audit log.",
                  "الحذف المعتمد يؤثر على الجهاز المذكور وحده، وينتهي من تلقاء نفسه، ويُسجل في سجل التدقيق.",
                )}
              </Typography>
            </Box>
          )}
        </Paper>
      )}

      <Paper variant="outlined" sx={{ p: 2, borderRadius: 3 }}>
        <Stack
          direction={{ xs: "column", md: "row" }}
          spacing={2}
          alignItems={{ xs: "stretch", md: "flex-start" }}
          sx={{ mb: 1.5 }}
        >
          <Box sx={{ flex: 1 }}>
            <Typography variant="h3" component="h2">
              {t("Recovery and version history", "سجل الاستعادة والإصدارات")}
            </Typography>
            <Typography variant="body2" color="text.secondary">
              {t(
                "The latest 200 matching reports. Copies remain in each agent's separate repository.",
                "أحدث ٢٠٠ تقرير مطابق. تبقى النسخ في مستودع كل عميل على حدة.",
              )}
            </Typography>
          </Box>
          <TextField
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={t("Search file or agent…", "ابحث عن ملف أو جهاز…")}
            inputProps={{ "aria-label": t("Search recovery history", "بحث في سجل الاستعادة") }}
            InputProps={{
              startAdornment: (
                <InputAdornment position="start">
                  <Search size={16} />
                </InputAdornment>
              ),
            }}
            sx={{ minWidth: { md: 280 } }}
          />
        </Stack>
        {data?.items?.length ? (
          <TableContainer>
            <Table>
              <TableHead>
                <TableRow>
                  <TableCell>{t("File / agent", "الملف / الجهاز")}</TableCell>
                  <TableCell>{t("Outcome", "النتيجة")}</TableCell>
                  <TableCell>{t("Integrity / version", "التحقق / الإصدار")}</TableCell>
                  <TableCell>{t("Time", "الوقت")}</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {data.items.map((row: Row) => {
                  const kind = KINDS[row.kind] || [row.kind, row.kind];
                  return (
                    <TableRow key={row.id}>
                      <TableCell>
                        <Button
                          size="small"
                          sx={{ p: 0, minHeight: 0, textAlign: "start", justifyContent: "flex-start" }}
                          onClick={() => setQuery(row.relative_path)}
                        >
                          <bdi dir="auto">{row.relative_path || t("Agent scan", "فحص العميل")}</bdi>
                        </Button>
                        <Typography variant="caption" sx={{ display: "block" }}>
                          {row.device}
                        </Typography>
                      </TableCell>
                      <TableCell>
                        <Chip
                          size="small"
                          variant="outlined"
                          color={outcomeTone(row.kind)}
                          label={t(kind[0], kind[1])}
                        />
                        <Typography variant="caption" sx={{ display: "block" }}>
                          <bdi dir="auto">{row.message}</bdi>
                        </Typography>
                      </TableCell>
                      <TableCell>
                        {row.sha256 ? (
                          <>
                            <Typography variant="body2" title={row.sha256}>
                              <bdi dir="auto">
                                {t("SHA-256", "SHA-256")} {row.sha256.slice(0, 12)}…
                              </bdi>
                            </Typography>
                            <Typography variant="caption" title={row.version_id}>
                              <bdi dir="auto">
                                {row.bytes?.toLocaleString()} {t("bytes", "بايت")} · {row.version_id?.slice(0, 8)}
                              </bdi>
                            </Typography>
                          </>
                        ) : (
                          <Typography variant="caption">{t("No version", "لا إصدار")}</Typography>
                        )}
                      </TableCell>
                      <TableCell>
                        <Typography variant="caption">
                          <bdi dir="auto">{clock(row.ts)}</bdi>
                        </Typography>
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </TableContainer>
        ) : (
          <Box sx={{ textAlign: "center", py: 4 }}>
            <FileClock size={28} color="#7c7280" />
            <Typography variant="h4" component="h3" sx={{ mt: 1 }}>
              {query
                ? t("No matching recovery reports", "لا تقارير مطابقة")
                : t("Your recovery history starts here", "سجل الاستعادة يبدأ هنا")}
            </Typography>
            <Typography variant="body2" color="text.secondary">
              {t(
                "Start the recovery agent to preserve a first version. This page shows actual agent reports.",
                "شغّل عميل الاستعادة لحفظ أول نسخة. هذه الصفحة تعرض تقارير العملاء الفعلية.",
              )}
            </Typography>
          </Box>
        )}
      </Paper>

      <Box sx={{ display: "grid", gridTemplateColumns: { xs: "1fr", md: "1fr 1fr" }, gap: 2, mt: 2 }}>
        <Paper variant="outlined" sx={{ p: 1.5, borderRadius: 3 }}>
          <Stack direction="row" spacing={1} alignItems="flex-start">
            <ArrowDownToLine size={18} color="#9a1a5f" />
            <Typography variant="body2" color="text.secondary">
              <b>{t("Local policy, centrally visible.", "السياسة محلية وظاهرة مركزياً.")}</b>{" "}
              {t(
                "Automatic restore is configured on the agent. This console does not send restore or retention commands.",
                "الاستعادة التلقائية تُهيأ على العميل. هذه اللوحة لا ترسل أوامر استعادة أو احتفاظ.",
              )}
            </Typography>
          </Stack>
        </Paper>
        <Paper variant="outlined" sx={{ p: 1.5, borderRadius: 3 }}>
          <Stack direction="row" spacing={1} alignItems="flex-start">
            <TriangleAlert size={18} color="#b45309" />
            <Typography variant="body2" color="text.secondary">
              <b>{t("Content recovery, first version.", "استعادة المحتوى، النسخة الأولى.")}</b>{" "}
              {t(
                "It does not block deletion. Service installation, NTFS permissions, user attribution, large-volume performance and backup hardening need separate validation.",
                "لا يمنع الحذف. تثبيت الخدمة وصلاحيات NTFS ونسبة الأفعال للمستخدمين والأداء على الأحجام الكبيرة وتقوية النسخ الاحتياطي تحتاج تحققاً منفصلاً.",
              )}
            </Typography>
          </Stack>
        </Paper>
      </Box>
    </Box>
  );
}
