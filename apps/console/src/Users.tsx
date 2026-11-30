import { useCallback, useEffect, useState } from "react";
import { KeyRound, RefreshCw, ShieldCheck, UserPlus, UserX, Users as UsersIcon } from "lucide-react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import MenuItem from "@mui/material/MenuItem";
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

const ROLE: Record<string, [string, string, string]> = {
  viewer: [
    "Viewer",
    "مشاهد",
    "للقراءة فقط: يرى كل الصفحات ولا يغيّر شيئاً.",
  ],
  approver: [
    "Approver",
    "معتمِد",
    "يعتمد الحذف ويغيّر الإعدادات ويضيف المشاركات ويقرر الملفات المرفوعة.",
  ],
  admin: [
    "Administrator",
    "مسؤول",
    "كل صلاحيات المعتمِد، إضافة إلى إدارة الحسابات.",
  ],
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

  const roles: string[] = data?.roles || ["viewer", "approver", "admin"];
  const roleLabel = (role: string) => t(ROLE[role]?.[0] || role, ROLE[role]?.[1]);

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
            {t("ACCESS CONTROL", "ضبط الوصول")}
          </Typography>
          <Typography variant="h1" component="h1" sx={{ mt: 0.5 }}>
            {t("Console accounts", "حسابات اللوحة")}
          </Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
            {t(
              "Who may look, who may act, and who may add people. Every change is recorded in the audit log.",
              "من ينظر، ومن يتصرف، ومن يضيف غيره. كل تغيير يُسجل في سجل التدقيق.",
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

      {created && (
        <Alert severity="success" sx={{ mb: 2 }} role="status">
          <bdi dir="auto">{created.username}</bdi>{" "}
          {t("was created as", "أُنشئ بصلاحية")} {roleLabel(created.role)}
          {t(". This password is shown once:", ". تُعرض كلمة المرور هذه مرة واحدة:")}{" "}
          <Box
            component="code"
            sx={{ px: 1, py: 0.25, borderRadius: 1, bgcolor: "action.hover", direction: "ltr", display: "inline-block" }}
          >
            {created.password}
          </Box>{" "}
          {t(
            "Give it to the person through a channel you trust; they can sign in immediately.",
            "سلّمها للشخص عبر قناة تثق بها، ويمكنه الدخول فوراً.",
          )}
        </Alert>
      )}

      <Paper variant="outlined" sx={{ p: 2, mb: 2, borderRadius: 3 }}>
        <Typography variant="h3" component="h2">
          {t("Add an account", "إضافة حساب")}
        </Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
          {t(
            "A generated password is shown once. There is no password reset in the console yet; use the server CLI.",
            "تُعرض كلمة المرور المولدة مرة واحدة. لا يوجد إعادة تعيين لكلمة المرور من اللوحة بعد؛ استخدم سطر أوامر الخادم.",
          )}
        </Typography>
        <Box
          component="form"
          onSubmit={create}
          sx={{
            display: "grid",
            gridTemplateColumns: { xs: "1fr", md: "1.4fr 1fr auto" },
            gap: 1.5,
            alignItems: "start",
          }}
        >
          <TextField
            required
            label={t("Username", "اسم المستخدم")}
            placeholder={t("Username, e.g. it.supervisor", "اسم المستخدم، مثل it.supervisor")}
            value={draft.username}
            onChange={(e) => setDraft({ ...draft, username: e.target.value })}
            slotProps={{ htmlInput: { "aria-label": t("Username", "اسم المستخدم"), dir: "auto" } }}
          />
          <TextField
            select
            label={t("Role", "الصلاحية")}
            value={draft.role}
            onChange={(e) => setDraft({ ...draft, role: e.target.value })}
          >
            {roles.map((role) => (
              <MenuItem key={role} value={role}>
                {roleLabel(role)}
              </MenuItem>
            ))}
          </TextField>
          <Button type="submit" variant="contained" disabled={busy} startIcon={<UserPlus size={15} />} sx={{ minHeight: 56 }}>
            {t("Create account", "إنشاء الحساب")}
          </Button>
        </Box>
        <Stack direction={{ xs: "column", sm: "row" }} spacing={2} sx={{ mt: 2 }}>
          <Stack direction="row" spacing={1} alignItems="flex-start" sx={{ flex: 1 }}>
            <Box sx={{ color: "primary.main", display: "flex", mt: 0.25 }}>
              <ShieldCheck size={18} />
            </Box>
            <Typography variant="caption">
              <b>{t("Least privilege by default.", "أقل صلاحية افتراضياً.")}</b>{" "}
              {t("New accounts start as viewer unless you choose otherwise.", "يبدأ الحساب الجديد مشاهداً ما لم تختر غير ذلك.")}
            </Typography>
          </Stack>
          <Stack direction="row" spacing={1} alignItems="flex-start" sx={{ flex: 1 }}>
            <Box sx={{ color: "primary.main", display: "flex", mt: 0.25 }}>
              <KeyRound size={18} />
            </Box>
            <Typography variant="caption">
              <b>{t("Passwords are stored hashed.", "كلمات المرور مخزنة بصمات.")}</b>{" "}
              {t("Nobody, including this console, can read one back.", "لا أحد، ولا هذه اللوحة، يستطيع قراءتها.")}
            </Typography>
          </Stack>
        </Stack>
      </Paper>

      <Paper variant="outlined" sx={{ p: 2, borderRadius: 3 }}>
        <Typography variant="h3" component="h2">
          {t("Accounts", "الحسابات")}
        </Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
          {data
            ? `${data.items.length} ${t("accounts", "حساباً")}`
            : t("Loading…", "جارٍ التحميل…")}{" "}
          {t("· the last active admin cannot be demoted or disabled", "· لا يمكن تنزيل أو تعطيل آخر مسؤول نشط")}
        </Typography>
        {data?.items?.length ? (
          <TableContainer>
            <Table>
              <TableHead>
                <TableRow>
                  <TableCell>{t("Account", "الحساب")}</TableCell>
                  <TableCell>{t("Role", "الصلاحية")}</TableCell>
                  <TableCell>{t("State", "الحالة")}</TableCell>
                  <TableCell>{t("Created", "أُنشئ")}</TableCell>
                  <TableCell align="left">{t("Action", "الإجراء")}</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {data.items.map((row: Row) => (
                  <TableRow key={row.username} hover>
                    <TableCell>
                      <Typography variant="body2" sx={{ fontWeight: 600 }}>
                        <bdi dir="auto">{row.username}</bdi>
                      </Typography>
                      {row.username === data?.current && (
                        <Typography variant="caption" sx={{ display: "block" }}>
                          {t("This is you", "هذا حسابك")}
                        </Typography>
                      )}
                    </TableCell>
                    <TableCell sx={{ minWidth: 200 }}>
                      <TextField
                        select
                        size="small"
                        value={row.role}
                        disabled={busy}
                        onChange={(e) => setRole(row.username, e.target.value)}
                        slotProps={{ htmlInput: { "aria-label": `${t("Role for", "صلاحية")} ${row.username}` } }}
                      >
                        {roles.map((role) => (
                          <MenuItem key={role} value={role}>
                            {roleLabel(role)}
                          </MenuItem>
                        ))}
                      </TextField>
                      <Typography variant="caption" sx={{ display: "block", mt: 0.5 }}>
                        {t(ROLE[row.role]?.[2] || "", ROLE[row.role]?.[2])}
                      </Typography>
                    </TableCell>
                    <TableCell>
                      <Chip
                        size="small"
                        variant="outlined"
                        color={row.active ? "success" : "warning"}
                        label={row.active ? t("Active", "نشط") : t("Disabled", "معطّل")}
                      />
                    </TableCell>
                    <TableCell sx={{ whiteSpace: "nowrap", color: "text.secondary" }}>
                      {clock(row.created_at)}
                    </TableCell>
                    <TableCell align="left">
                      {row.active ? (
                        <Button
                          size="small"
                          variant="outlined"
                          disabled={busy}
                          onClick={() => setActive(row.username, false)}
                          startIcon={<UserX size={14} />}
                        >
                          {t("Disable", "تعطيل")}
                        </Button>
                      ) : (
                        <Button size="small" variant="outlined" disabled={busy} onClick={() => setActive(row.username, true)}>
                          {t("Enable", "تفعيل")}
                        </Button>
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TableContainer>
        ) : (
          <Box sx={{ textAlign: "center", py: 4 }}>
            <UsersIcon size={26} color="#7c7280" />
            <Typography variant="h4" component="h3" sx={{ mt: 1 }}>
              {t("No accounts yet", "لا حسابات بعد")}
            </Typography>
            <Typography variant="body2" color="text.secondary">
              {t("Create one to give a colleague access.", "أنشئ حساباً لتمنح زميلاً صلاحية الدخول.")}
            </Typography>
          </Box>
        )}
      </Paper>
    </Box>
  );
}
