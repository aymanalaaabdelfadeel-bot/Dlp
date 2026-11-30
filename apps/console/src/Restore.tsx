import { useCallback, useEffect, useState } from "react";
import { CheckCircle2, FolderInput, RefreshCw, RotateCcw, Search, ShieldCheck, Undo2 } from "lucide-react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Checkbox from "@mui/material/Checkbox";
import Chip from "@mui/material/Chip";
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

const STATE: Record<string, [string, string, "info" | "warning" | "success" | "secondary"]> = {
  pending: ["Queued for the file server", "في انتظار خادم الملفات", "info"],
  awaiting_approval: ["Waiting for an approver", "في انتظار موافقة", "warning"],
  done: ["Restored & verified", "تمت الاستعادة والتحقق", "success"],
  failed: ["Restore failed", "فشلت الاستعادة", "warning"],
  rejected: ["Not approved", "غير معتمد", "secondary"],
};

function Metric({
  icon: MetricIcon,
  label,
  value,
  detail,
}: {
  icon: any;
  label: string;
  value: string | number;
  detail: string;
}) {
  return (
    <Paper variant="outlined" sx={{ p: 2, borderRadius: 3 }}>
      <Stack direction="row" spacing={1} alignItems="center" sx={{ mb: 1 }}>
        <Box sx={{ color: "primary.main", display: "flex" }}>
          <MetricIcon size={20} />
        </Box>
        <Typography variant="overline" sx={{ lineHeight: 1.2 }}>
          {label}
        </Typography>
      </Stack>
      <Typography variant="h2" component="p" sx={{ lineHeight: 1.1 }}>
        {value}
      </Typography>
      <Typography variant="caption" sx={{ display: "block", mt: 0.5 }}>
        {detail}
      </Typography>
    </Paper>
  );
}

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
      setNotice(action === "approve"
        ? t("Approved. The file server performs it on its next heartbeat.", "تم الاعتماد. ينفذها خادم الملفات في أول نبضة قادمة.")
        : t("Rejected. Nothing is restored.", "تم الرفض. لا تتم استعادة أي ملف."));
      await load();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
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
            {t("SELF-SERVICE RESTORE", "الاستعادة الذاتية")}
          </Typography>
          <Typography variant="h1" component="h1" sx={{ mt: 0.5 }}>
            {t("Get your own deleted file back.", "استعد ملفك المحذوف.")}
          </Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
            {t(
              "Find the file you deleted, bring it back, and it lands in a folder beside the original. Nothing is written over an existing file.",
              "اعثر على الملف الذي حذفته واستعده، ليصل إلى مجلد بجوار الأصل. لا يُكتب فوق أي ملف موجود.",
            )}
          </Typography>
        </Box>
        <Button variant="outlined" onClick={load} disabled={busy} startIcon={<RefreshCw size={15} />}>
          {t("Refresh", "تحديث")}
        </Button>
      </Stack>

      {error && (
        <Alert severity="error" sx={{ mb: 2 }} role="alert">
          {error}
        </Alert>
      )}

      {data && !data.enabled && (
        <Paper variant="outlined" sx={{ p: 2, borderRadius: 3 }}>
          <Stack direction="row" spacing={1.5} alignItems="flex-start">
            <Box sx={{ color: "primary.main", display: "flex" }}>
              <ShieldCheck size={22} />
            </Box>
            <Box>
              <Typography variant="h3" component="h2">
                {t("Self-service restore is switched off", "الاستعادة الذاتية متوقفة")}
              </Typography>
              <Typography variant="body2" color="text.secondary">
                {t(
                  "An administrator turns it on in Settings and maps the folders each account may recover from. Until then, ask IT to restore the file for you.",
                  "يفعّلها المسؤول من الإعدادات ويحدد المجلدات التي يستعيد منها كل حساب. حتى ذلك الحين اطلب من قسم تقنية المعلومات استعادة الملف.",
                )}
              </Typography>
            </Box>
          </Stack>
        </Paper>
      )}

      {data?.enabled && (
        <>
          <Box
            sx={{
              display: "grid",
              gridTemplateColumns: { xs: "1fr", sm: "repeat(2, 1fr)", lg: "repeat(3, 1fr)" },
              gap: 2,
              mb: 2,
            }}
          >
            <Metric
              icon={FolderInput}
              label={t("Files you can bring back", "ملفات يمكنك استعادتها")}
              value={data.items.length}
              detail={t("Deleted or changed inside the recovery window", "محذوفة أو متغيرة داخل نافذة الاستعادة")}
            />
            <Metric
              icon={RotateCcw}
              label={t("Left today", "المتبقي اليوم")}
              value={`${data.remaining_today} / ${data.daily_files}`}
              detail={t("Above this an approver decides", "فوق هذا الحد يقرر معتمِد")}
            />
            <Metric
              icon={ShieldCheck}
              label={t("Your folders", "مجلداتك")}
              value={data.scopes.length}
              detail={data.scopes.join(" · ") || t("None mapped yet", "لم يُحدد أي مجلد بعد")}
            />
          </Box>

          <Paper variant="outlined" sx={{ p: 2, mb: 2, borderRadius: 3 }}>
            <Stack direction={{ xs: "column", md: "row" }} spacing={2} alignItems={{ md: "flex-end" }} sx={{ mb: 1.5 }}>
              <Box sx={{ flex: 1 }}>
                <Typography variant="h3" component="h2">
                  {t("Your recoverable files", "ملفاتك القابلة للاستعادة")}
                </Typography>
                <Typography variant="body2" color="text.secondary">
                  {t(
                    "Only the folders mapped to your account appear here, and only for the last",
                    "تظهر هنا المجلدات المحددة لحسابك فقط، وخلال آخر",
                  )}{" "}
                  {data.window_days} {t("days.", "يوماً.")}
                </Typography>
              </Box>
              <TextField
                size="small"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder={t("Search file or folder…", "ابحث عن ملف أو مجلد…")}
                slotProps={{ input: { "aria-label": t("Search your files", "ابحث في ملفاتك"), startAdornment: <Search size={16} /> } }}
                sx={{ minWidth: { md: 280 } }}
              />
            </Stack>

            {notice && (
              <Alert severity="success" icon={<CheckCircle2 size={18} />} sx={{ mb: 1.5 }} role="status">
                {notice}
              </Alert>
            )}

            {items.length > 0 ? (
              <TableContainer>
                <Table>
                  <TableHead>
                    <TableRow>
                      <TableCell padding="checkbox" />
                      <TableCell>{t("File", "الملف")}</TableCell>
                      <TableCell>{t("Last change", "آخر تغيير")}</TableCell>
                      <TableCell>{t("State", "الحالة")}</TableCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {items.map((item: Row) => (
                      <TableRow key={item.path} hover>
                        <TableCell padding="checkbox">
                          <Checkbox
                            size="small"
                            checked={chosen.includes(item.path)}
                            slotProps={{ input: { "aria-label": item.path } }}
                            onChange={(e) =>
                              setChosen(e.target.checked ? [...chosen, item.path] : chosen.filter((path) => path !== item.path))
                            }
                          />
                        </TableCell>
                        <TableCell>
                          <Typography variant="body2" sx={{ fontWeight: 600 }}>
                            <bdi dir="auto">{item.path}</bdi>
                          </Typography>
                          <Typography variant="caption" sx={{ display: "block" }}>
                            <bdi dir="auto">
                              {item.host}
                              {item.bytes ? ` · ${item.bytes.toLocaleString()} ${t("bytes", "بايت")}` : ""}
                            </bdi>
                          </Typography>
                        </TableCell>
                        <TableCell>{clock(item.when)}</TableCell>
                        <TableCell>
                          <Chip
                            size="small"
                            variant="outlined"
                            color={item.deleted ? "warning" : "info"}
                            label={item.deleted ? t("Deleted", "محذوف") : t("A version is stored", "نسخة محفوظة")}
                          />
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </TableContainer>
            ) : (
              <Box sx={{ textAlign: "center", py: 4 }}>
                <Undo2 size={26} color="#7c7280" />
                <Typography variant="h4" component="h3" sx={{ mt: 1 }}>
                  {query ? t("No matching file", "لا ملف مطابق") : t("Nothing to bring back", "لا شيء للاستعادة")}
                </Typography>
                <Typography variant="body2" color="text.secondary">
                  {t(
                    "Files appear here once the file server has stored a copy of them. If what you need is missing, ask IT to map the folder to your account.",
                    "تظهر الملفات هنا بعد أن يخزن خادم الملفات نسخة منها. إن لم تجد ما تحتاجه فاطلب من تقنية المعلومات ربط المجلد بحسابك.",
                  )}
                </Typography>
              </Box>
            )}

            <Stack
              direction={{ xs: "column", sm: "row" }}
              spacing={1.5}
              alignItems={{ sm: "center" }}
              sx={{ mt: 2, pt: 2, borderTop: "1px solid", borderColor: "divider" }}
            >
              <Button
                variant="contained"
                onClick={restore}
                disabled={busy || chosen.length === 0}
                startIcon={<RotateCcw size={15} />}
              >
                {chosen.length === 0
                  ? t("Choose a file to restore", "اختر ملفاً لاستعادته")
                  : `${t("Restore", "استعادة")} ${chosen.length} ${t("file(s)", "ملف")}`}
              </Button>
              <Typography variant="caption">
                {t("They land in", "تصل إلى")} <bdi dir="auto">{data.folder}</bdi>{" "}
                {t("under the same date folder, never over the original.", "داخل مجلد التاريخ نفسه، ولا تُكتب فوق الأصل أبداً.")}
              </Typography>
            </Stack>
          </Paper>

          <Paper variant="outlined" sx={{ p: 2, mb: 2, borderRadius: 3 }}>
            <Typography variant="h3" component="h2">
              {t("Your restore requests", "طلبات الاستعادة الخاصة بك")}
            </Typography>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
              {t(
                "Every request is recorded under your own name in the audit trail, including one an approver refused.",
                "كل طلب يُسجل باسمك في سجل التدقيق، بما في ذلك الطلب الذي يرفضه المعتمِد.",
              )}
            </Typography>
            {(data.requests || []).length > 0 ? (
              <TableContainer>
                <Table>
                  <TableHead>
                    <TableRow>
                      <TableCell>{t("File", "الملف")}</TableCell>
                      <TableCell>{t("Restored to", "يُستعاد إلى")}</TableCell>
                      <TableCell>{t("State", "الحالة")}</TableCell>
                      <TableCell>{t("Asked", "وقت الطلب")}</TableCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {(data.requests || []).map((row: Row) => {
                      const state = STATE[row.status] || [row.status, row.status, "info"];
                      return (
                        <TableRow key={row.id}>
                          <TableCell>
                            <Typography variant="body2" sx={{ fontWeight: 600 }}>
                              <bdi dir="auto">{row.relative_path}</bdi>
                            </Typography>
                            {row.message && (
                              <Typography variant="caption" sx={{ display: "block" }}>
                                <bdi dir="auto">{row.message}</bdi>
                              </Typography>
                            )}
                          </TableCell>
                          <TableCell>
                            <bdi dir="auto">{row.destination}</bdi>
                          </TableCell>
                          <TableCell>
                            <Chip size="small" variant="outlined" color={state[2]} label={t(state[0], state[1])} />
                          </TableCell>
                          <TableCell>{clock(row.created_at)}</TableCell>
                        </TableRow>
                      );
                    })}
                  </TableBody>
                </Table>
              </TableContainer>
            ) : (
              <Typography variant="body2" color="text.secondary">
                {t("You have not asked for a file back yet.", "لم تطلب استعادة أي ملف بعد.")}
              </Typography>
            )}
          </Paper>

          {canApprove && (
            <Paper variant="outlined" sx={{ p: 2, borderRadius: 3 }}>
              <Typography variant="h3" component="h2">
                {t("Waiting for an approver", "في انتظار المعتمِد")}
              </Typography>
              <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
                {t(
                  "A person past their daily allowance asks here instead of being refused. A burst of requests from one account is what a mass delete looks like from this page.",
                  "من تجاوز حصته اليومية يطلب من هنا بدل أن يُرفض. تتابع الطلبات من حساب واحد هو شكل الحذف الجماعي من هذه الصفحة.",
                )}
              </Typography>
              {pending.length > 0 ? (
                <TableContainer>
                  <Table>
                    <TableHead>
                      <TableRow>
                        <TableCell>{t("Who", "مقدم الطلب")}</TableCell>
                        <TableCell>{t("File", "الملف")}</TableCell>
                        <TableCell>{t("Asked", "وقت الطلب")}</TableCell>
                        <TableCell align="left">{t("Decision", "القرار")}</TableCell>
                      </TableRow>
                    </TableHead>
                    <TableBody>
                      {pending.map((row: Row) => (
                        <TableRow key={row.id}>
                          <TableCell>{row.requested_by}</TableCell>
                          <TableCell>
                            <Typography variant="body2" sx={{ fontWeight: 600 }}>
                              <bdi dir="auto">{row.relative_path}</bdi>
                            </Typography>
                            <Typography variant="caption" sx={{ display: "block" }}>
                              <bdi dir="auto">{row.destination}</bdi>
                            </Typography>
                          </TableCell>
                          <TableCell>{clock(row.created_at)}</TableCell>
                          <TableCell>
                            <Stack direction="row" spacing={1}>
                              <Button size="small" variant="outlined" disabled={busy} onClick={() => decide(row.id, "approve")}>
                                {t("Approve", "اعتماد")}
                              </Button>
                              <Button
                                size="small"
                                variant="outlined"
                                color="warning"
                                disabled={busy}
                                onClick={() => decide(row.id, "reject")}
                              >
                                {t("Refuse", "رفض")}
                              </Button>
                            </Stack>
                          </TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </TableContainer>
              ) : (
                <Typography variant="body2" color="text.secondary">
                  {t("Nothing is waiting for a decision.", "لا شيء في انتظار قرار.")}
                </Typography>
              )}
            </Paper>
          )}
        </>
      )}
    </Box>
  );
}
