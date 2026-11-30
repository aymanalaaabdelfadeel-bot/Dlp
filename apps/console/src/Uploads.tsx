import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { ArrowDownToLine, Check, FileUp, RefreshCw, Upload, X } from "lucide-react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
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

const STATUS: Record<string, [string, string, "success" | "warning" | "info"]> = {
  approved: ["Approved", "معتمد", "success"],
  rejected: ["Rejected", "مرفوض", "warning"],
  pending: ["Pending", "قيد المراجعة", "info"],
};

export default function Uploads({ enabled }: { enabled: boolean }) {
  const { t } = useLang();
  const [items, setItems] = useState<Row[]>([]);
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [fileName, setFileName] = useState("");
  const form = useRef<HTMLFormElement>(null);

  const load = useCallback(async () => {
    if (!enabled) return;
    try {
      setItems((await api("/uploads")).items);
      setError("");
    } catch (e) {
      setError((e as Error).message);
    }
  }, [enabled]);

  useEffect(() => {
    void load();
    const timer = setInterval(load, 10000);
    return () => clearInterval(timer);
  }, [load]);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError("");
    setNotice("");
    const body = new FormData(e.currentTarget),
      file = body.get("file");
    if (!(file instanceof File) || file.size === 0 || file.size > 10 * 1024 * 1024) {
      setError(t("Choose a nonempty file up to 10 MiB.", "اختر ملفاً غير فارغ بحجم أقصى ١٠ ميجابايت."));
      return;
    }
    setBusy(true);
    try {
      await api("/uploads", { method: "POST", body });
      form.current?.reset();
      setFileName("");
      setNotice(
        t(
          "Submitted for review. Download becomes available after approval.",
          "أُرسل للمراجعة. يصبح التنزيل متاحاً بعد الاعتماد.",
        ),
      );
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function decide(id: number, decision: string) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api(`/uploads/${id}/${decision}`, { method: "POST", body: "{}" });
      setNotice(
        decision === "approve"
          ? t(
              "Approved. An administrator can now download and place this file on the share.",
              "تم الاعتماد. يمكن للمسؤول تنزيل الملف ووضعه على المشاركة.",
            )
          : t("Rejected. This file cannot be downloaded.", "تم الرفض. لا يمكن تنزيل هذا الملف."),
      );
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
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
            {t("REVIEW BEFORE RELEASE", "المراجعة قبل الإتاحة")}
          </Typography>
          <Typography variant="h1" component="h1" sx={{ mt: 0.5 }}>
            {t("Upload approvals", "موافقات الرفع")}
          </Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
            {t(
              "Review submitted files before an administrator places them on a share.",
              "راجع الملفات المرفوعة قبل أن يضعها المسؤول على المشاركة.",
            )}
          </Typography>
        </Box>
        {enabled && (
          <Button variant="outlined" onClick={load} disabled={busy} startIcon={<RefreshCw size={15} />}>
            {t("Refresh", "تحديث")}
          </Button>
        )}
      </Stack>

      <Paper variant="outlined" sx={{ p: 2, mb: 2, borderRadius: 3 }}>
        <Stack direction="row" spacing={1.5} alignItems="flex-start">
          <Upload size={24} color="#9a1a5f" />
          <Box sx={{ flex: 1 }}>
            <Typography variant="h3" component="h2">
              {t("A separate approval queue", "قائمة اعتماد منفصلة")}
            </Typography>
            <Typography variant="body2" color="text.secondary">
              {t(
                "Pending and rejected files cannot be downloaded. Approval releases a file for administrator download; placement on the file server is manual.",
                "الملفات المعلقة والمرفوضة لا يمكن تنزيلها. الاعتماد يتيح تنزيل الملف للمسؤول، ووضعه على خادم الملفات يدوي.",
              )}
            </Typography>
          </Box>
          <Chip size="small" color="info" variant="outlined" label={t("Administrator pilot", "تجربة إدارية")} />
        </Stack>
      </Paper>

      {!enabled ? (
        <Paper variant="outlined" sx={{ p: 3, borderRadius: 3, textAlign: "center" }}>
          <Typography variant="h4" component="h2">
            {t("Upload approval is not enabled", "الموافقة على الرفع غير مفعّلة")}
          </Typography>
          <Typography variant="body2" color="text.secondary">
            {t(
              "Contact the console administrator to enable this feature for your installation.",
              "تواصل مع مسؤول اللوحة لتفعيل هذه الميزة في تنصيبك.",
            )}
          </Typography>
        </Paper>
      ) : (
        <>
          {error && (
            <Alert severity="error" sx={{ mb: 2 }} role="alert">
              {error}
            </Alert>
          )}
          {notice && (
            <Alert severity="success" sx={{ mb: 2 }} role="status">
              {notice}
            </Alert>
          )}

          <Paper variant="outlined" sx={{ p: 2, mb: 2, borderRadius: 3 }}>
            <Typography variant="h3" component="h2">
              {t("Submit a file", "ارفع ملفاً")}
            </Typography>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
              {t(
                "Files up to 10 MiB. Submission and review use the existing administrator sign-in.",
                "الملفات حتى ١٠ ميجابايت. الرفع والمراجعة يستخدمان تسجيل دخول المسؤول الحالي.",
              )}
            </Typography>
            <Box
              component="form"
              ref={form}
              onSubmit={submit}
              sx={{
                display: "grid",
                gridTemplateColumns: { xs: "1fr", md: "1fr 1.4fr" },
                gap: 1.5,
                alignItems: "start",
              }}
            >
              <Box>
                <Typography
                  variant="overline"
                  component="label"
                  htmlFor="upload-file"
                  sx={{ display: "block", lineHeight: 1.4 }}
                >
                  {t("File", "الملف")}
                </Typography>
                <Stack direction="row" spacing={1} alignItems="center" sx={{ mt: 0.5 }}>
                  <Button
                    component="label"
                    variant="outlined"
                    disabled={busy}
                    startIcon={<FileUp size={15} />}
                    sx={{ flexShrink: 0, minHeight: 40 }}
                  >
                    {t("Choose a file", "اختر ملفاً")}
                    <input
                      id="upload-file"
                      hidden
                      type="file"
                      name="file"
                      required
                      onChange={(e) => setFileName(e.target.files?.[0]?.name || "")}
                    />
                  </Button>
                  <Typography variant="caption" noWrap sx={{ minWidth: 0 }}>
                    <bdi dir="auto">{fileName || t("No file chosen", "لم يتم اختيار ملف")}</bdi>
                  </Typography>
                </Stack>
              </Box>
              <TextField
                name="reason"
                required
                multiline
                minRows={2}
                inputProps={{ maxLength: 1000 }}
                sx={{ "& textarea": { minHeight: "56px" } }}
                label={t("Reason for upload", "سبب الرفع")}
                placeholder={t(
                  "Describe where this file is needed and why.",
                  "اكتب أين يحتاجون هذا الملف ولماذا.",
                )}
                disabled={busy}
              />
              <Box sx={{ gridColumn: { md: "1 / -1" }, justifySelf: "start" }}>
                <Button
                  type="submit"
                  variant="contained"
                  disabled={busy}
                  startIcon={<Upload size={15} />}
                  sx={{ minHeight: 40 }}
                >
                  {t("Submit for review", "إرسال للمراجعة")}
                </Button>
              </Box>
            </Box>
          </Paper>

          <Paper variant="outlined" sx={{ p: 2, borderRadius: 3 }}>
            <Typography variant="h3" component="h2">
              {t("Upload queue", "قائمة الرفع")}
            </Typography>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
              {t(
                "The latest 200 submissions. Approval checks the request; it does not scan files for malware.",
                "أحدث ٢٠٠ ملف مرفوع. الاعتماد يفحص الطلب ولا يفحص الملفات بحثاً عن برمجيات ضارة.",
              )}
            </Typography>
            {items.length ? (
              <TableContainer>
                <Table>
                  <TableHead>
                    <TableRow>
                      <TableCell>{t("File / reason", "الملف / السبب")}</TableCell>
                      <TableCell>{t("Submitted", "أُرسل")}</TableCell>
                      <TableCell>{t("Status", "الحالة")}</TableCell>
                      <TableCell>{t("Review / release", "المراجعة / الإتاحة")}</TableCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {items.map((row) => {
                      const state = STATUS[row.status] || [row.status, row.status, "info"];
                      return (
                        <TableRow key={row.id}>
                          <TableCell>
                            <Typography variant="body2" sx={{ fontWeight: 600 }}>
                              <bdi dir="auto">{row.file_name}</bdi>
                            </Typography>
                            <Typography variant="caption" sx={{ display: "block" }}>
                              <bdi dir="auto">
                                {row.bytes.toLocaleString()} {t("bytes", "بايت")}
                              </bdi>
                            </Typography>
                            <Typography variant="caption" sx={{ display: "block" }}>
                              <bdi dir="auto">{row.reason}</bdi>
                            </Typography>
                            <Typography variant="caption" title={row.sha256}>
                              <bdi dir="auto">SHA-256 {row.sha256.slice(0, 12)}…</bdi>
                            </Typography>
                          </TableCell>
                          <TableCell>
                            {row.submitted_by}
                            <Typography variant="caption" sx={{ display: "block" }}>
                              <bdi dir="auto">{clock(row.created_at)}</bdi>
                            </Typography>
                          </TableCell>
                          <TableCell>
                            <Chip size="small" variant="outlined" color={state[2]} label={t(state[0], state[1])} />
                            {row.decided_by && (
                              <Typography variant="caption" sx={{ display: "block" }}>
                                <bdi dir="auto">
                                  {row.decided_by} · {clock(row.decided_at)}
                                </bdi>
                              </Typography>
                            )}
                          </TableCell>
                          <TableCell>
                            <Stack direction="row" spacing={1} sx={{ flexWrap: "wrap", gap: 1 }}>
                              {row.status === "pending" ? (
                                <>
                                  <Button
                                    size="small"
                                    variant="outlined"
                                    disabled={busy}
                                    onClick={() => decide(row.id, "approve")}
                                    startIcon={<Check size={14} />}
                                  >
                                    {t("Approve", "اعتماد")}
                                  </Button>
                                  <Button
                                    size="small"
                                    variant="outlined"
                                    color="warning"
                                    disabled={busy}
                                    onClick={() => decide(row.id, "reject")}
                                    startIcon={<X size={14} />}
                                  >
                                    {t("Reject", "رفض")}
                                  </Button>
                                </>
                              ) : row.status === "approved" ? (
                                <Button
                                  size="small"
                                  variant="outlined"
                                  href={`/api/console/uploads/${row.id}/download`}
                                  startIcon={<ArrowDownToLine size={14} />}
                                >
                                  {t("Download approved file", "تنزيل الملف المعتمد")}
                                </Button>
                              ) : (
                                <Typography variant="caption">
                                  {t("Download unavailable", "التنزيل غير متاح")}
                                </Typography>
                              )}
                            </Stack>
                          </TableCell>
                        </TableRow>
                      );
                    })}
                  </TableBody>
                </Table>
              </TableContainer>
            ) : (
              <Box sx={{ textAlign: "center", py: 4 }}>
                <Upload size={26} color="#7c7280" />
                <Typography variant="h4" component="h3" sx={{ mt: 1 }}>
                  {t("No uploads submitted", "لا ملفات مرفوعة")}
                </Typography>
                <Typography variant="body2" color="text.secondary">
                  {t(
                    "Choose a disposable test file to try the review workflow.",
                    "اختر ملفاً تجريبياً لتجربة مسار المراجعة.",
                  )}
                </Typography>
              </Box>
            )}
          </Paper>
        </>
      )}
    </Box>
  );
}
