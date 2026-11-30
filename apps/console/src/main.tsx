import React, {
  createContext,
  useContext,
  useEffect,
  useState,
  useCallback,
  useRef,
  type FormEvent,
  type ReactNode,
} from "react";
import { createRoot } from "react-dom/client";
import {
  Activity,
  AlertTriangle,
  ArrowDownToLine,
  ArrowRight,
  ArrowUpRight,
  Bell,
  Check,
  CheckCheck,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Circle,
  CircleHelp,
  ClipboardCheck,
  Clock3,
  Database,
  Download,
  ExternalLink,
  Eye,
  FileCheck2,
  FileClock,
  FileText,
  Folder,
  FolderOpen,
  Globe2,
  HardDrive,
  HeartPulse,
  KeyRound,
  LayoutDashboard,
  Loader2,
  LogOut,
  Menu,
  Monitor,
  Moon,
  MoreHorizontal,
  PieChart,
  Plus,
  RefreshCw,
  Search,
  Server,
  Settings2,
  Shield,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  Sun,
  Terminal,
  Timer,
  Trash2,
  Undo2,
  Wifi,
  X,
  XCircle,
} from "lucide-react";
import {
  BrowserRouter,
  NavLink,
  Route,
  Routes,
  useLocation,
  useNavigate,
} from "react-router-dom";
import "@fontsource-variable/inter";
import "@fontsource/noto-kufi-arabic/400.css";
import "@fontsource/noto-kufi-arabic/600.css";
import "@fontsource/noto-kufi-arabic/700.css";
import "@fontsource/noto-naskh-arabic/400.css";
import "@fontsource/noto-naskh-arabic/600.css";
import { DesignSystem } from "./design/DesignSystem";
import Alert from "@mui/material/Alert";
import Avatar from "@mui/material/Avatar";
import Button from "@mui/material/Button";
import Dialog from "@mui/material/Dialog";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import TextField from "@mui/material/TextField";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import IconButton from "@mui/material/IconButton";
import MenuItem from "@mui/material/MenuItem";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Table from "@mui/material/Table";
import TableBody from "@mui/material/TableBody";
import TableCell from "@mui/material/TableCell";
import TableContainer from "@mui/material/TableContainer";
import TableHead from "@mui/material/TableHead";
import TableRow from "@mui/material/TableRow";
import Typography from "@mui/material/Typography";
import "./style.css";
import "./brand.css";
import "./design/bridge.css";
import { api, clock, relative, type Row } from "./api";
import Recovery from "./Recovery";
import Restore from "./Restore";
import Timeline, { FILE_ACTION } from "./Timeline";
import Uploads from "./Uploads";
import Users from "./Users";
import Settings, { PasswordGate } from "./Settings";
import { AUDIT_ACTION } from "./auditActions";
import DateField from "./DateField";
import { Language, translate, useLang, type Lang } from "./lang";

const ToastContext = createContext<(message: string, bad?: boolean) => void>(
  () => {},
);
const useToast = () => useContext(ToastContext);
function Icon({
  icon: IconComponent,
  size = 18,
}: {
  icon: any;
  size?: number;
}) {
  return <IconComponent size={size} strokeWidth={1.75} />;
}
function Status({ online, label }: { online: boolean; label?: string }) {
  const { t } = useLang();
  return (
    <span className={`badge ${online ? "green" : "muted"}`}>
      <span className="status-dot" />
      {label || (online ? t("Online", "متصل") : t("Offline", "غير متصل"))}
    </span>
  );
}
function Result({ value }: { value: string }) {
  const { t } = useLang();
  const denied = value === "blocked",
    observed = value === "observed";
  return (
    <span className={`badge ${observed ? "blue" : denied ? "rose" : "green"}`}>
      {observed ? (
        <Eye size={12} />
      ) : denied ? (
        <XCircle size={12} />
      ) : (
        <CheckCircle2 size={12} />
      )}{" "}
      {observed
        ? t("Observed change", "تغيير ملحوظ")
        : denied
          ? t("Denied check", "فحص مرفوض")
          : t("Allowed check", "فحص مسموح")}
    </span>
  );
}
function OSBadge({ device }: { device: Row }) {
  return (
    <Badge
      tone={
        device.os_family === "linux"
          ? "purple"
          : device.os_family === "windows"
            ? "blue"
            : "muted"
      }
    >
      {device.os_family === "linux" ? (
        <Terminal size={11} />
      ) : (
        <Monitor size={11} />
      )}{" "}
      {device.os_family === "linux"
        ? "Linux"
        : device.os_family === "windows"
          ? "Windows"
          : "Unknown OS"}
    </Badge>
  );
}
function formatCapacity(used: any, total: any) {
  return total
    ? `${(Number(used || 0) / 1024).toFixed(1)} / ${(Number(total) / 1024).toFixed(1)} GB`
    : "Not reported";
}
function uptime(value: any) {
  if (value === null || value === undefined) return "Not reported";
  const seconds = Number(value);
  return `${Math.floor(seconds / 86400)}d ${Math.floor((seconds % 86400) / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`;
}
function Badge({
  children,
  tone = "muted",
}: {
  children: ReactNode;
  tone?: string;
}) {
  return <span className={`badge ${tone}`}>{children}</span>;
}
function Empty({
  title,
  description,
  icon: EmptyIcon = FolderOpen,
  action,
}: {
  title: string;
  description: string;
  icon?: any;
  action?: ReactNode;
}) {
  return (
    <div className="empty">
      <div className="empty-icon">
        <EmptyIcon size={25} />
      </div>
      <h3>{title}</h3>
      <p>{description}</p>
      {action}
    </div>
  );
}
function Loading() {
  const { t } = useLang();
  return (
    <div className="loading">
      <Loader2 className="spin" size={24} />
      <span>{t("Loading your workspace…")}</span>
    </div>
  );
}
function ErrorBox({ message, retry }: { message: string; retry: () => void }) {
  const { t } = useLang();
  return (
    <div className="error-box">
      <XCircle size={20} />
      <div>
        <strong>{t("We couldn’t load this view")}</strong>
        <p>{message}</p>
      </div>
      <button className="btn secondary" onClick={retry}>
        {t("Try again")}
      </button>
    </div>
  );
}
function useData(path: string, interval = 10000) {
  const [data, setData] = useState<any>(null),
    [error, setError] = useState(""),
    [refreshing, setRefreshing] = useState(false);
  const sequence = useRef(0);
  const load = useCallback(async () => {
    const request = ++sequence.current;
    setRefreshing(true);
    try {
      const result = await api(path);
      if (request === sequence.current) {
        setData(result);
        setError("");
      }
    } catch (e) {
      if (request === sequence.current) setError((e as Error).message);
    } finally {
      if (request === sequence.current) setRefreshing(false);
    }
  }, [path]);
  useEffect(() => {
    void load();
    const id = window.setInterval(load, interval);
    return () => {
      clearInterval(id);
      sequence.current++;
    };
  }, [load, interval]);
  return { data, error, load, refreshing };
}
function PageHeader({
  eyebrow,
  title,
  description,
  children,
}: {
  eyebrow: string;
  title: string;
  description: string;
  children?: ReactNode;
}) {
  return (
    <div className="page-heading">
      <div>
        <div className="eyebrow">{eyebrow}</div>
        <h1>{title}</h1>
        <p>{description}</p>
      </div>
      <div className="heading-actions">{children}</div>
    </div>
  );
}
function Panel({
  title,
  description,
  action,
  children,
  className = "",
}: {
  title: string;
  description?: string;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`panel ${className}`}>
      <div className="panel-heading">
        <div>
          <h2>{title}</h2>
          {description && <p>{description}</p>}
        </div>
        {action}
      </div>
      {children}
    </section>
  );
}
function Modal({
  title,
  description,
  children,
  onClose,
}: {
  title: string;
  description?: string;
  children: ReactNode;
  onClose: () => void;
}) {
  const { t } = useLang();
  const dialog = useRef<HTMLElement>(null),
    close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const previous = document.activeElement as HTMLElement;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    if (!dialog.current?.contains(document.activeElement))
      dialog.current
        ?.querySelector<HTMLElement>("button,input,select,textarea")
        ?.focus();
    const handler = (e: KeyboardEvent) => {
      if (e.key === "Escape") close.current();
      if (e.key === "Tab") {
        const elements = Array.from(
          dialog.current?.querySelectorAll<HTMLElement>(
            'button:not(:disabled),a[href],input,select,textarea,[tabindex="0"]',
          ) || [],
        ).filter((el) => el.offsetParent !== null);
        const first = elements[0],
          last = elements[elements.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last?.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first?.focus();
        }
      }
    };
    window.addEventListener("keydown", handler);
    return () => {
      window.removeEventListener("keydown", handler);
      document.body.style.overflow = overflow;
      previous?.focus();
    };
  }, []);
  return (
    <div
      className="modal-backdrop"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <section
        ref={dialog}
        className="modal"
        role="dialog"
        aria-modal="true"
        aria-label={title}
      >
        <div className="modal-head">
          <div>
            <h2>{title}</h2>
            {description && <p>{description}</p>}
          </div>
          <button
            className="icon-btn"
            aria-label={t("Close dialog")}
            onClick={onClose}
          >
            <X size={20} />
          </button>
        </div>
        {children}
      </section>
    </div>
  );
}

function Login({ onLogin }: { onLogin: (value: any) => void }) {
  const { t, toggle, lang } = useLang();
  const [username, setUsername] = useState(""),
    [password, setPassword] = useState(""),
    [error, setError] = useState(""),
    [code, setCode] = useState(""),
    [needsCode, setNeedsCode] = useState(false),
    [busy, setBusy] = useState(false);
  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      const result = await api("/login", {
        method: "POST",
        body: JSON.stringify({ username, password, code }),
      });
      onLogin(result);
    } catch (e) {
      const message = (e as Error).message;
      setError(message);
      // A second factor is asked for only after the password was right.
      if (/code/i.test(message)) setNeedsCode(true);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="login-page">
      <div className="login-art">
        <div className="login-brand">
          <div className="brand-icon">
            <img src="/brand/nile-of-hope.png" alt={t("Nile of Hope Hospital", "مستشفى نيل الأمل")} />
          </div>
          <span>
            {t("NILE OF HOPE", "نيل الأمل")}
            <small>{t("FILEGUARD", "FileGuard")}</small>
          </span>
        </div>
        <div className="login-art-body">
          <Badge tone="glass">
            <span className="status-dot" /> {t("HOSPITAL SECURITY WORKSPACE", "مساحة عمل أمان المستشفى")}
          </Badge>
          <h1>
            {t("A clearer view.", "رؤية أوضح.")}
            <br />
            {t("A stronger connection.", "ارتباط أقوى.")}
          </h1>
          <p>
            {t("Your endpoints, shared files, and access activity.", "أجهزتك وملفاتك المشتركة ونشاط الوصول.")}
            <br />
            {t(
              "One focused workspace for your hospital IT team.",
              "مساحة عمل واحدة مركزة لفريق تقنية المعلومات في مستشفاك.",
            )}
          </p>
          <div className="orbital">
            <div className="orbit orbit-one" />
            <div className="orbit orbit-two" />
            <div className="orbit orbit-three" />
            <div className="orbit-center">
              <ShieldCheck size={54} />
            </div>
            <div className="orbit-node node-one">
              <Monitor size={22} />
            </div>
            <div className="orbit-node node-two">
              <Database size={22} />
            </div>
            <div className="orbit-node node-three">
              <Folder size={22} />
            </div>
            <div className="orbit-label">
              <span className="status-dot" /> {t("Visibility starts with connection", "الرؤية تبدأ بالاتصال")}
            </div>
          </div>
        </div>
        <div className="login-art-foot">
          <ShieldCheck size={15} /> {t("Built for hospital IT operations", "مصمم لعمليات تقنية المعلومات في المستشفيات")}
        </div>
      </div>
      <div className="login-form-side">
        <button className="btn text login-language" onClick={toggle}>
          <Globe2 size={16} />
          {lang === "en" ? "العربية" : "English"}
        </button>
        <div className="login-content">
          <div className="login-symbol">
            <ShieldCheck size={27} />
          </div>
          <div className="eyebrow">{t("YOUR SECURITY WORKSPACE", "مساحة عمل الأمان")}</div>
          <h2>{t("Welcome back.", "مرحباً بعودتك.")}</h2>
          <p>{t("Sign in to your FileGuard console.", "سجل الدخول إلى وحدة إدارة الملفات.")}</p>
          <Box component="form" onSubmit={submit} sx={{ display: "grid", gap: 1.5, mt: 2 }}>
            <TextField
              autoFocus
              required
              name="username"
              autoComplete="username"
              label={t("Username", "اسم المستخدم")}
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              slotProps={{ htmlInput: { dir: "auto" } }}
            />
            <TextField
              required
              type="password"
              name="password"
              autoComplete="current-password"
              label={t("Password", "كلمة المرور")}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
            {needsCode && (
              <TextField
                required
                name="code"
                inputMode="numeric"
                autoComplete="one-time-code"
                label={t("Code from your authenticator app", "الكود من تطبيق المصادقة")}
                placeholder="123456"
                value={code}
                onChange={(e) => setCode(e.target.value)}
                slotProps={{ htmlInput: { dir: "ltr" } }}
              />
            )}
            {error && (
              <Alert severity="error" role="alert">
                {error}
              </Alert>
            )}
            <Button
              type="submit"
              variant="contained"
              size="large"
              disabled={busy}
              endIcon={busy ? undefined : <ArrowRight size={17} />}
              sx={{ mt: 0.5 }}
            >
              {busy ? <Loader2 className="spin" size={17} /> : t("Sign in to workspace", "تسجيل الدخول")}
            </Button>
          </Box>
          <div className="login-note">
            <Shield size={15} />
            <span>
              {t(
                "For authorized hospital personnel. Sign-in activity is recorded.",
                "للموظفين المصرح لهم. يتم تسجيل نشاط الدخول.",
              )}
            </span>
          </div>
        </div>
        <div className="login-copyright">
          © {new Date().getFullYear()} {t("Nile of Hope Hospital", "مستشفى نيل الأمل")}{" "}
          <span>{t("FileGuard", "FileGuard")}</span>
        </div>
      </div>
    </div>
  );
}

const navItems = [
  { path: "/", icon: LayoutDashboard, en: "Overview", ar: "نظرة عامة" },
  { path: "/recovery", icon: FileClock, en: "Recovery & versions", ar: "الاستعادة والإصدارات" },
  { path: "/restore", icon: Undo2, en: "Restore my files", ar: "استعادة ملفاتي" },
  { path: "/uploads", icon: FileCheck2, en: "Upload approvals", ar: "موافقات الرفع" },
  { path: "/devices", icon: Monitor, en: "Devices", ar: "الأجهزة" },
  {
    path: "/activity",
    icon: Activity,
    en: "File activity",
    ar: "نشاط الملفات",
  },
  {
    path: "/shares",
    icon: FolderOpen,
    en: "Shared folders",
    ar: "المجلدات المشتركة",
  },
  {
    path: "/approvals",
    icon: ClipboardCheck,
    en: "Access requests",
    ar: "طلبات الوصول",
  },
  { path: "/audit", icon: FileCheck2, en: "Audit trail", ar: "سجل التدقيق" },
  {
    path: "/timeline",
    icon: Timer,
    en: "Forensic timeline",
    ar: "الخط الزمني",
  },
  {
    path: "/usage",
    icon: PieChart,
    en: "Share usage",
    ar: "استخدام المشاركات",
  },
  {
    path: "/settings",
    icon: SlidersHorizontal,
    en: "Settings",
    ar: "الإعدادات",
  },
  {
    path: "/users",
    icon: ShieldCheck,
    en: "Console accounts",
    ar: "حسابات الكونسول",
    adminOnly: true,
  },
];
function Shell({ session, onLogout }: { session: any; onLogout: () => void }) {
  const { t, lang, toggle } = useLang(),
    location = useLocation(),
    navigate = useNavigate();
  const [connectionLost, setConnectionLost] = useState(false);
  useEffect(() => {
    const offline = () => setConnectionLost(true),
      online = () => setConnectionLost(false);
    window.addEventListener("backend-offline", offline);
    window.addEventListener("backend-online", online);
    return () => {
      window.removeEventListener("backend-offline", offline);
      window.removeEventListener("backend-online", online);
    };
  }, []);
  const [open, setOpen] = useState(false),
    [query, setQuery] = useState(""),
    [help, setHelp] = useState(false);
  const [dark, setDark] = useState(
    () => localStorage.getItem("nile-theme") === "dark",
  );
  useEffect(() => {
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    localStorage.setItem("nile-theme", dark ? "dark" : "light");
  }, [dark]);
  useEffect(() => setOpen(false), [location.pathname]);
  const current = navItems.find((i) => i.path === location.pathname);
  const section = current
    ? t(current.en, current.ar)
    : t("System & database", "النظام وقاعدة البيانات");
  const monitoring = !session.remote_commands && !session.directory_writes;
  return (
    <div className="app-layout">
      <button
        className={`sidebar-scrim ${open ? "visible" : ""}`}
        aria-label={t("Close navigation")}
        onClick={() => setOpen(false)}
      />
      <aside className={`sidebar ${open ? "open" : ""}`}>
        <NavLink to="/" className="brand">
          <div className="brand-icon">
            <img src="/brand/nile-of-hope.png" alt={t("Nile of Hope Hospital")} />
          </div>
          <span>
            {t("NileHope")}<small>{t("FILEGUARD")}</small>
          </span>
        </NavLink>
        <div className="workspace-picker">
          <div className="workspace-mark">{t("NH")}</div>
          <div>
            <b>{t("Hospital workspace", "مساحة عمل المستشفى")}</b>
            <small>{t("File protection & recovery")}</small>
          </div>
          <ShieldCheck size={16} />
        </div>
        <div className="nav-label">{t("WORKSPACE", "مساحة العمل")}</div>
        <nav>
          {navItems
            .filter((item: any) => !item.adminOnly || session.role === "admin")
            .map((item) => (
            <NavLink
              key={item.path}
              to={item.path}
              end={item.path === "/"}
              className={({ isActive }) =>
                isActive ? "nav-item active" : "nav-item"
              }
            >
              <Icon icon={item.icon} />
              <span>{t(item.en, item.ar)}</span>
              {item.path === "/devices" && <span className="nav-chip">{t("IT")}</span>}
            </NavLink>
          ))}
        </nav>
        <div className="nav-label system-label">
          {t("ADMINISTRATION", "الإدارة")}
        </div>
        <NavLink
          to="/system"
          className={({ isActive }) =>
            isActive ? "nav-item active" : "nav-item"
          }
        >
          <Settings2 size={19} />
          <span>{t("System & database", "النظام وقاعدة البيانات")}</span>
        </NavLink>
        <div className="sidebar-bottom">
          <div className="mode-card">
            <div className="mode-icon">
              <Eye size={18} />
            </div>
            <b>
              {monitoring
                ? t("Observe first.", "المراقبة أولاً.")
                : t("Controls available", "التحكم متاح")}
            </b>
            <p>
              {monitoring
                ? t(
                    "Monitoring is active. Endpoint restrictions are not applied.",
                    "المراقبة نشطة دون تطبيق قيود على الأجهزة.",
                  )
                : t(
                    "Review changes before sending endpoint commands.",
                    "راجع التغييرات قبل إرسال الأوامر.",
                  )}
            </p>
            <NavLink to="/system">
              {t("View configuration", "عرض الإعدادات")}
              <ArrowUpRight size={14} />
            </NavLink>
          </div>
          <button className="sidebar-help" onClick={() => setHelp(true)}>
            <CircleHelp size={17} />
            {t("Deployment guide", "دليل النشر")}
            <ArrowUpRight size={14} />
          </button>
          <div className="sidebar-user">
            <div className="avatar">
              {session.user.slice(0, 2).toUpperCase()}
            </div>
            <div>
              <b>{session.user}</b>
              <small>{t("Administrator", "مسؤول النظام")}</small>
            </div>
            <button
              className="icon-btn"
              title={t("Sign out", "خروج")}
              aria-label={t("Sign out")}
              onClick={onLogout}
            >
              <LogOut size={17} />
            </button>
          </div>
        </div>
      </aside>
      <div className="main-wrap">
        <header className="topbar">
          <div className="breadcrumb">
            <button
              className="icon-btn mobile-menu"
              aria-label={t("Open navigation")}
              onClick={() => setOpen(true)}
            >
              <Menu size={21} />
            </button>
            <span className="breadcrumb-root">
              {t("Workspace", "مساحة العمل")}
            </span>
            <ChevronRight size={14} />
            <b>{section}</b>
          </div>
          <div className="topbar-right">
            <form
              className="global-search"
              onSubmit={(e) => {
                e.preventDefault();
                navigate(`/devices?q=${encodeURIComponent(query)}`);
              }}
            >
              <Search size={16} />
              <input
                aria-label={t("Search devices")}
                placeholder={t("Search endpoints…", "ابحث عن جهاز…")}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
              <kbd>↵</kbd>
            </form>
            <button
              className="icon-btn"
              aria-label={dark ? t("Use light theme") : t("Use dark theme")}
              onClick={() => setDark(!dark)}
            >
              {dark ? <Sun size={18} /> : <Moon size={18} />}
            </button>
            <button className="language-button" onClick={toggle}>
              {lang === "en" ? "عربي" : "EN"}
            </button>
            <NavLink
              className="icon-btn notification-button"
              aria-label={t("View access requests")}
              to="/approvals"
            >
              <Bell size={18} />
            </NavLink>
            <div className="topbar-avatar">
              {session.user.slice(0, 1).toUpperCase()}
            </div>
          </div>
        </header>
        {session.environment === "test" && (
          <div className="test-strip">
            <span className="test-label">{t("TEST WORKSPACE")}</span>
            <span>
              {t(
                "Synthetic lab devices are clearly labeled. No live hospital connection is implied.",
                "الأجهزة التجريبية محددة بوضوح. لا يعني ذلك الاتصال الفعلي بالمستشفى.",
              )}
            </span>
          </div>
        )}
        <main className="main-content">
          {connectionLost && (
            <div className="form-error connection-alert" role="alert">
              <Wifi size={16} />
              {t(
                "Connection interrupted. Last received data is shown while we reconnect.",
                "انقطع الاتصال. تُعرض آخر بيانات مستلمة حتى إعادة الاتصال.",
              )}
            </div>
          )}
          <Routes>
            <Route path="/" element={<Overview session={session} />} />
            <Route path="/recovery" element={<Recovery />} />
            <Route path="/restore" element={<Restore session={session} />} />
            <Route path="/uploads" element={<Uploads enabled={Boolean(session.upload_approval_enabled)} />} />
            <Route path="/devices" element={<Devices session={session} />} />
            <Route path="/activity" element={<FileActivity />} />
            <Route path="/shares" element={<Shares />} />
            <Route
              path="/approvals"
              element={<Approvals session={session} />}
            />
            <Route path="/timeline" element={<Timeline />} />
            <Route path="/audit" element={<Audit session={session} />} />
            <Route
              path="/usage"
              element={
                session.role === "admin" || session.role === "approver" ? (
                  <Usage />
                ) : (
                  <Empty
                    title={t("Approvers only")}
                    description="Share usage names people and what they keep, so it is limited to administrators and approvers."
                    icon={ShieldCheck}
                  />
                )
              }
            />
            <Route
              path="/users"
              element={
                session.role === "admin" ? (
                  <Users />
                ) : (
                  <Empty
                    title={t("Administrators only")}
                    description="This page manages console accounts."
                  />
                )
              }
            />
            <Route path="/settings" element={<Settings session={session} />} />
            <Route path="/system" element={<System />} />
            <Route
              path="*"
              element={
                <Empty
                  title={t("Page not found")}
                  description={t(
                    "Choose a page from the workspace navigation.",
                    "اختر صفحة من قائمة مساحة العمل.",
                  )}
                />
              }
            />
          </Routes>
          <footer className="workspace-footer">
            <span>
              {t("Nile of Hope")} <span className="footer-dot">·</span>{" "}
              {t("FileGuard", "مركز إدارة الملفات")}
            </span>
            <span>
              <span className="tiny-dot" />
              {t(
                "Console metadata. Recovery copies stay with the agent.",
                "تعرض الوحدة بيانات الأحداث وتبقى نسخ الاستعادة لدى الوكيل.",
              )}
            </span>
          </footer>
        </main>
      </div>
      {help && (
        <Modal
          title={t("Connect your hospital", "ربط المستشفى")}
          description="Deployment overview"
          onClose={() => setHelp(false)}
        >
          <div className="guide-steps">
            {[
              [
                "01",
                "Prepare the server",
                "Run the container stack on a Linux VM or a Linux VM hosted by Hyper-V on Windows Server.",
              ],
              [
                "02",
                "Establish trust",
                "Configure the hospital DNS name and a trusted HTTPS certificate.",
              ],
              [
                "03",
                "Enroll an agent",
                "Install the Windows agent on one pilot PC and on EXAMPLE-FILE01 in file-server mode.",
              ],
              [
                "04",
                "Validate the feed",
                "Confirm real heartbeats and events from \\EXAMPLE-FILE01\\E before extending the deployment.",
              ],
            ].map(([number, title, text]) => (
              <div key={number}>
                <span>{number}</span>
                <section>
                  <h3>{title}</h3>
                  <p>{text}</p>
                </section>
              </div>
            ))}
          </div>
          <div className="modal-foot">
            <button
              className="btn primary"
              onClick={() => {
                setHelp(false);
                navigate("/system");
              }}
            >
              {t("View connection status")}
              <ArrowRight size={16} />
            </button>
          </div>
        </Modal>
      )}
    </div>
  );
}

function ActivityChart({ week }: { week: Row[] }) {
  const { t } = useLang();
  const [hover, setHover] = useState<number | null>(null);
  const width = 640,
    height = 185,
    pad = 14;
  const maximum = Math.max(
    4,
    ...week.map(
      (x) => Number(x.allowed) + Number(x.blocked) + Number(x.observed || 0),
    ),
  );
  function points(key: string) {
    return week.map((d, i) => [
      pad + (i * (width - 2 * pad)) / 6,
      150 - (Number(d[key] || 0) / maximum) * 122,
    ]);
  }
  const allowed = points("allowed"),
    denied = points("blocked"),
    observed = points("observed");
  const path = (values: number[][]) =>
    values.map((p, i) => `${i === 0 ? "M" : "L"}${p[0]},${p[1]}`).join(" ");
  return (
    <div className="activity-chart">
      <div className="chart-y">
        <span>{maximum}</span>
        <span>{Math.round(maximum / 2)}</span>
        <span>0</span>
      </div>
      <svg
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label={t(
          "Access checks and observed file changes during the last seven days",
          "فحوص الوصول المسموحة والمرفوضة خلال الأسبوع",
        )}
      >
        <defs>
          <linearGradient id="activity-fill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#1d9b82" stopOpacity=".18" />
            <stop offset="100%" stopColor="#1d9b82" stopOpacity="0" />
          </linearGradient>
        </defs>
        {[28, 89, 150].map((y) => (
          <line
            key={y}
            x1="0"
            x2={width}
            y1={y}
            y2={y}
            className="chart-grid"
          />
        ))}
        <path
          d={`${path(allowed)} L${width - pad},150 L${pad},150 Z`}
          fill="url(#activity-fill)"
        />
        <path
          d={path(allowed)}
          fill="none"
          stroke="#269d87"
          strokeWidth="2.5"
          strokeLinejoin="round"
        />
        <path
          d={path(denied)}
          fill="none"
          stroke="#a495d0"
          strokeWidth="2"
          strokeDasharray="5 4"
          strokeLinejoin="round"
        />
        <path
          d={path(observed)}
          fill="none"
          stroke="#6d99c1"
          strokeWidth="2"
          strokeLinejoin="round"
        />
        {week.map((d, i) => (
          <g
            key={i}
            onMouseEnter={() => setHover(i)}
            onMouseLeave={() => setHover(null)}
          >
            <rect
              x={pad + (i * (width - 2 * pad)) / 6 - 25}
              y="0"
              width="50"
              height="160"
              fill="transparent"
            />
            <text
              x={allowed[i][0]}
              y="177"
              textAnchor="middle"
              className="chart-day"
            >
              {d.label}
            </text>
            {hover === i && (
              <>
                <line
                  x1={allowed[i][0]}
                  x2={allowed[i][0]}
                  y1="0"
                  y2="150"
                  stroke="#a7bdb4"
                  strokeDasharray="3 4"
                />
                <circle
                  cx={allowed[i][0]}
                  cy={allowed[i][1]}
                  r="4"
                  fill="#269d87"
                  stroke="white"
                  strokeWidth="2"
                />
              </>
            )}
          </g>
        ))}
      </svg>
      {hover !== null && (
        <div className="chart-tooltip">
          {week[hover].label}: {week[hover].allowed} {t("allowed ·")}{" "}
          {week[hover].blocked} {t("denied ·")} {week[hover].observed || 0} {t("file changes")}
        </div>
      )}
    </div>
  );
}
const HEALTH_TITLES: Record<string, [string, string]> = {
  database: ["Database", "قاعدة البيانات"],
  worker: ["Background worker", "خدمة الخلفية"],
  agent_intake: ["Agent intake", "استقبال الأجهزة"],
  agents: ["Agents reporting", "الأجهزة المبلّغة"],
  commands: ["Command queue", "أوامر الانتظار"],
  storage: ["Disk space", "مساحة القرص"],
};

function Overview({ session }: { session: any }) {
  const { t } = useLang(),
    { data, error, load, refreshing } = useData("/overview");
  const [acknowledging, setAcknowledging] = useState(0);
  const canAcknowledge = ["approver", "admin"].includes(session?.role);
  async function acknowledge(id: number) {
    setAcknowledging(id);
    try {
      await api(`/burst/alerts/${id}/acknowledge`, { method: "POST", body: "{}" });
      await load();
    } catch {
      // the banner keeps the alert on screen; the Settings page shows the error
    } finally {
      setAcknowledging(0);
    }
  }
  if (!data)
    return error ? <ErrorBox message={error} retry={load} /> : <Loading />;
  const s = data.stats;
  const metrics = [
    {
      label: t("Enrolled endpoints", "الأجهزة المسجلة"),
      value: s.total,
      icon: Monitor,
      note: `${s.online} ${t("online right now", "متصل الآن")}`,
      tone: "teal",
      extra: t("Fleet visibility", "رؤية الأجهزة"),
    },
    {
      label: t("Monitored shares", "المشاركات المراقبة"),
      value: s.shares,
      icon: FolderOpen,
      note: t("Explicitly registered paths", "مسارات مسجلة للمراقبة"),
      tone: "blue",
      extra: t("Metadata only", "بيانات الأحداث فقط"),
    },
    {
      label: t("File events logged", "أحداث الملفات المسجلة"),
      value: s.events,
      icon: Activity,
      note: t(
        "Access checks and observed changes",
        "فحوص الوصول وتغييرات الملفات",
      ),
      tone: "purple",
      extra: t("Agent-reported", "تقارير العملاء"),
    },
    {
      label: t("Pending requests", "الطلبات المعلقة"),
      value: s.pending,
      icon: ClipboardCheck,
      note: t("Awaiting administrator review", "بانتظار مراجعة المسؤول"),
      tone: "orange",
      extra: s.pending
        ? t("Needs attention", "يتطلب المراجعة")
        : t("All caught up", "لا طلبات معلقة"),
    },
  ];
  return (
    <>
      <PageHeader
        eyebrow={t("YOUR HOSPITAL, AT A GLANCE", "المستشفى في لمحة")}
        title={t("Security overview", "نظرة عامة على الأمان")}
        description={t(
          "A clear picture of your endpoints and shared-file activity.",
          "صورة واضحة لأجهزتك ونشاط الملفات المشتركة.",
        )}
      >
        <button className="btn secondary" onClick={load}>
          <RefreshCw size={15} className={refreshing ? "spin" : ""} />
          {t("Refresh", "تحديث")}
        </button>
        <NavLink to="/devices" className="btn primary">
          <Plus size={16} />
          {t("Connect an endpoint", "ربط جهاز")}
        </NavLink>
      </PageHeader>
      {data.security_alerts?.length > 0 && (
        <div className="burst-banner" role="alert">
          <div className="burst-banner-icon">
            <ShieldAlert size={22} />
          </div>
          <div className="burst-banner-body">
            <b>
              {t(
                "A machine is deleting or rewriting files far faster than normal.",
                "جهاز بيعمل حذف أو تعديل لملفات بمعدل أعلى بكتير من الطبيعي.",
              )}
            </b>
            <p>
              {t(
                "This is the shape of a ransomware run. It can also be a migration or a backup job: check the account on that machine before acting. Recovery copies are under Recovery.",
                "ده شكل هجوم فدية، وممكن كمان يكون نقل بيانات أو نسخ احتياطي. راجع الحساب اللي شغال على الجهاز قبل أي إجراء. نسخ الاستعادة موجودة في صفحة الاستعادة.",
              )}
            </p>
            <ul>
              {data.security_alerts.map((alert: Row) => (
                <li key={alert.id}>
                  <b>{alert.device}</b>
                  <span>{alert.detail}</span>
                  <time>{relative(alert.ts)}</time>
                  {canAcknowledge && (
                    <button
                      className="btn secondary"
                      type="button"
                      disabled={acknowledging === alert.id}
                      onClick={() => void acknowledge(alert.id)}
                    >
                      <Check size={14} />
                      {t("Acknowledge", "تم الاطلاع")}
                    </button>
                  )}
                </li>
              ))}
            </ul>
            <NavLink to="/settings" className="text-link">
              {t("Detection settings", "إعدادات الكشف")}
              <ArrowRight size={14} />
            </NavLink>
          </div>
        </div>
      )}
      <div className="overview-banner">
        <div className="overview-banner-icon">
          <Eye size={21} />
        </div>
        <div>
          <b>
            {t(
              "Visibility first. Your monitoring workspace is ready.",
              "المراقبة أولاً. مساحة العمل جاهزة.",
            )}
          </b>
          <p>
            {t(
              "Review connections and access checks before enabling endpoint controls.",
              "راجع الاتصالات وفحوص الوصول قبل تفعيل التحكم بالأجهزة.",
            )}
          </p>
        </div>
        <NavLink to="/system">
          {t("View system status", "حالة النظام")}
          <ArrowRight size={16} />
        </NavLink>
      </div>
      <Box
        sx={{
          display: "grid",
          gridTemplateColumns: { xs: "1fr", sm: "repeat(2, 1fr)", lg: "repeat(4, 1fr)" },
          gap: 2,
          mb: 2,
        }}
      >
        {metrics.map((m) => (
          <Paper key={m.label} variant="outlined" sx={{ p: 2, borderRadius: 3 }}>
            <Stack direction="row" alignItems="flex-start" spacing={1} sx={{ mb: 1 }}>
              <Typography variant="overline" sx={{ flex: 1, lineHeight: 1.6 }}>
                {m.label}
              </Typography>
              <Avatar
                variant="rounded"
                sx={{ width: 30, height: 30, bgcolor: "primary.light", color: "primary.main" }}
              >
                <m.icon size={16} />
              </Avatar>
            </Stack>
            <Typography
              variant="h1"
              component="div"
              sx={{ fontSize: 30, lineHeight: 1.2, fontFamily: '"Noto Kufi Arabic", Inter, sans-serif' }}
            >
              <bdi dir="auto">{Number(m.value).toLocaleString()}</bdi>
            </Typography>
            <Typography variant="caption" sx={{ display: "block", mt: 0.5 }}>
              {m.extra}
            </Typography>
            <Stack direction="row" spacing={0.75} alignItems="center" sx={{ mt: 1.25 }}>
              <Box
                sx={{ width: 7, height: 7, borderRadius: "50%", bgcolor: "primary.main", flexShrink: 0 }}
              />
              <Typography variant="body2" color="text.secondary">
                {m.note}
              </Typography>
            </Stack>
          </Paper>
        ))}
      </Box>
      {data.health && (
        <Panel
          title={t("Server health", "حالة الخادم")}
          description={t(
            "What the console, the database, the worker and the agents are doing right now",
            "حالة اللوحة وقاعدة البيانات وخدمة الخلفية والأجهزة الآن",
          )}
          action={
            <Badge
              tone={
                data.health.state === "ok"
                  ? "green"
                  : data.health.state === "warn"
                    ? "orange"
                    : "rose"
              }
            >
              {data.health.state === "ok"
                ? t("All healthy", "كله سليم")
                : data.health.state === "warn"
                  ? t("Check needed", "يحتاج مراجعة")
                  : t("Attention", "تحذير")}
            </Badge>
          }
        >
          <div className="health-grid">
            {data.health.cards.map((card: Row) => (
              <div className={`health-card ${card.state}`} key={card.key}>
                <div className="health-head">
                  <span className={`health-dot ${card.state}`} />
                  {t(...(HEALTH_TITLES[card.key] || [card.key, card.key]))}
                </div>
                <div className="health-value">
                  <bdi dir="auto">{healthValue(card, t)}</bdi>
                </div>
                <p>{healthDetail(card, t)}</p>
              </div>
            ))}
          </div>
        </Panel>
      )}
      <div className="dashboard-row">
        <Panel
          title={t("File access activity", "نشاط الوصول للملفات")}
          description={t(
            "Access checks and file changes over the last 7 days",
            "فحوص الوصول المبلغ عنها خلال ٧ أيام",
          )}
          action={
            <Badge>
              <Clock3 size={12} />
              {t("Last 7 days", "آخر ٧ أيام")}
            </Badge>
          }
          className="chart-panel"
        >
          <div className="chart-summary">
            <div>
              <strong>
                {data.week
                  .reduce(
                    (sum: number, d: Row) =>
                      sum +
                      Number(d.allowed) +
                      Number(d.blocked) +
                      Number(d.observed || 0),
                    0,
                  )
                  .toLocaleString()}
              </strong>
              <span>{t("total observations", "إجمالي الملاحظات")}</span>
            </div>
            <div className="chart-legend">
              <span>
                <i className="legend-dot allowed" />
                {t("Allowed", "مسموح")}
              </span>
              <span>
                <i className="legend-dot denied" />
                {t("Denied", "مرفوض")}
              </span>
            </div>
          </div>
          <ActivityChart week={data.week} />
          <div className="chart-foot">
            <CircleHelp size={13} />
            {t(
              "Access checks describe permissions evaluated, not confirmed file deletion.",
              "فحص الوصول لا يثبت حدوث حذف فعلي للملف.",
            )}
          </div>
        </Panel>
        <Panel
          title={t("Fleet health", "حالة الأجهزة")}
          description={t(
            "Connection status across your workspace",
            "حالة الاتصال في مساحة العمل",
          )}
          action={
            <span className="small-icon">
              <HeartPulse size={17} />
            </span>
          }
          className="fleet-panel"
        >
          <div className="fleet-ring">
            <svg viewBox="0 0 148 148">
              <circle
                cx="74"
                cy="74"
                r="61"
                fill="none"
                stroke="var(--border)"
                strokeWidth="10"
              />
              <circle
                cx="74"
                cy="74"
                r="61"
                fill="none"
                stroke="#269d87"
                strokeWidth="10"
                strokeLinecap="round"
                strokeDasharray={`${s.total ? (s.online / s.total) * 383 : 0} 383`}
                transform="rotate(-90 74 74)"
              />
            </svg>
            <div>
              <strong>
                {s.total ? Math.round((s.online / s.total) * 100) : 0}
                <small>%</small>
              </strong>
              <span>{t("online", "متصل")}</span>
            </div>
          </div>
          <div className="fleet-stat">
            <span>
              <i className="legend-dot allowed" />
              {t("Online endpoints", "أجهزة متصلة")}
            </span>
            <b>{s.online}</b>
          </div>
          <div className="fleet-stat">
            <span>
              <i className="legend-dot offline" />
              {t("Offline endpoints", "أجهزة غير متصلة")}
            </span>
            <b>{s.offline}</b>
          </div>
          <NavLink to="/devices" className="panel-bottom-link">
            {t("View all endpoints", "عرض جميع الأجهزة")}
            <ArrowRight size={15} />
          </NavLink>
        </Panel>
      </div>
      <div className="dashboard-lower">
        <Panel
          title={t("Recent endpoints", "أحدث الأجهزة")}
          description={t(
            "A live view of your enrolled devices",
            "عرض الأجهزة المسجلة",
          )}
          action={
            <NavLink to="/devices" className="text-link">
              {t("View all", "عرض الكل")}
              <ArrowUpRight size={14} />
            </NavLink>
          }
        >
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>{t("ENDPOINT", "الجهاز")}</th>
                  <th>{t("ADDRESS", "العنوان")}</th>
                  <th>{t("STATUS", "الحالة")}</th>
                  <th>{t("LAST SEEN", "آخر ظهور")}</th>
                </tr>
              </thead>
              <tbody>
                {data.devices.map((d: Row) => (
                  <tr key={d.id}>
                    <td>
                      <NavLink
                        to={`/devices?device=${d.id}`}
                        className="device-cell"
                      >
                        <span className="device-icon">
                          <Monitor size={17} />
                        </span>
                        <span>
                          <b>{d.hostname}</b>
                          <small>
                            {d.department || t("Unassigned", "غير محدد")}
                            {d.simulated && " · Synthetic"}
                          </small>
                        </span>
                      </NavLink>
                    </td>
                    <td>
                      <code>{d.ip || "—"}</code>
                    </td>
                    <td>
                      <Status online={d.online} />
                    </td>
                    <td className="text-muted">{relative(d.last_seen)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!data.devices.length && (
            <Empty
              title={t("Your fleet starts here", "ابدأ ربط أجهزتك")}
              description={t(
                "Enroll a Windows or Linux agent to see its connection and heartbeat.",
                "سجل عميلاً على Windows لعرض حالة اتصاله.",
              )}
              icon={Monitor}
            />
          )}
        </Panel>
        <Panel
          title={t("Latest activity", "أحدث النشاطات")}
          description={t(
            "The latest observations from your agents",
            "آخر ملاحظات العملاء",
          )}
          action={
            <NavLink to="/activity" className="text-link">
              {t("View feed", "عرض النشاط")}
              <ArrowUpRight size={14} />
            </NavLink>
          }
        >
          <div className="activity-feed">
            {data.activity.map((event: Row) => (
              <div className="feed-item" key={event.id}>
                <span
                  className={`feed-icon ${event.result === "blocked" ? "rose" : "teal"}`}
                >
                  {event.result === "blocked" ? (
                    <FileClock size={17} />
                  ) : (
                    <FileCheck2 size={17} />
                  )}
                </span>
                <div>
                  <b>{event.device}</b>
                  <p>
                    {event.file?.split(/[\\/]/).pop() || "File access check"}
                  </p>
                  <small>
                    {event.result === "blocked"
                      ? t("Denied access check", "فحص وصول مرفوض")
                      : event.result === "observed"
                        ? t("Observed file change", "تغيير ملف ملحوظ")
                        : t("Allowed access check", "فحص وصول مسموح")}
                  </small>
                </div>
                <time>{relative(event.ts)}</time>
              </div>
            ))}
          </div>
          {!data.activity.length && (
            <Empty
              title={t("Listening for activity", "بانتظار النشاط")}
              description={t(
                "File-server agents will send observed access checks here.",
                "ستظهر فحوص الوصول من عملاء خوادم الملفات هنا.",
              )}
              icon={Activity}
            />
          )}
        </Panel>
      </div>
      <div className="bottom-status">
        <span>
          <span className="tiny-dot" />
          {t("Updated", "آخر تحديث")}{" "}
          {new Date(data.updated_at).toLocaleTimeString([], {
            hour: "2-digit",
            minute: "2-digit",
          })}
        </span>
        <span>
          {t("Refreshes every 10 seconds", "تحديث كل ١٠ ثوانٍ")}
          <RefreshCw size={12} />
        </span>
      </div>
    </>
  );
}

/** The four rollout groups, named for a person rather than for the database. */
function ringLabel(value: string, t: (en: string, ar?: string) => string) {
  const labels: Record<string, [string, string]> = {
    pilot: ["Pilot", "التجريبية"],
    ring20: ["First batch", "الدفعة الأولى"],
    ring50: ["Second batch", "الدفعة الثانية"],
    all: ["Everyone else", "بقية الأجهزة"],
  };
  const pair = labels[value] || [value, value];
  return t(pair[0], pair[1]);
}

/** The role sentence an agent reports is English; the console says the same thing in Arabic. */
// The tile's value, in the console's language. Numbers stay as they are and are isolated so a
// value like "0 of 6" cannot be reordered by the surrounding Arabic.
function healthValue(card: Row, t: (en: string, ar?: string) => string) {
  const v = card.value_values || {};
  switch (card.value_code) {
    case "unreachable":
      return t("unreachable", "غير متاح");
    case "milliseconds":
      return t(`${v.elapsed} ms`, `${v.elapsed} مللي ثانية`);
    case "never_reported":
      return t("never reported", "لم يصل تقرير");
    case "seconds_ago":
      return t(`${v.age} s ago`, `قبل ${v.age} ثانية`);
    case "minutes_ago":
      return t(`${v.minutes} min ago`, `قبل ${v.minutes} دقيقة`);
    case "in_process":
      return t("in this process", "داخل هذه العملية");
    case "separate_service":
      return t("separate service", "خدمة منفصلة");
    case "answering":
      return t("answering", "يستجيب");
    case "no_answer":
      return t("no answer", "لا يستجيب");
    case "none_enrolled":
      return t("none enrolled", "لا جهاز مسجل");
    case "ratio":
      return t(`${v.online} of ${v.total}`, `${v.online} من ${v.total}`);
    case "empty":
      return t("empty", "فارغ");
    case "waiting":
      return t(`${v.pending} waiting`, `${v.pending} في الانتظار`);
    case "gigabytes_free":
      return t(`${v.gb} GB free`, `${v.gb} جيجابايت فارغة`);
    default:
      return card.value;
  }
}

// The status tile's sentence is written here, not by the API, so an Arabic tile carries Arabic.
function healthDetail(card: Row, t: (en: string, ar?: string) => string) {
  const v = card.values || {};
  switch (card.code) {
    case "unreachable":
      return t("The console cannot run a test query against the database.", "لا تستطيع اللوحة تنفيذ استعلام تجريبي على قاعدة البيانات.");
    case "answering":
      return card.key === "agent_intake"
        ? t("Agent reports and heartbeats reach the console.", "تقارير الوكلاء ونبضاتهم تصل إلى اللوحة.")
        : t(`Answering a test query.`, "تستجيب لاستعلام تجريبي.");
    case "never_reported":
      return t(
        "No heartbeat recorded. Start the worker task; expiry, alerts and the weekly report ride it.",
        "لا نبضة مسجلة. شغّل مهمة العامل، فعليها تعمل مدة الاحتفاظ والتنبيهات والتقرير الأسبوعي.",
      );
    case "running":
      return t(
        "Expiry, alerts and the weekly report are running.",
        "مدة الاحتفاظ والتنبيهات والتقرير الأسبوعي تعمل.",
      );
    case "late":
      return t("Late by more than two rounds. Check the worker task.", "متأخرة أكثر من دورتين. تحقق من مهمة العامل.");
    case "stopped":
      return t(
        "Not turning. Expiry, offline alerts and the weekly report are not running.",
        "متوقفة. لا تعمل مدة الاحتفاظ ولا تنبيهات الانقطاع ولا التقرير الأسبوعي.",
      );
    case "in_process":
      return t("The console process also accepts agent reports.", "عملية اللوحة نفسها تستقبل تقارير الوكلاء.");
    case "not_probed":
      return t("No AGENT_HEALTH_URL set, so the intake cannot be probed from here.", "لم يُضبط AGENT_HEALTH_URL، فلا يمكن فحص الاستقبال من هنا.");
    case "no_answer":
      return t(
        "The intake did not answer its health check. Agents cannot report until it does.",
        "لم يستجب الاستقبال لفحص الحالة. لا يمكن للوكلاء إرسال تقاريرهم قبل ذلك.",
      );
    case "none_enrolled":
      return t("Enroll a file server to start reporting.", "سجّل خادم ملفات لبدء استقبال التقارير.");
    case "all_reporting":
      return t("Every enrolled agent reported recently.", "كل وكيل مسجل أرسل تقريره حديثاً.");
    case "some_offline":
      return t(
        `${v.offline} agent(s) have not reported within ${v.seconds} s.`,
        `${v.offline} وكيلاً لم يرسل تقريره خلال ${v.seconds} ثانية.`,
      );
    case "empty":
      return t("No command is waiting for an agent.", "لا أمر في انتظار وكيل.");
    case "stuck":
      return t(
        `Oldest has waited ${v.minutes} min. The agent may not be collecting commands.`,
        `أقدم أمر ينتظر ${v.minutes} دقيقة. قد لا يجمع الوكيل الأوامر.`,
      );
    case "waiting":
      return t("Agents collect these on their next heartbeat.", "يجمعها الوكلاء في أول نبضة قادمة.");
    case "free":
      return t(
        `${v.percent}% of the volume holding ${v.path} is free.`,
        `${v.percent}% من مساحة القرص الذي يحتوي ${v.path} فارغة.`,
      );
    default:
      return card.detail;
  }
}

function monitoringText(message: string | null | undefined, t: (en: string, ar?: string) => string) {
  const known: Record<string, string> = {
    "Windows inventory and configured SMB audit scope.":
      "جرد Windows ونطاق تدقيق SMB المهيأ.",
    "Windows inventory, SMB audit scope and recovery copies.":
      "جرد Windows وتدقيق SMB ونسخ الاستعادة.",
    "Windows inventory and system health; no file restrictions are applied by monitoring.":
      "جرد Windows وحالة النظام؛ المراقبة لا تطبّق أي قيود على الملفات.",
    "Linux inventory, CPU, memory and disk.": "جرد Linux والمعالج والذاكرة والقرص.",
  };
  const text = (message || "").trim();
  if (!text) return t("Monitoring coverage has not been reported yet.", "لم تُبلَّغ تغطية المراقبة بعد.");
  return known[text] ?? text;
}
// Why a monitoring target has no review yet. The API sends the code and the values; the sentence is
// written here, so the Arabic screen never carries the API's English.
function awaitingText(row: Row, t: (en: string, ar?: string) => string) {
  const seen = row.awaiting_values?.last_seen ? clock(row.awaiting_values.last_seen) : "";
  if (row.awaiting_code === "no_agent")
    return t(
      "No agent is enrolled with this hostname, so nothing here can be reviewed.",
      "لا يوجد وكيل مسجل بهذا الاسم، فلا يمكن مراجعة شيء هنا.",
    );
  if (row.awaiting_code === "not_reporting")
    return t(
      `The agent on this server is not reporting (last seen ${seen}).`,
      `الوكيل على هذا الخادم لا يرسل تقاريره (آخر ظهور ${seen}).`,
    );
  if (row.awaiting_code === "workstation_role")
    return t(
      "The agent is running as a workstation agent; the ACL review needs the file-server role. Re-run the setup and choose File server.",
      "الوكيل يعمل كعميل محطة عمل، ومراجعة الصلاحيات تحتاج دور خادم الملفات. أعد التنصيب واختر «خادم ملفات».",
    );
  if (row.awaiting_code === "first_review_pending")
    return t(
      "The agent is reporting. Its first review of this folder has not arrived yet.",
      "الوكيل يرسل تقاريره، ولم تصل بعد أول مراجعة لهذا المجلد.",
    );
  return row.awaiting_reason || "";
}

function Devices({ session }: { session: any }) {
  const { t } = useLang(),
    toast = useToast(),
    location = useLocation();
  const { data, error, load, refreshing } = useData("/devices");
  const [query, setQuery] = useState(
      new URLSearchParams(location.search).get("q") || "",
    ),
    [filter, setFilter] = useState("all"),
    [ring, setRing] = useState("all"),
    [platformFilter, setPlatformFilter] = useState("all"),
    [agentPlatform, setAgentPlatform] = useState("windows"),
    [selected, setSelected] = useState<Row | null>(null),
    [enroll, setEnroll] = useState(false),
    [enrollToken, setEnrollToken] = useState(""),
    [enrollWindow, setEnrollWindow] = useState<any>(null),
    [enrollBusy, setEnrollBusy] = useState(false),
    [enrollError, setEnrollError] = useState(""),
    [enrollCopied, setEnrollCopied] = useState(false),
    [enrollFileserver, setEnrollFileserver] = useState(false),
    [cmd, setCmd] = useState("collect_logs"),
    [sending, setSending] = useState(false);
  // The console address in the ready-made command is the one this browser is using. Deriving it
  // server-side once put 172.17.18.97, Docker's bridge, into an operator's command and no device
  // could reach it. What the browser loaded is the only address a device on this network can use.
  const consoleAddress =
    typeof window === "undefined" ? "" : window.location.origin;
  const browserHost =
    typeof window === "undefined" ? "" : window.location.hostname;
  const addressProblem = /^(localhost|127\.|\[::1\]|0\.0\.0\.0)$/.test(
    browserHost,
  )
    ? t(
        "You are browsing on the console machine itself. A device cannot use this address: open the console by its network name first, then copy the command.",
        "أنت تفتح الكونسول من نفس الجهاز. الأجهزة لا تستطيع استخدام هذا العنوان: افتح الكونسول باسمه على الشبكة أولاً ثم انسخ الأمر.",
      )
    : /^172\.(1[7-9]|2[0-9]|3[01])\./.test(browserHost)
      ? t(
          "This looks like a Docker or internal container address, which devices cannot reach. Open the console by its server name or IP and copy the command again.",
          "يبدو أنه عنوان داخلي أو عنوان Docker، والأجهزة لا تصل إليه. افتح الكونسول باسم الخادم أو عنوانه ثم انسخ الأمر مرة أخرى.",
        )
      : "";
  const installCommand =
    enrollToken && consoleAddress
      ? `.\\Setup-FileGuard.cmd -ServerUrl "${consoleAddress}" -EnrollToken "${enrollToken}"${enrollFileserver ? " -Role fileserver" : ""}`
      : "";
  const loadEnrollment = useCallback(async () => {
    try {
      setEnrollWindow(await api("/enrollment"));
      setEnrollError("");
    } catch (e) {
      setEnrollError((e as Error).message);
    }
  }, []);
  async function issueEnrollment() {
    setEnrollBusy(true);
    setEnrollError("");
    setEnrollCopied(false);
    try {
      const opened = await api("/enrollment/open", {
        method: "POST",
        body: JSON.stringify({ hours: 24 }),
      });
      setEnrollToken(opened.token || "");
      setEnrollWindow(opened);
    } catch (e) {
      setEnrollError((e as Error).message);
    } finally {
      setEnrollBusy(false);
    }
  }
  useEffect(() => {
    if (!enroll) return;
    setEnrollToken("");
    setEnrollCopied(false);
    void loadEnrollment();
  }, [enroll, loadEnrollment]);
  useEffect(() => {
    setQuery(new URLSearchParams(location.search).get("q") || "");
  }, [location.search]);
  const openedDevice = useRef("");
  useEffect(() => {
    const id = new URLSearchParams(location.search).get("device");
    if (data && id && openedDevice.current !== id) {
      setSelected(data.items.find((d: Row) => String(d.id) === id) || null);
      openedDevice.current = id;
    }
    if (!id) openedDevice.current = "";
  }, [data, location.search]);
  useEffect(() => {
    if (data)
      setSelected((current) =>
        current
          ? data.items.find((d: Row) => d.id === current.id) || null
          : null,
      );
  }, [data]);
  if (!data)
    return error ? <ErrorBox message={error} retry={load} /> : <Loading />;
  const rows = data.items.filter(
    (d: Row) =>
      (filter === "all" || (filter === "online" ? d.online : !d.online)) &&
      (ring === "all" || d.ring === ring) &&
      (platformFilter === "all" ||
        (d.os_family || "unknown") === platformFilter) &&
      [d.hostname, d.ip, d.win_user, d.department, d.os_family, d.os_version]
        .join(" ")
        .toLowerCase()
        .includes(query.toLowerCase()),
  );
  const online = data.items.filter((d: Row) => d.online).length;
  async function changeRing(value: string) {
    // A hook call used to sit here, inside an event handler. React refuses that, so the request was
    // never sent and the select kept showing the old ring: the control looked dead. `t` already comes
    // from the component above.
    if (!selected) return;
    try {
      await api(`/devices/${selected.id}/ring`, {
        method: "POST",
        body: JSON.stringify({ ring: value }),
      });
      setSelected((current) =>
        current?.id === selected.id ? { ...current, ring: value } : current,
      );
      toast(t("Deployment ring updated.", "تم تحديث مجموعة النشر."));
      void load();
    } catch (e) {
      toast((e as Error).message, true);
    }
  }
  async function sendCommand() {
    if (!selected) return;
    const warnings: Record<string, string> = {
      isolate_smb:
        "This closes ALL active SMB sessions on this server and may interrupt open files. Clients can reconnect. Continue?",
      lock_usb:
        "Disable USB storage startup on this device? Already-connected devices may remain usable.",
      restore_usb:
        "Restore the USB storage setting previously saved by this agent?",
    };
    if (warnings[cmd] && !window.confirm(warnings[cmd])) return;
    setSending(true);
    try {
      await api(`/devices/${selected.id}/commands`, {
        method: "POST",
        body: JSON.stringify({ command: cmd }),
      });
      toast("Command queued for the next heartbeat.");
      void load();
    } catch (e) {
      toast((e as Error).message, true);
    } finally {
      setSending(false);
    }
  }
  return (
    <>
      <PageHeader
        eyebrow={t("ENDPOINT VISIBILITY", "متابعة الأجهزة")}
        title={t("Your connected fleet", "أجهزة مساحة العمل")}
        description={t(
          "Monitor device connections, agent health, and deployment rings.",
          "راقب اتصال الأجهزة وحالة العملاء ومجموعات النشر.",
        )}
      >
        <button className="btn secondary" onClick={load}>
          <RefreshCw size={15} className={refreshing ? "spin" : ""} />
          {t("Refresh", "تحديث")}
        </button>
        <button className="btn primary" onClick={() => setEnroll(true)}>
          <Plus size={16} />
          {t("Connect endpoint", "ربط جهاز")}
        </button>
      </PageHeader>
      <div className="summary-strip">
        <div>
          <Monitor size={18} />
          <span>{t("All endpoints", "جميع الأجهزة")}</span>
          <b>{data.items.length}</b>
        </div>
        <div>
          <span className="tiny-dot" />
          <span>{t("Online", "متصل")}</span>
          <b>{online}</b>
        </div>
        <div>
          <span className="tiny-dot gray" />
          <span>{t("Offline", "غير متصل")}</span>
          <b>{data.items.length - online}</b>
        </div>
        <div>
          <Eye size={17} />
          <span>{t("Mode", "الوضع")}</span>
          <Badge tone="green">
            {session.remote_commands
              ? t("Controls enabled", "التحكم مفعل")
              : t("Monitoring", "مراقبة")}
          </Badge>
        </div>
      </div>
      <section className="panel">
        <div className="list-toolbar">
          <div className="tabs">
            {[
              ["all", t("All endpoints", "جميع الأجهزة")],
              ["online", t("Online", "متصل")],
              ["offline", t("Offline", "غير متصل")],
            ].map(([value, label]) => (
              <button
                key={value}
                className={filter === value ? "active" : ""}
                onClick={() => setFilter(value)}
              >
                {label}
              </button>
            ))}
          </div>
          <div className="filter-group">
            <label className="search-input">
              <Search size={16} />
              <input
                aria-label={t("Filter endpoints")}
                placeholder={t(
                  "Search by device, user, or IP…",
                  "ابحث بالجهاز أو المستخدم أو العنوان…",
                )}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </label>
            <select
              aria-label={t("Filter operating system")}
              value={platformFilter}
              onChange={(e) => setPlatformFilter(e.target.value)}
            >
              <option value="all">{t("All systems")}</option>
              <option value="windows">{t("Windows")}</option>
              <option value="linux">{t("Linux")}</option>
              <option value="unknown">{t("Unknown OS")}</option>
            </select>
            <select
              aria-label={t("Filter deployment ring")}
              value={ring}
              onChange={(e) => setRing(e.target.value)}
            >
              <option value="all">{t("All rings", "جميع المجموعات")}</option>
              {["pilot", "ring20", "ring50", "all"].map((r) => (
                <option key={r} value={r}>
                  {r === "all" ? "Full rollout" : r}
                </option>
              ))}
            </select>
          </div>
        </div>
        <TableContainer
          component={Paper}
          variant="outlined"
          sx={{ borderRadius: 3, overflow: "hidden" }}
        >
          <Table stickyHeader aria-label={t("Connected endpoints")}>
            <TableHead>
              <TableRow>
                <TableCell>{t("DEVICE", "الجهاز")}</TableCell>
                <TableCell>{t("SYSTEM / USER", "النظام / المستخدم")}</TableCell>
                <TableCell>{t("IP ADDRESS", "عنوان IP")}</TableCell>
                <TableCell>{t("STATUS", "الحالة")}</TableCell>
                <TableCell>{t("AGENT", "العميل")}</TableCell>
                <TableCell>{t("RING", "المجموعة")}</TableCell>
                <TableCell>{t("LAST SEEN", "آخر ظهور")}</TableCell>
                <TableCell align="center">{t("DETAILS", "التفاصيل")}</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {rows.map((d: Row) => (
                <TableRow
                  key={d.id}
                  hover
                  sx={{ cursor: "pointer" }}
                  onClick={() => setSelected(d)}
                >
                  <TableCell>
                    <Stack direction="row" spacing={1.25} alignItems="center">
                      <Avatar
                        variant="rounded"
                        sx={{
                          width: 32,
                          height: 32,
                          bgcolor: d.hostname.includes("FILE")
                            ? "primary.light"
                            : "grey.100",
                          color: "primary.main",
                        }}
                      >
                        {d.hostname.includes("FILE") ? (
                          <Server size={17} />
                        ) : (
                          <Monitor size={17} />
                        )}
                      </Avatar>
                      <Box>
                        <Typography variant="h5">{d.hostname}</Typography>
                        <Typography variant="caption">
                          {d.department || t("Unassigned", "غير محدد")}
                          {d.simulated && " · Synthetic"}
                        </Typography>
                      </Box>
                    </Stack>
                  </TableCell>
                  <TableCell>
                    <Stack spacing={0.25}>
                      <OSBadge device={d} />
                      <Typography variant="caption">{d.win_user || "—"}</Typography>
                    </Stack>
                  </TableCell>
                  <TableCell>
                    <Typography variant="body2" sx={{ fontFamily: "monospace", direction: "ltr" }}>
                      {d.ip || "—"}
                    </Typography>
                  </TableCell>
                  <TableCell>
                    <Chip
                      size="small"
                      label={d.online ? t("Online", "متصل") : t("Offline", "غير متصل")}
                      color={d.online ? "success" : "default"}
                      variant={d.online ? "filled" : "outlined"}
                    />
                  </TableCell>
                  <TableCell>
                    <Typography variant="body2">
                      {d.agent_version || t("Awaiting data", "بانتظار البيانات")}
                    </Typography>
                  </TableCell>
                  <TableCell>
                    <Chip size="small" variant="outlined" label={ringLabel(d.ring, t)} />
                  </TableCell>
                  <TableCell>
                    <Typography variant="caption">{relative(d.last_seen)}</Typography>
                  </TableCell>
                  <TableCell align="center">
                    <IconButton
                      size="small"
                      aria-label={`View ${d.hostname}`}
                      onClick={(event) => {
                        event.stopPropagation();
                        setSelected(d);
                      }}
                    >
                      <MoreHorizontal size={18} />
                    </IconButton>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </TableContainer>
        {!rows.length && (
          <Empty
            title={t("No matching endpoints", "لا توجد أجهزة مطابقة")}
            description={
              data.items.length
                ? t(
                    "Try a different search or filter.",
                    "جرّب بحثاً أو تصفية مختلفة.",
                  )
                : t(
                    "Install and enroll a Windows agent to start receiving device data.",
                    "ثبّت عميل Windows وسجله لعرض بيانات الأجهزة.",
                  )
            }
            icon={Monitor}
          />
        )}
        <div className="table-footer">
          <span>
            {rows.length} {t("endpoints shown", "جهاز معروض")}
          </span>
          <span>
            <span className="tiny-dot" />
            {t("Heartbeat window: 90 seconds", "نافذة الاتصال: ٩٠ ثانية")}
          </span>
        </div>
      </section>
      <Dialog
        open={Boolean(selected)}
        onClose={() => setSelected(null)}
        fullWidth
        maxWidth="md"
        aria-labelledby="device-detail-title"
      >
        {selected && (
          <>
            <DialogTitle id="device-detail-title" sx={{ pb: 1 }}>
              <Stack direction="row" spacing={1.5} alignItems="center">
                <Avatar
                  variant="rounded"
                  sx={{ bgcolor: "primary.light", color: "primary.main", width: 40, height: 40 }}
                >
                  {selected.hostname.includes("FILE") ? (
                    <Server size={22} />
                  ) : (
                    <Monitor size={22} />
                  )}
                </Avatar>
                <Box sx={{ flex: 1 }}>
                  <Typography variant="h2" component="div">
                    {selected.hostname}
                  </Typography>
                  <Typography variant="caption">
                    {t("Endpoint details and control history", "تفاصيل الجهاز وسجل التحكم")}
                  </Typography>
                </Box>
                <Chip
                  size="small"
                  color={
                    data.items.find((d: Row) => d.id === selected.id)?.online
                      ? "success"
                      : "default"
                  }
                  variant={
                    data.items.find((d: Row) => d.id === selected.id)?.online
                      ? "filled"
                      : "outlined"
                  }
                  label={
                    data.items.find((d: Row) => d.id === selected.id)?.online
                      ? t("Online", "متصل")
                      : t("Offline", "غير متصل")
                  }
                />
                <IconButton aria-label={t("Close")} onClick={() => setSelected(null)}>
                  <X size={18} />
                </IconButton>
              </Stack>
            </DialogTitle>
            <DialogContent dividers>
              <Box
                sx={{
                  display: "grid",
                  gridTemplateColumns: { xs: "1fr", sm: "repeat(2, 1fr)", md: "repeat(3, 1fr)" },
                  gap: 1.5,
                  mb: 2.5,
                }}
              >
                {[
                  [t("IP address", "عنوان IP"), selected.ip],
                  [t("MAC address", "عنوان MAC"), selected.mac],
                  [t("Reported user", "المستخدم المُبلَّغ"), selected.win_user],
                  [t("Department", "القسم"), selected.department],
                  [t("Agent version", "إصدار العميل"), selected.agent_version],
                  [
                    t("Operating system", "نظام التشغيل"),
                    selected.os_version || selected.os_family,
                  ],
                  [t("Architecture", "المعمارية"), selected.architecture],
                  [
                    t("CPU utilization", "استخدام المعالج"),
                    selected.cpu_percent === null || selected.cpu_percent === undefined
                      ? t("Not reported", "لم يُبلَّغ")
                      : `${Number(selected.cpu_percent).toFixed(1)}%`,
                  ],
                  [
                    t("Memory usage", "استخدام الذاكرة"),
                    formatCapacity(selected.memory_used_mb, selected.memory_total_mb),
                  ],
                  [
                    t("System volume", "قرص النظام"),
                    formatCapacity(selected.disk_used_mb, selected.disk_total_mb),
                  ],
                  [t("Uptime", "مدة التشغيل"), uptime(selected.uptime_seconds)],
                  [
                    t("Metrics sampled", "آخر قياس"),
                    selected.telemetry_at ? relative(selected.telemetry_at) : t("Not reported", "لم يُبلَّغ"),
                  ],
                  [
                    t("Last heartbeat", "آخر نبضة"),
                    selected.last_seen ? clock(selected.last_seen) : t("Not yet seen", "لم يظهر بعد"),
                  ],
                ].map(([label, value]) => (
                  <Paper key={String(label)} variant="outlined" sx={{ p: 1.25, borderRadius: 2 }}>
                    <Typography variant="overline">{label}</Typography>
                    <Typography variant="body1" sx={{ fontWeight: 600, wordBreak: "break-word" }}>
                      {/* A value like "6.0 / 8.0 GB" is Latin inside an Arabic page: it must keep
                          its own direction, or the numbers arrive in the wrong order. */}
                      <bdi dir="auto">{value || "—"}</bdi>
                    </Typography>
                  </Paper>
                ))}
              </Box>
              {selected.simulated && (
                <Chip size="small" label={t("Synthetic lab device", "جهاز تجريبي")} sx={{ mb: 2 }} />
              )}
              <Paper variant="outlined" sx={{ p: 1.5, borderRadius: 2, mb: 2 }}>
                <Stack direction="row" spacing={1} alignItems="center" sx={{ mb: 0.5 }}>
                  <OSBadge device={selected} />
                  {selected.monitoring_status === "partial" && (
                    <Chip size="small" color="warning" label={t("Partial coverage", "تغطية جزئية")} />
                  )}
                </Stack>
                <Typography variant="body2" color="text.secondary">
                  {/* The agent reports this sentence in English; inside an Arabic page it needs its
                      own direction or its punctuation jumps to the wrong end. */}
                  <bdi dir="auto">{monitoringText(selected.monitoring_message, t)}</bdi>
                </Typography>
              </Paper>
              <Paper variant="outlined" sx={{ p: 1.5, borderRadius: 2, mb: 2 }}>
                <Typography variant="h3" component="h3" sx={{ mb: 1 }}>
                  {t("Which rollout group is this device in?", "في أي مجموعة نشر يقع هذا الجهاز؟")}
                </Typography>
                <TextField
                  select
                  fullWidth
                  value={selected.ring}
                  onChange={(e) => void changeRing(e.target.value)}
                  SelectProps={{ native: true }}
                  inputProps={{ "aria-label": t("Rollout group", "مجموعة النشر") }}
                >
                  {[
                    ["pilot", t("Pilot: try changes here first", "التجريبية: تُجرَّب التغييرات هنا أولاً")],
                    ["ring20", t("First batch: about a fifth of the fleet", "الدفعة الأولى: نحو خُمس الأجهزة")],
                    ["ring50", t("Second batch: half the fleet", "الدفعة الثانية: نصف الأجهزة")],
                    ["all", t("Everyone else", "بقية الأجهزة")],
                  ].map(([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
                </TextField>
                <Typography variant="caption" sx={{ display: "block", mt: 1 }}>
                  {t(
                    "The group decides the order a change is rolled out in, and the fleet page counts who is online in each group. It does not change what the agent does by itself. Your change is saved immediately and recorded in the audit trail under your name.",
                    "المجموعة تحدد ترتيب نشر أي تغيير على الأجهزة، وصفحة الأجهزة تعرض عدد المتصل في كل مجموعة. هي لا تغيّر ما يفعله العميل بمفردها. تغييرك يُحفظ فوراً ويُسجل في سجل التدقيق باسمك.",
                  )}
                </Typography>
              </Paper>
          <Paper variant="outlined" sx={{ p: 1.5, borderRadius: 2 }}>
            <Stack
              direction="row"
              spacing={1}
              alignItems="center"
              sx={{ flexWrap: "wrap", gap: 1, mb: 1 }}
            >
              <Terminal size={16} />
              <Typography variant="h3" component="h3" sx={{ flex: 1, minWidth: 0 }}>
                {t("Endpoint commands", "أوامر الأجهزة")}
              </Typography>
            </Stack>
            {!session.remote_commands ? (
              <div className="notice">
                <Eye size={17} />
                <p>
                  {t(
                    "This connection test is monitoring-only. No restriction commands will be sent.",
                    "اختبار الاتصال للمراقبة فقط. لن تُرسل أوامر تقييد.",
                  )}
                </p>
              </div>
            ) : (
              <div className="command-row">
                <select value={cmd} onChange={(e) => setCmd(e.target.value)}>
                  <option value="collect_logs">{t("Collect audit metadata")}</option>
                  <option value="sync_policy">{t("Refresh Group Policy")}</option>
                  <option value="lock_usb">{t("Block USB storage startup")}</option>
                  <option value="restore_usb">{t("Restore saved USB setting")}</option>
                  <option value="isolate_smb">
                    {t("Disconnect all SMB sessions")}
                  </option>
                </select>
                <button
                  className="btn primary"
                  onClick={sendCommand}
                  disabled={sending}
                >
                  {t("Send")}
                </button>
              </div>
            )}
            <div className="command-history">
              {data.commands
                .filter((c: Row) => c.device_id === selected.id)
                .map((c: Row) => (
                  <div key={c.id}>
                    <b>{c.command}</b>
                    <Badge
                      tone={
                        c.status === "failed"
                          ? "rose"
                          : c.status === "completed"
                            ? "green"
                            : "muted"
                      }
                    >
                      {c.status}
                    </Badge>
                    <p>{c.output || t("Waiting for the device.")}</p>
                  </div>
                ))}
            </div>
          </Paper>
            </DialogContent>
          </>
        )}
      </Dialog>
      {enroll && (
        <Modal
          title={t("Connect an endpoint", "ربط جهاز")}
          description={t(
            "Start with one pilot PC and the file-server agent.",
            "ابدأ بجهاز تجريبي وعميل خادم الملفات.",
          )}
          onClose={() => setEnroll(false)}
        >
          <div className="enroll-guide">
            <div className="tabs agent-tabs">
              <button
                onClick={() => setAgentPlatform("windows")}
                className={agentPlatform === "windows" ? "active" : ""}
              >
                <Monitor size={14} />
                {t("Windows")}
              </button>
              <button
                onClick={() => setAgentPlatform("linux")}
                className={agentPlatform === "linux" ? "active" : ""}
              >
                <Terminal size={14} />
                {t("Linux")}
              </button>
            </div>
            <a
              className="btn primary agent-download"
              href={`/agents/${agentPlatform}-agent.zip`}
            >
              <ArrowDownToLine size={15} />
              {t("Download")} {agentPlatform === "linux" ? "Linux" : "Windows"} agent
            </a>
            {agentPlatform === "linux" ? (
              <>
                <p className="helper">
                  {t("Python 3.10+ is required. The read-only agent reports Linux inventory, CPU, memory, disk and uptime. It observes file metadata in the directories you assign to its hostname.")}
                </p>
                <pre>
                  {
                    "sudo python3 install_linux.py --server https://YOUR-WINDOWS-PC:8443 --ca-file console-root-ca.crt"
                  }
                </pre>
                <p className="helper">
                  {t("Enter the enrollment token locally. Then register a Linux folder in Shared folders, selecting this enrolled hostname. No file contents or permission changes are sent.")}
                </p>
              </>
            ) : (
              <>
                <div className="notice">
                  <ShieldCheck size={18} />
                  <p>
                    {t(
                      "Copy the command below into the folder you unzipped on the device. It carries this console's address and this device's enrollment token, so the installer asks nothing.",
                      "انسخ الأمر التالي داخل المجلد الذي فككت ضغطه على الجهاز. فيه عنوان الكونسول ورمز تسجيل هذا الجهاز، فالمثبّت لا يسأل عن شيء.",
                    )}
                  </p>
                </div>
                <ol>
                  <li>
                    {t("Download the Windows agent and unzip it on the device.")}
                  </li>
                  <li>
                    {t(
                      "Copy the command, then run it in an elevated PowerShell window opened in that folder.",
                    )}
                  </li>
                </ol>
                {enrollWindow?.open && (
                  <p className="helper">
                    {t(
                      "Enrollment is open until",
                      "التسجيل مفتوح حتى",
                    )}{" "}
                    {new Date(enrollWindow.expires_at).toLocaleString()}
                    {". "}
                    {t(
                      "The token is shown once, is the same for every device enrolled in this window, and stops working when the window closes or you open a new one.",
                      "الرمز يظهر مرة واحدة، وهو نفسه لكل جهاز يسجّل في هذه النافذة، ويتوقف عن العمل بإغلاقها أو بفتح نافذة جديدة.",
                    )}
                  </p>
                )}
                <label className="helper enroll-role">
                  <input
                    type="checkbox"
                    checked={enrollFileserver}
                    onChange={(e) => setEnrollFileserver(e.target.checked)}
                  />
                  {t(
                    "This device is the file server that keeps recovery copies",
                    "هذا الجهاز هو خادم الملفات الذي يحتفظ بنسخ الاستعادة",
                  )}
                </label>
                {!enrollToken ? (
                  <button
                    type="button"
                    className="btn primary"
                    disabled={enrollBusy}
                    onClick={() => void issueEnrollment()}
                  >
                    <KeyRound size={15} />
                    {enrollWindow?.open
                      ? t("Get the install command", "احصل على أمر التثبيت")
                      : t(
                          "Open enrollment and get the command",
                          "افتح التسجيل واحصل على الأمر",
                        )}
                  </button>
                ) : (
                  <>
                    <pre className="enroll-command">{installCommand}</pre>
                    <button
                      type="button"
                      className="btn ghost"
                      onClick={() => {
                        void navigator.clipboard
                          ?.writeText(installCommand)
                          .then(() => setEnrollCopied(true));
                      }}
                    >
                      <ArrowDownToLine size={15} />
                      {enrollCopied
                        ? t("Copied", "تم النسخ")
                        : t("Copy the command", "انسخ الأمر")}
                    </button>
                  </>
                )}
                {enrollError && <p className="form-error">{enrollError}</p>}
                {addressProblem && (
                  <div className="notice warn">
                    <AlertTriangle size={18} />
                    <p>{addressProblem}</p>
                  </div>
                )}
                <p className="helper">
                  {t(
                    "A device that already enrolled keeps its own key and needs no token again. Opening enrollment again replaces the token that was shown before.",
                    "الجهاز المسجّل من قبل يحتفظ بمفتاحه ولا يحتاج رمزاً مرة أخرى. فتح التسجيل مرة أخرى يستبدل الرمز الذي ظهر قبله.",
                  )}
                </p>
              </>
            )}
            <p className="helper">
              {t("Demo devices are labeled. Real Windows and Linux devices appear after their own agents enroll against a reachable console.")}
            </p>
          </div>
        </Modal>
      )}
    </>
  );
}

function FileActivity() {
  const { t } = useLang();
  const [query, setQuery] = useState(""),
    [result, setResult] = useState(""),
    [page, setPage] = useState(1);
  const params = new URLSearchParams({ q: query, result, page: String(page) });
  const { data, error, load, refreshing } = useData("/events?" + params);
  if (!data)
    return error ? <ErrorBox message={error} retry={load} /> : <Loading />;
  const pages = Math.max(1, Math.ceil(data.total / 25));
  const filters: [string, string][] = [
    ["", t("All activity", "جميع النشاطات")],
    ["allowed", t("Allowed", "مسموح")],
    ["blocked", t("Denied", "مرفوض")],
    ["observed", t("File changes", "تغييرات الملفات")],
  ];
  return (
    <>
      <PageHeader
        eyebrow={t("SHARED-FILE OBSERVATIONS", "ملاحظات الملفات المشتركة")}
        title={t("File activity", "نشاط الملفات")}
        description={t(
          "Explore Windows SMB and file-system audit events and Linux file-change observations. A client computer is shown only when its event-time IP matches one enrolled device.",
          "استعرض أحداث تدقيق SMB ونظام الملفات في Windows وتغييرات الملفات في Linux. يظهر جهاز العميل عند تطابق عنوان IP وقت الحدث مع جهاز مسجل واحد.",
        )}
      >
        <button className="btn secondary" onClick={load}>
          <RefreshCw size={15} className={refreshing ? "spin" : ""} />
          {t("Refresh", "تحديث")}
        </button>
        <a
          className="btn primary"
          href={`/api/console/events/export?q=${encodeURIComponent(query)}&result=${result}`}
        >
          <ArrowDownToLine size={16} />
          {t("Export CSV", "تصدير CSV")}
        </a>
      </PageHeader>
      <Paper variant="outlined" sx={{ p: 2, mb: 2, borderRadius: 3 }}>
        <Stack direction="row" spacing={1.5} alignItems="flex-start">
          <Box sx={{ color: "primary.main", display: "flex" }}>
            <Eye size={20} />
          </Box>
          <Typography variant="body2" color="text.secondary">
            {t(
              "Observation, not enforcement. A permitted access check is not proof that a file was deleted; Windows event 4660 records a completed deletion. Client-device matches use saved IP history and may be unavailable or ambiguous.",
              "الرصد لا يطبق القيود. فحص الوصول المسموح لا يثبت حذف الملف؛ الحدث 4660 في Windows يسجل اكتمال الحذف. يعتمد ربط جهاز العميل على سجل عناوين IP المحفوظ وقد يكون غير متاح أو ملتبساً.",
            )}
          </Typography>
        </Stack>
      </Paper>
      <Paper variant="outlined" sx={{ p: 2, borderRadius: 3 }}>
        <Stack
          direction={{ xs: "column", md: "row" }}
          spacing={1.5}
          alignItems={{ md: "center" }}
          sx={{ mb: 1.5 }}
        >
          <Stack direction="row" spacing={1} sx={{ flex: 1, flexWrap: "wrap", gap: 1 }}>
            {filters.map(([value, label]) => (
              <Chip
                key={value}
                label={label}
                clickable
                color={result === value ? "primary" : "default"}
                variant={result === value ? "filled" : "outlined"}
                onClick={() => {
                  setResult(value);
                  setPage(1);
                }}
              />
            ))}
          </Stack>
          <TextField
            size="small"
            value={query}
            placeholder={t("Search device, user, or file…", "ابحث بالجهاز أو المستخدم أو الملف…")}
            onChange={(e) => {
              setQuery(e.target.value);
              setPage(1);
            }}
            slotProps={{
              input: {
                "aria-label": t("Search activity", "ابحث في النشاط"),
                startAdornment: <Search size={16} />,
              },
            }}
            sx={{ minWidth: { md: 300 } }}
          />
        </Stack>
        <TableContainer>
          <Table>
            <TableHead>
              <TableRow>
                <TableCell>{t("TIME", "الوقت")}</TableCell>
                <TableCell>{t("CLIENT / USER", "العميل / المستخدم")}</TableCell>
                <TableCell>{t("FILE PATH", "مسار الملف")}</TableCell>
                <TableCell>{t("ACTION", "الإجراء")}</TableCell>
                <TableCell>{t("RESULT", "النتيجة")}</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {data.items.map((e: Row) => (
                <TableRow key={e.id} hover>
                  <TableCell sx={{ whiteSpace: "nowrap", color: "text.secondary" }}>{clock(e.ts)}</TableCell>
                  <TableCell>
                    <Typography variant="body2" sx={{ fontWeight: 600 }}>
                      <bdi dir="auto">{e.client_device || e.device}</bdi>
                    </Typography>
                    <Typography variant="caption" sx={{ display: "block" }}>
                      <bdi dir="auto">{e.win_user || "—"}</bdi>
                    </Typography>
                    <Typography variant="caption" sx={{ display: "block" }}>
                      <bdi dir="auto">
                        {e.client_device
                          ? `${t("File server", "خادم الملفات")}: ${e.device} · ${e.ip || "—"}`
                          : `${t("Client IP", "عنوان العميل")}: ${e.ip || t("unmatched", "غير مرتبط")} · ${t("File server", "خادم الملفات")}: ${e.device}`}
                      </bdi>
                    </Typography>
                    {e.client_match === "ambiguous" && !e.client_device && (
                      <Typography variant="caption" sx={{ display: "block" }}>
                        {t("Device match is ambiguous; no device was assigned.", "مطابقة الجهاز غير مؤكدة؛ لم يتم تعيين جهاز.")}
                      </Typography>
                    )}
                    {e.client_match === "unmatched" && !e.client_device && (
                      <Typography variant="caption" sx={{ display: "block" }}>
                        {t("No enrolled device matched this IP at event time.", "لم يطابق عنوان IP جهازًا مسجلًا وقت الحدث.")}
                      </Typography>
                    )}
                  </TableCell>
                  <TableCell>
                    <Stack direction="row" spacing={1} alignItems="flex-start">
                      <Box sx={{ color: "text.secondary", display: "flex", mt: 0.25 }}>
                        <FileText size={16} />
                      </Box>
                      <Box sx={{ minWidth: 0 }}>
                        <Typography variant="body2" sx={{ fontWeight: 600 }}>
                          <bdi dir="auto">{e.file?.split(/[\\/]/).pop() || "—"}</bdi>
                        </Typography>
                        <Typography variant="caption" title={e.file} sx={{ display: "block" }}>
                          <bdi dir="auto">{e.file}</bdi>
                        </Typography>
                      </Box>
                    </Stack>
                  </TableCell>
                  <TableCell>
                    <Badge>
                      {t(FILE_ACTION[e.action]?.[0] || e.action, FILE_ACTION[e.action]?.[1])}
                    </Badge>
                    {e.source_event_id && (
                      <Typography variant="caption" sx={{ display: "block" }}>
                        <bdi dir="auto">
                          {t("Windows event", "حدث Windows")} {e.source_event_id} · #{e.record_id}
                        </bdi>
                      </Typography>
                    )}
                  </TableCell>
                  <TableCell>
                    <Result value={e.result} />
                    {e.process === "SIMULATOR" && (
                      <Typography variant="caption" sx={{ display: "block" }}>
                        {t("Synthetic", "بيانات تجريبية")}
                      </Typography>
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </TableContainer>
        {!data.items.length && (
          <Empty
            title={t("No access checks to display", "لا توجد فحوص وصول")}
            description={t(
              "Try another filter, or connect a file-server agent to start the feed.",
              "جرّب تصفية أخرى أو اربط عميل خادم الملفات.",
            )}
            icon={Activity}
          />
        )}
        <Stack
          direction="row"
          spacing={2}
          alignItems="center"
          sx={{ mt: 2, pt: 2, borderTop: "1px solid", borderColor: "divider" }}
        >
          <Typography variant="caption" sx={{ flex: 1 }}>
            {data.total.toLocaleString()} {t("observations", "ملاحظة")}
          </Typography>
          <IconButton
            size="small"
            aria-label={t("Previous page", "الصفحة السابقة")}
            disabled={page === 1}
            onClick={() => setPage(page - 1)}
          >
            <ChevronLeft size={16} />
          </IconButton>
          <Typography variant="caption">
            {t("Page", "صفحة")} {page} / {pages}
          </Typography>
          <IconButton
            size="small"
            aria-label={t("Next page", "الصفحة التالية")}
            disabled={page * 25 >= data.total}
            onClick={() => setPage(page + 1)}
          >
            <ChevronRight size={16} />
          </IconButton>
        </Stack>
      </Paper>
    </>
  );
}

function Shares() {
  const { t } = useLang(),
    toast = useToast();
  const { data, error, load } = useData("/shares");
  const fleet = useData("/devices", 30000);
  const [targetOS, setTargetOS] = useState("windows"),
    [targetHost, setTargetHost] = useState("");
  const [adding, setAdding] = useState(false),
    [path, setPath] = useState(""),
    [busy, setBusy] = useState(false),
    [formError, setFormError] = useState("");
  async function add(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      await api("/shares", {
        method: "POST",
        body: JSON.stringify({
          path,
          target_os: targetOS,
          target_host: targetHost,
        }),
      });
      setAdding(false);
      setPath("");
      toast("Monitoring target registered.");
      void load();
    } catch (e) {
      setFormError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function remove(row: Row) {
    if (
      !window.confirm(
        `Remove ${row.path} from monitoring? This does not change its Windows permissions.`,
      )
    )
      return;
    try {
      await api(`/shares/${row.id}`, { method: "DELETE" });
      toast("Monitoring target removed.");
      void load();
    } catch (e) {
      toast((e as Error).message, true);
    }
  }
  if (!data)
    return error ? <ErrorBox message={error} retry={load} /> : <Loading />;
  return (
    <>
      <PageHeader
        eyebrow={t("SHARE VISIBILITY", "متابعة المشاركات")}
        title={t("Shared folders", "المجلدات المشتركة")}
        description={t(
          "Define the exact paths your file-server agents should observe.",
          "حدد المسارات التي يجب أن يراقبها عملاء خوادم الملفات.",
        )}
      >
        <button className="btn secondary" onClick={load}>
          <RefreshCw size={15} />
          {t("Refresh", "تحديث")}
        </button>
        <button
          className="btn primary"
          onClick={() => {
            setAdding(true);
            setFormError("");
          }}
        >
          <Plus size={16} />
          {t("Register share", "تسجيل مشاركة")}
        </button>
      </PageHeader>
      <div className="notice activity-notice">
        <FolderOpen size={18} />
        <p>
          {t(
            "Choose Windows UNC shares or Linux directories. Registration changes monitoring scope, not file permissions.",
            "تسجيل المسار يحدد نطاق المراقبة ولا يغير صلاحيات NTFS أو يثبت حماية المشاركة.",
          )}
        </p>
      </div>
      <Box
        sx={{
          display: "grid",
          gridTemplateColumns: { xs: "1fr", md: "repeat(2, 1fr)", xl: "repeat(3, 1fr)" },
          gap: 2,
        }}
      >
        {data.items.map((f: Row) => (
          <Paper key={f.id} variant="outlined" sx={{ p: 2, borderRadius: 3 }}>
            <Stack direction="row" alignItems="flex-start" spacing={1}>
              <Avatar
                variant="rounded"
                sx={{ bgcolor: "primary.light", color: "primary.main", width: 38, height: 38 }}
              >
                <FolderOpen size={20} />
              </Avatar>
              <Box sx={{ flex: 1, minWidth: 0 }}>
                <Typography variant="h4" component="h2" noWrap>
                  {f.target_os === "linux"
                    ? f.path.split("/").filter(Boolean).pop() || f.path
                    : f.path.split("\\").filter(Boolean).slice(1).join(" / ") || f.path}
                </Typography>
                <Typography variant="caption" sx={{ display: "block" }}>
                  <bdi dir="auto">{f.path}</bdi>
                </Typography>
              </Box>
              <IconButton
                size="small"
                aria-label={`Remove ${f.path}${f.target_host ? " on " + f.target_host : ""}`}
                onClick={() => void remove(f)}
              >
                <Trash2 size={16} />
              </IconButton>
            </Stack>
            <Stack direction="row" spacing={1} sx={{ my: 1.5, flexWrap: "wrap", gap: 1 }}>
              <Chip
                size="small"
                variant="outlined"
                color={f.path.startsWith("\\\\SIM-") ? "secondary" : "primary"}
                label={
                  f.path.startsWith("\\\\SIM-")
                    ? t("Synthetic lab share", "مشاركة مختبر")
                    : t("Monitoring target", "هدف مراقبة")
                }
              />
              {f.target_os === "linux" && (
                <Chip size="small" variant="outlined" label={`Linux · ${f.target_host}`} />
              )}
            </Stack>
            <Box sx={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 1 }}>
              <Box>
                <Typography variant="overline">{t("Observation", "الملاحظة")}</Typography>
                <Typography variant="body2" sx={{ fontWeight: 600 }}>
                  {f.probe
                    ? t(
                        {
                          review_required: "Review required",
                          broad_delete_detected: "Broad deletion seen",
                          unreadable: "Not readable",
                        }[String(f.probe.result)] || String(f.probe.result).replaceAll("_", " "),
                        {
                          review_required: "تحتاج مراجعة",
                          broad_delete_detected: "حذف واسع مرصود",
                          unreadable: "غير مقروء",
                        }[String(f.probe.result)] || String(f.probe.result).replaceAll("_", " "),
                      )
                    : f.target_os === "linux"
                      ? t("Metadata changes", "تغييرات البيانات الوصفية")
                      : t("Not seen yet", "لم يصل تقرير بعد")}
                </Typography>
                {!f.probe && (f.awaiting_code || f.awaiting_reason) && (
                  <Typography variant="caption" sx={{ display: "block" }}>
                    {awaitingText(f, t)}
                  </Typography>
                )}
              </Box>
              <Box>
                <Typography variant="overline">
                  {t(
                    f.target_os === "linux" ? "Agent last seen" : "Last ACL review",
                    f.target_os === "linux" ? "آخر ظهور للعميل" : "آخر مراجعة صلاحيات",
                  )}
                </Typography>
                <Typography variant="body2" sx={{ fontWeight: 600 }}>
                  {f.probe ? relative(f.probe.ts) : "—"}
                </Typography>
              </Box>
            </Box>
            <Typography variant="caption" sx={{ display: "block", mt: 1.5 }}>
              {t(
                f.target_os === "linux"
                  ? "Read-only observation; file contents are not collected"
                  : "Effective protection is unverified",
                f.target_os === "linux"
                  ? "مراقبة للقراءة فقط؛ لا تُجمع محتويات الملفات"
                  : "الحماية الفعلية غير مثبتة",
              )}
            </Typography>
          </Paper>
        ))}
      </Box>
      {!data.items.length && (
        <section className="panel">
          <Empty
            title={t("Bring your shares into view", "أضف مشاركاتك للمراقبة")}
            description={t(
              "Pick an enrolled device, then give it a share or a folder on it.",
              "اختر جهازاً مسجلاً ثم حدد له مشاركة أو مجلداً عليه.",
            )}
            action={
              <button className="btn primary" onClick={() => setAdding(true)}>
                <Plus size={15} />
                {t("Register share")}
              </button>
            }
          />
        </section>
      )}
      {adding && (
        <Modal
          title={t("Register a monitoring target", "تسجيل هدف للمراقبة")}
          description={t(
            "Use an exact UNC share or subfolder path.",
            "استخدم مسار UNC محدداً للمشاركة أو المجلد.",
          )}
          onClose={() => setAdding(false)}
        >
          <form className="modal-form" onSubmit={add}>
            <label>
              {t("Platform")}
              <select
                aria-label={t("Folder platform")}
                value={targetOS}
                onChange={(e) => {
                  setTargetOS(e.target.value);
                  setPath("");
                  setTargetHost("");
                }}
              >
                <option value="windows">{t("Windows / SMB")}</option>
                <option value="linux">{t("Linux directory")}</option>
              </select>
            </label>
            {targetOS === "linux" && (
              <label>
                {t("Linux device")}
                <select
                  aria-label={t("Linux target device")}
                  value={targetHost}
                  onChange={(e) => setTargetHost(e.target.value)}
                  required
                >
                  <option value="">{t("Select an enrolled Linux device")}</option>
                  {(fleet.data?.items || [])
                    .filter((d: Row) => d.os_family === "linux")
                    .map((d: Row) => (
                      <option key={d.id} value={d.hostname}>
                        {d.hostname}
                      </option>
                    ))}
                </select>
              </label>
            )}
            {targetOS === "windows" && (
              <label>
                {t("Device that holds it")}
                <select
                  aria-label={t("Device that holds the folder")}
                  value={targetHost}
                  onChange={(e) => {
                    setTargetHost(e.target.value);
                    setPath("");
                  }}
                  required
                >
                  <option value="">{t("Select an enrolled device")}</option>
                  {(fleet.data?.items || [])
                    .filter((d: Row) => d.os_family !== "linux")
                    .map((d: Row) => (
                      <option key={d.id} value={d.hostname}>
                        {d.hostname}
                      </option>
                    ))}
                </select>
              </label>
            )}
            {targetOS === "windows" && targetHost && (
              <div className="path-chips">
                <button
                  type="button"
                  className="btn ghost"
                  onClick={() => setPath(`\\\\${targetHost}\\`)}
                >
                  {t("A share on this device", "مشاركة على هذا الجهاز")}
                </button>
                <button
                  type="button"
                  className="btn ghost"
                  onClick={() => setPath("C:\\")}
                >
                  {t("A folder on this device", "مجلد على هذا الجهاز")}
                </button>
              </div>
            )}
            <label>
              {t("Folder or share", "المجلد أو المشاركة")}
              <input
                autoFocus
                value={path}
                onChange={(e) => setPath(e.target.value)}
                placeholder={
                  targetOS === "linux"
                    ? "/srv/shared"
                    : targetHost
                      ? `\\\\${targetHost}\\` + t("Share", "مشاركة")
                      : "C:\\Records"
                }
                required
              />
            </label>
            <p className="helper">
              {t(
                "A share on the device (\\\\SERVER\\E) or any folder on it (C:\\Records, D:\\Shares\\HR). Nothing has to be shared and nobody grants permission for it: the agent reads the folder on its next cycle with its own account.",
                "مشاركة على الجهاز (\\\\SERVER\\E) أو أي مجلد عليه (C:\\Records أو D:\\Shares\\HR). لا حاجة لمشاركة المجلد ولا لموافقة أحد: العميل يقرأ المجلد في دورته التالية بحساب الخدمة نفسه.",
              )}
            </p>
            {formError && (
              <div className="form-error" role="alert">
                {formError}
              </div>
            )}
            <div className="modal-foot">
              <button
                type="button"
                className="btn secondary"
                onClick={() => setAdding(false)}
              >
                {t("Cancel")}
              </button>
              <button
                className="btn primary"
                disabled={busy || (targetOS === "linux" && !targetHost)}
              >
                {busy ? (
                  <Loader2 size={16} className="spin" />
                ) : (
                  <Plus size={16} />
                )}
                {t("Register share")}
              </button>
            </div>
          </form>
        </Modal>
      )}
    </>
  );
}

const REQUEST_STATE: Record<string, [string, string, "info" | "success" | "warning"]> = {
  pending: ["Pending", "قيد الانتظار", "warning"],
  approved: ["Approved", "معتمد", "success"],
  rejected: ["Rejected", "مرفوض", "info"],
};

const REQUEST_ACTION: Record<string, [string, string]> = {
  Delete: ["Delete", "حذف"],
  Upload: ["Upload", "رفع"],
  Send: ["Send", "إرسال"],
};

function Approvals({ session }: { session: any }) {
  const { t } = useLang(),
    toast = useToast();
  const { data, error, load } = useData("/requests");
  const [filter, setFilter] = useState("all"),
    [adding, setAdding] = useState(false),
    [form, setForm] = useState({
      requester: "",
      action: "Delete",
      path: "",
      reason: "",
    }),
    [formError, setFormError] = useState(""),
    [busy, setBusy] = useState(false);
  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      await api("/requests", { method: "POST", body: JSON.stringify(form) });
      setAdding(false);
      setForm({ requester: "", action: "Delete", path: "", reason: "" });
      toast(t("Request recorded for review.", "سُجل الطلب للمراجعة."));
      void load();
    } catch (e) {
      setFormError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function decide(r: Row, action: string) {
    const verb = {
      approve: [t("Approve", "اعتماد"), t("approve", "اعتماد")],
      reject: [t("Reject", "رفض"), t("reject", "رفض")],
      revoke: [t("Revoke", "سحب"), t("revoke", "سحب")],
    }[action] || [action, action];
    if (
      !window.confirm(
        t(
          `${verb[0]} request #${r.id}? AD grants apply to the action-wide approval group, not just this file path.`,
          `${verb[1]} الطلب رقم ${r.id}؟ صلاحيات AD تُمنح لمجموعة الاعتماد الخاصة بالإجراء كله، لا لهذا المسار وحده.`,
        ),
      )
    )
      return;
    try {
      await api(`/requests/${r.id}/${action}`, { method: "POST", body: "{}" });
      toast(t("Request updated.", "تم تحديث الطلب."));
      void load();
    } catch (e) {
      toast((e as Error).message, true);
    }
  }
  if (!data)
    return error ? <ErrorBox message={error} retry={load} /> : <Loading />;
  const rows = data.items.filter(
    (r: Row) => filter === "all" || r.status === filter,
  );
  const filters: [string, string][] = [
    ["all", t("All", "الكل")],
    ["pending", t("Pending", "قيد الانتظار")],
    ["approved", t("Approved", "معتمد")],
    ["rejected", t("Rejected", "مرفوض")],
  ];
  return (
    <>
      <PageHeader
        eyebrow={t("ACCESS GOVERNANCE", "إدارة الوصول")}
        title={t("Access requests", "طلبات الوصول")}
        description={t(
          "Review documented requests for temporary file-operation permissions.",
          "راجع الطلبات الموثقة لصلاحيات عمليات الملفات المؤقتة.",
        )}
      >
        <button
          className="btn primary"
          onClick={() => {
            setAdding(true);
            setFormError("");
          }}
        >
          <Plus size={16} />
          {t("Record a request", "تسجيل طلب")}
        </button>
      </PageHeader>
      {!session.directory_writes && (
        <Paper variant="outlined" sx={{ p: 2, mb: 2, borderRadius: 3 }}>
          <Stack direction="row" spacing={1.5} alignItems="flex-start">
            <Box sx={{ color: "primary.main", display: "flex" }}>
              <Eye size={20} />
            </Box>
            <Typography variant="body2" color="text.secondary">
              {t(
                "Monitoring mode: requests can be recorded, but approvals will not change Active Directory membership.",
                "وضع المراقبة: يمكنك تسجيل الطلبات، لكن الاعتماد لن يغيّر عضوية Active Directory في الدليل.",
              )}
            </Typography>
          </Stack>
        </Paper>
      )}
      <Paper variant="outlined" sx={{ p: 2, borderRadius: 3 }}>
        <Stack
          direction={{ xs: "column", sm: "row" }}
          spacing={1.5}
          alignItems={{ sm: "center" }}
          sx={{ mb: 1.5 }}
        >
          <Stack direction="row" spacing={1} sx={{ flex: 1, flexWrap: "wrap", gap: 1 }}>
            {filters.map(([value, label]) => (
              <Chip
                key={value}
                label={
                  value === "pending" && data.counts.pending
                    ? `${label} · ${data.counts.pending}`
                    : label
                }
                clickable
                color={filter === value ? "primary" : "default"}
                variant={filter === value ? "filled" : "outlined"}
                onClick={() => setFilter(value)}
              />
            ))}
          </Stack>
          <Typography variant="caption">
            {data.items.length} {t("requests", "طلباً")}
          </Typography>
        </Stack>
        <TableContainer>
          <Table>
            <TableHead>
              <TableRow>
                <TableCell>{t("REQUEST", "الطلب")}</TableCell>
                <TableCell>{t("REQUESTER", "مقدم الطلب")}</TableCell>
                <TableCell>{t("FILE / REASON", "الملف / السبب")}</TableCell>
                <TableCell>{t("STATUS", "الحالة")}</TableCell>
                <TableCell>{t("CREATED", "أُنشئ")}</TableCell>
                <TableCell>{t("DECISION", "القرار")}</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {rows.map((r: Row) => {
                const state = REQUEST_STATE[r.status] || [r.status, r.status, "info"];
                return (
                  <TableRow key={r.id} hover>
                    <TableCell>
                      <Typography variant="body2" sx={{ fontWeight: 600 }}>
                        #{r.id}
                      </Typography>
                      <Typography variant="caption" sx={{ display: "block" }}>
                        {t(REQUEST_ACTION[r.action]?.[0] || r.action, REQUEST_ACTION[r.action]?.[1])}
                      </Typography>
                    </TableCell>
                    <TableCell>
                      <bdi dir="auto">{r.requester}</bdi>
                    </TableCell>
                    <TableCell sx={{ maxWidth: 340 }}>
                      <Typography variant="body2" sx={{ fontWeight: 600, wordBreak: "break-all" }}>
                        <bdi dir="auto">{r.path}</bdi>
                      </Typography>
                      <Typography variant="caption" sx={{ display: "block" }}>
                        <bdi dir="auto">{r.reason}</bdi>
                      </Typography>
                    </TableCell>
                    <TableCell>
                      <Chip size="small" variant="outlined" color={state[2]} label={t(state[0], state[1])} />
                    </TableCell>
                    <TableCell sx={{ whiteSpace: "nowrap", color: "text.secondary" }}>
                      {clock(r.created_at)}
                    </TableCell>
                    <TableCell sx={{ whiteSpace: "nowrap" }}>
                      {r.status === "pending" ? (
                        <Stack direction="row" spacing={1}>
                          <Button
                            size="small"
                            variant="outlined"
                            disabled={!session.directory_writes}
                            onClick={() => void decide(r, "approve")}
                          >
                            {t("Approve", "اعتماد")}
                          </Button>
                          <Button
                            size="small"
                            variant="outlined"
                            color="warning"
                            onClick={() => void decide(r, "reject")}
                          >
                            {t("Reject", "رفض")}
                          </Button>
                        </Stack>
                      ) : r.status === "approved" ? (
                        <Button
                          size="small"
                          variant="outlined"
                          disabled={!session.directory_writes}
                          onClick={() => void decide(r, "revoke")}
                        >
                          {t("Revoke", "سحب")}
                        </Button>
                      ) : (
                        <Typography variant="caption">{t("Reviewed", "تمت المراجعة")}</Typography>
                      )}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </TableContainer>
        {!rows.length && (
          <Empty
            title={t("Nothing waiting here", "لا توجد طلبات هنا")}
            description={t(
              "Documented access requests will appear in this queue.",
              "ستظهر طلبات الوصول الموثقة في هذه القائمة.",
            )}
            icon={ClipboardCheck}
          />
        )}
      </Paper>
      {adding && (
        <Modal
          title={t("Record an access request", "تسجيل طلب وصول")}
          description={t(
            "Administrator-entered request. Staff SSO is not configured.",
            "طلب يسجله المسؤول. تسجيل دخول الموظفين الموحد غير مهيأ.",
          )}
          onClose={() => setAdding(false)}
        >
          <form className="modal-form" onSubmit={submit}>
            <TextField
              autoFocus
              required
              label={t("Windows username", "اسم مستخدم Windows")}
              value={form.requester}
              onChange={(e) => setForm({ ...form, requester: e.target.value })}
              placeholder="username"
              slotProps={{ htmlInput: { dir: "auto" } }}
            />
            <TextField
              select
              label={t("Requested operation", "العملية المطلوبة")}
              value={form.action}
              onChange={(e) => setForm({ ...form, action: e.target.value })}
            >
              {["Delete", "Upload", "Send"].map((x) => (
                <MenuItem key={x} value={x}>
                  {t(REQUEST_ACTION[x][0], REQUEST_ACTION[x][1])}
                </MenuItem>
              ))}
            </TextField>
            <TextField
              required
              label={t("File path", "مسار الملف")}
              value={form.path}
              onChange={(e) => setForm({ ...form, path: e.target.value })}
              placeholder="\\EXAMPLE-FILE01\E\folder\file.pdf"
              slotProps={{ htmlInput: { dir: "auto" } }}
            />
            <TextField
              required
              multiline
              inputProps={{ minLength: 3, maxLength: 300 }}
              sx={{ "& textarea": { minHeight: "72px" } }}
              label={t("Reason", "السبب")}
              value={form.reason}
              onChange={(e) => setForm({ ...form, reason: e.target.value })}
              placeholder={t(
                "Explain the operation and the business reason.",
                "اشرح العملية والسبب التجاري.",
              )}
            />
            {formError && (
              <Alert severity="error" role="alert">
                {formError}
              </Alert>
            )}
            <div className="modal-foot">
              <Button type="button" variant="outlined" onClick={() => setAdding(false)}>
                {t("Cancel", "إلغاء")}
              </Button>
              <Button type="submit" variant="contained" disabled={busy} endIcon={<ArrowRight size={15} />}>
                {t("Record request", "تسجيل الطلب")}
              </Button>
            </div>
          </form>
        </Modal>
      )}
    </>
  );
}

function gigabytes(bytes: number) {
  const value = Number(bytes || 0);
  if (value >= 1024 ** 4) return `${(value / 1024 ** 4).toFixed(1)} TB`;
  if (value >= 1024 ** 3) return `${(value / 1024 ** 3).toFixed(1)} GB`;
  return `${(value / 1024 ** 2).toFixed(0)} MB`;
}

function Usage() {
  const { t } = useLang();
  const { data, error, load } = useData("/usage", 60000);
  if (!data) return error ? <ErrorBox message={error} retry={load} /> : <Loading />;
  const s = data.summary;
  const top = s.top || [];
  const biggest = top.length ? Number(top[0].bytes) || 1 : 1;
  return (
    <>
      <PageHeader
        eyebrow={t("WHO KEEPS WHAT", "من يحتفظ بماذا")}
        title={t("Share usage", "استخدام المشاركات")}
        description={t(
          "Files and space per account, as the file server reported them. Totals only: FileGuard never copies the file list here.",
          "عدد الملفات والمساحة لكل حساب كما أبلغها خادم الملفات. الإجماليات فقط، ولا تنسخ FileGuard قائمة الملفات هنا.",
        )}
      >
        <button className="btn secondary" onClick={load}>
          <RefreshCw size={15} />
          {t("Refresh", "تحديث")}
        </button>
      </PageHeader>
      {!s.scans?.length ? (
        <Paper variant="outlined" sx={{ p: 3, borderRadius: 3 }}>
          <Empty
            title={t("No scan yet", "لا يوجد فحص بعد")}
            description={t(
              "The file server reports usage on its own schedule once the scanner is enabled. Until then this page stays empty rather than showing zeros that look like real numbers.",
              "يرسل خادم الملفات الاستخدام حسب جدوله بعد تفعيل الماسح. حتى ذلك الحين تبقى هذه الصفحة فارغة بدل عرض أصفار تبدو أرقاماً حقيقية.",
            )}
            icon={PieChart}
          />
        </Paper>
      ) : (
        <>
          <Box
            sx={{
              display: "grid",
              gridTemplateColumns: { xs: "1fr", sm: "repeat(3, 1fr)" },
              gap: 2,
              mb: 2,
            }}
          >
            {[
              {
                label: t("Accounts", "الحسابات"),
                value: s.owners,
                note: t("With files on the shares", "لديها ملفات على المشاركات"),
              },
              {
                label: t("Files counted", "الملفات المحسوبة"),
                value: s.files,
                note: t("From the newest scan per server", "من أحدث فحص لكل خادم"),
              },
              {
                label: t("Space used", "المساحة المستخدمة"),
                value: gigabytes(s.bytes),
                note: t("Across every counted file", "لكل الملفات المحسوبة"),
              },
            ].map((m) => (
              <Paper key={m.label} variant="outlined" sx={{ p: 2, borderRadius: 3 }}>
                <Typography variant="overline" sx={{ display: "block", lineHeight: 1.3 }}>
                  {m.label}
                </Typography>
                <Typography variant="h2" component="p" sx={{ lineHeight: 1.1 }}>
                  {typeof m.value === "number" ? (
                    Number(m.value).toLocaleString()
                  ) : (
                    <bdi dir="ltr">{m.value}</bdi>
                  )}
                </Typography>
                <Typography variant="caption" sx={{ display: "block", mt: 0.5 }}>
                  {m.note}
                </Typography>
              </Paper>
            ))}
          </Box>
          <Paper variant="outlined" sx={{ p: 2, mb: 2, borderRadius: 3 }}>
            <Typography variant="h3" component="h2">
              {t("Busiest accounts by space", "أكثر الحسابات استخداماً للمساحة")}
            </Typography>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
              {t(
                "Top 20 accounts across the newest scan of every file server",
                "أعلى ٢٠ حساباً من أحدث فحص لكل خادم ملفات",
              )}
            </Typography>
            <TableContainer>
              <Table>
                <TableHead>
                  <TableRow>
                    <TableCell>{t("ACCOUNT", "الحساب")}</TableCell>
                    <TableCell>{t("FILES", "الملفات")}</TableCell>
                    <TableCell>{t("SPACE", "المساحة")}</TableCell>
                    <TableCell sx={{ width: "35%" }}>{t("SHARE OF THE BIGGEST", "نسبة أكبر حساب")}</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {top.map((row: Row) => (
                    <TableRow key={row.owner} hover>
                      <TableCell>
                        <bdi dir="auto">{row.owner}</bdi>
                      </TableCell>
                      <TableCell>{Number(row.files).toLocaleString()}</TableCell>
                      <TableCell>
                        <bdi dir="ltr">{gigabytes(row.bytes)}</bdi>
                      </TableCell>
                      <TableCell>
                        <Box
                          sx={{
                            height: 8,
                            borderRadius: 4,
                            bgcolor: "action.hover",
                            overflow: "hidden",
                          }}
                        >
                          <Box
                            sx={{
                              height: "100%",
                              borderRadius: 4,
                              bgcolor: "primary.main",
                              width: `${Math.max(2, (Number(row.bytes) / biggest) * 100)}%`,
                            }}
                          />
                        </Box>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
          </Paper>
          <Paper variant="outlined" sx={{ p: 2, borderRadius: 3 }}>
            <Typography variant="h3" component="h2">
              {t("Scans", "الفحوص")}
            </Typography>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
              {t("One row per file server, newest scan each", "صف لكل خادم ملفات، بأحدث فحص")}
            </Typography>
            <TableContainer>
              <Table>
                <TableHead>
                  <TableRow>
                    <TableCell>{t("SERVER", "الخادم")}</TableCell>
                    <TableCell>{t("ROOT", "المسار")}</TableCell>
                    <TableCell>{t("FINISHED", "انتهى")}</TableCell>
                    <TableCell>{t("ACCOUNTS", "الحسابات")}</TableCell>
                    <TableCell>{t("FILES", "الملفات")}</TableCell>
                    <TableCell>{t("SPACE", "المساحة")}</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {s.scans.map((scan: Row) => (
                    <TableRow key={scan.id} hover>
                      <TableCell>
                        <bdi dir="auto">{scan.device}</bdi>
                      </TableCell>
                      <TableCell sx={{ maxWidth: 260, wordBreak: "break-all" }}>
                        <bdi dir="auto">{scan.root}</bdi>
                      </TableCell>
                      <TableCell sx={{ whiteSpace: "nowrap", color: "text.secondary" }}>
                        {clock(scan.finished_at)}
                      </TableCell>
                      <TableCell>{Number(scan.owner_count).toLocaleString()}</TableCell>
                      <TableCell>{Number(scan.file_count).toLocaleString()}</TableCell>
                      <TableCell>
                        <bdi dir="ltr">{gigabytes(scan.byte_count)}</bdi>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
            <Typography
              variant="caption"
              sx={{ display: "block", mt: 2, pt: 2, borderTop: "1px solid", borderColor: "divider" }}
            >
              {t(
                "A scan that could not read every folder says so in its errors column on the server; totals then cover what it could read.",
                "الفحص الذي لم يستطع قراءة كل المجلدات يظهر خطؤه على الخادم، وتغطي الإجماليات ما استطاع قراءته.",
              )}
            </Typography>
          </Paper>
        </>
      )}
    </>
  );
}

const OUTCOME: Record<string, [string, string, "success" | "warning" | "info"]> = {
  success: ["Succeeded", "ناجح", "success"],
  completed: ["Completed", "مكتمل", "success"],
  failed: ["Failed", "فاشل", "warning"],
  error: ["Failed", "فاشل", "warning"],
  denied: ["Denied", "مرفوض", "warning"],
};

function Audit({ session }: { session: any }) {
  const { t } = useLang();
  const { data, error, load } = useData("/audit", 15000);
  const [query, setQuery] = useState("");
  const [exportForm, setExportForm] = useState({
    from: "",
    to: "",
    actor: "",
    action: "",
  });
  const canExport = ["approver", "admin"].includes(session?.role);
  // An export with an unreadable date is refused rather than run on a range the person did not ask
  // for, so the two buttons stay shut until both dates can be read.
  const [datesOk, setDatesOk] = useState({ from: true, to: true });
  const datesReadable = datesOk.from && datesOk.to;
  function exportUrl(format: "csv" | "pdf") {
    const params = new URLSearchParams();
    if (exportForm.from) params.set("from", exportForm.from);
    if (exportForm.to) params.set("to", exportForm.to);
    if (exportForm.actor) params.set("actor", exportForm.actor);
    if (exportForm.action) params.set("action", exportForm.action);
    params.set("format", format);
    return `/api/console/audit/export?${params.toString()}`;
  }
  if (!data)
    return error ? <ErrorBox message={error} retry={load} /> : <Loading />;
  const rows = data.items.filter((r: Row) =>
    [r.actor, r.action, r.target]
      .join(" ")
      .toLowerCase()
      .includes(query.toLowerCase()),
  );
  return (
    <>
      <PageHeader
        eyebrow={t("ACCOUNTABILITY & TRACEABILITY", "التتبع والمساءلة")}
        title={t("Audit trail", "سجل التدقيق")}
        description={t(
          "A hash-chained record of console and administrator activity.",
          "سجل مترابط بالبصمات لنشاط المسؤولين ووحدة التحكم.",
        )}
      >
        <button className="btn secondary" onClick={load}>
          <RefreshCw size={15} />
          {t("Verify & refresh", "تحقق وتحديث")}
        </button>
      </PageHeader>
      <Paper
        variant="outlined"
        sx={{
          p: 2,
          mb: 2,
          borderRadius: 3,
          borderColor: data.integrity ? "divider" : "warning.main",
        }}
      >
        <Stack direction="row" spacing={1.5} alignItems="flex-start">
          <Box sx={{ color: data.integrity ? "success.main" : "warning.main", display: "flex" }}>
            <ShieldCheck size={24} />
          </Box>
          <Box sx={{ flex: 1 }}>
            <Typography variant="h4" component="h2">
              {data.integrity
                ? t("Audit chain verified", "تم التحقق من سلسلة التدقيق")
                : t("Audit integrity requires review", "تتطلب سلامة السجل المراجعة")}
            </Typography>
            <Typography variant="body2" color="text.secondary">
              {data.integrity
                ? t(
                    "Stored entries match their recorded hash links.",
                    "السجلات متطابقة مع روابط البصمات المخزنة.",
                  )
                : t(
                    `First broken entry: #${data.broken_at}`,
                    `أول سجل مكسور: رقم ${data.broken_at}`,
                  )}
            </Typography>
          </Box>
          <Chip
            size="small"
            variant="outlined"
            color={data.integrity ? "success" : "warning"}
            label={data.integrity ? t("Intact", "سليم") : t("Review required", "يحتاج مراجعة")}
          />
        </Stack>
      </Paper>
      {canExport && (
        <Paper variant="outlined" sx={{ p: 2, mb: 2, borderRadius: 3 }}>
          <Stack direction="row" spacing={1.5} alignItems="flex-start" sx={{ mb: 1.5 }}>
            <Box sx={{ flex: 1 }}>
              <Typography variant="h3" component="h2">
                {t("Export the trail", "تصدير السجل")}
              </Typography>
              <Typography variant="body2" color="text.secondary">
                {t(
                  "Take a copy for an auditor or a folder. The range and filters you use, and the fact that you exported, are written to the trail itself.",
                  "خذ نسخة للمراجع أو للأرشيف. النطاق والمرشحات التي استخدمتها، وواقعة التصدير نفسها، تُكتب في السجل.",
                )}
              </Typography>
            </Box>
            <Box sx={{ color: "primary.main", display: "flex" }}>
              <Download size={22} />
            </Box>
          </Stack>
          <Box
            sx={{
              display: "grid",
              gridTemplateColumns: { xs: "1fr", sm: "repeat(2, 1fr)", md: "repeat(4, 1fr)" },
              gap: 1.5,
            }}
          >
            <DateField
              label={t("From", "من")}
              value={exportForm.from}
              onChange={(iso, ok) => {
                setExportForm((form) => ({ ...form, from: iso }));
                setDatesOk((state) => ({ ...state, from: ok }));
              }}
            />
            <DateField
              label={t("To", "إلى")}
              value={exportForm.to}
              onChange={(iso, ok) => {
                setExportForm((form) => ({ ...form, to: iso }));
                setDatesOk((state) => ({ ...state, to: ok }));
              }}
            />
            <TextField
              size="small"
              label={t("Actor contains", "المستخدم يحتوي")}
              placeholder="it.supervisor"
              value={exportForm.actor}
              onChange={(e) => setExportForm({ ...exportForm, actor: e.target.value })}
              slotProps={{ htmlInput: { dir: "auto" } }}
            />
            <TextField
              size="small"
              label={t("Action contains", "الإجراء يحتوي")}
              placeholder={t("alert or login", "alert أو login")}
              value={exportForm.action}
              onChange={(e) => setExportForm({ ...exportForm, action: e.target.value })}
              slotProps={{ htmlInput: { dir: "auto" } }}
            />
          </Box>
          <Stack direction="row" spacing={1} sx={{ mt: 1.5, flexWrap: "wrap", gap: 1 }}>
            {datesReadable ? (
              <>
                <Button variant="outlined" href={exportUrl("csv")} download startIcon={<Download size={15} />}>
                  {t("Download CSV", "تنزيل CSV")}
                </Button>
                <Button variant="outlined" href={exportUrl("pdf")} download startIcon={<Download size={15} />}>
                  {t("Download PDF", "تنزيل PDF")}
                </Button>
              </>
            ) : (
              <>
                <Button variant="outlined" disabled startIcon={<Download size={15} />}>
                  {t("Download CSV", "تنزيل CSV")}
                </Button>
                <Button variant="outlined" disabled startIcon={<Download size={15} />}>
                  {t("Download PDF", "تنزيل PDF")}
                </Button>
              </>
            )}
          </Stack>
          <Typography variant="caption" sx={{ display: "block", mt: 1.5 }}>
            {t(
              "Empty dates mean the whole trail. Up to 5,000 rows per file, 50,000 at most. An approver or administrator can export; a viewer can read the trail and cannot take a copy.",
              "التواريخ الفارغة تعني السجل كله. حتى ٥٠٠٠ سجل في الملف، و٥٠٠٠٠ كحد أقصى. يصدّر المعتمِد أو المسؤول، والمشاهد يقرأ السجل ولا يأخذ نسخة.",
            )}
          </Typography>
        </Paper>
      )}
      <Paper variant="outlined" sx={{ p: 2, borderRadius: 3 }}>
        <Stack
          direction={{ xs: "column", md: "row" }}
          spacing={1.5}
          alignItems={{ md: "center" }}
          sx={{ mb: 1.5 }}
        >
          <Typography variant="h3" component="h2" sx={{ flex: 1 }}>
            {t("Recent entries", "أحدث السجلات")}
          </Typography>
          <TextField
            size="small"
            value={query}
            placeholder={t("Search actor, action, or target…", "ابحث بالمستخدم أو الإجراء أو الهدف…")}
            onChange={(e) => setQuery(e.target.value)}
            slotProps={{
              input: {
                "aria-label": t("Search audit trail", "ابحث في سجل التدقيق"),
                startAdornment: <Search size={16} />,
              },
            }}
            sx={{ minWidth: { md: 320 } }}
          />
        </Stack>
        <TableContainer>
          <Table>
            <TableHead>
              <TableRow>
                <TableCell>{t("TIME", "الوقت")}</TableCell>
                <TableCell>{t("WHO", "المستخدم")}</TableCell>
                <TableCell>{t("FROM (MACHINE)", "من (الجهاز)")}</TableCell>
                <TableCell>{t("FROM (IP)", "من (العنوان)")}</TableCell>
                <TableCell>{t("ACTION", "الإجراء")}</TableCell>
                <TableCell>{t("TARGET", "الهدف")}</TableCell>
                <TableCell>{t("OUTCOME", "النتيجة")}</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {rows.map((r: Row) => {
                const outcome = OUTCOME[r.outcome] || [r.outcome, r.outcome, "info"];
                return (
                  <TableRow key={r.id} hover>
                    <TableCell sx={{ whiteSpace: "nowrap", color: "text.secondary" }}>
                      {clock(r.ts)}
                    </TableCell>
                    <TableCell>
                      <Stack direction="row" spacing={1} alignItems="center">
                        <Avatar
                          variant="rounded"
                          sx={{
                            width: 26,
                            height: 26,
                            fontSize: 12,
                            bgcolor: "primary.light",
                            color: "primary.main",
                          }}
                        >
                          {(r.actor || "?").slice(0, 1).toUpperCase()}
                        </Avatar>
                        <bdi dir="auto">{r.actor || t("Anonymous", "غير معروف")}</bdi>
                      </Stack>
                    </TableCell>
                    <TableCell>
                      <bdi dir="auto">{r.source_machine || "—"}</bdi>
                    </TableCell>
                    <TableCell>
                      <bdi dir="auto">{r.source_ip || "—"}</bdi>
                    </TableCell>
                    <TableCell>
                      {/* The Arabic name in the cell, the machine code on hover and in the export. */}
                      <bdi dir="auto" title={r.action}>
                        {t(AUDIT_ACTION[r.action]?.[0] || r.action, AUDIT_ACTION[r.action]?.[1])}
                      </bdi>
                    </TableCell>
                    <TableCell sx={{ maxWidth: 300, wordBreak: "break-all" }}>
                      <bdi dir="auto">{r.target}</bdi>
                    </TableCell>
                    <TableCell>
                      <Chip size="small" variant="outlined" color={outcome[2]} label={t(outcome[0], outcome[1])} />
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </TableContainer>
        {!rows.length && (
          <Empty
            title={t("No matching audit entries", "لا سجلات مطابقة")}
            description={t("Try another search term.", "جرّب كلمة بحث أخرى.")}
            icon={FileCheck2}
          />
        )}
        <Typography variant="caption" sx={{ display: "block", mt: 2, pt: 2, borderTop: "1px solid", borderColor: "divider" }}>
          {t(
            "Showing up to 200 recent entries · Hash verification covers the complete stored chain.",
            "يُعرض حتى ٢٠٠ سجل حديث · التحقق بالبصمات يغطي السلسلة المخزنة كاملة.",
          )}
        </Typography>
      </Paper>
    </>
  );
}

const TABLE_PURPOSE: Record<string, [string, string]> = {
  devices: ["Enrolled agent identities", "هويات الوكلاء المسجلين"],
  file_events: ["Reported access checks", "فحوص الوصول المبلغة"],
  folders: ["Registered share paths", "مسارات المشاركات المسجلة"],
  probes: ["ACL observations", "ملاحظات صلاحيات الملفات"],
  requests: ["Access request history", "سجل طلبات الوصول"],
  device_commands: ["Command queue and results", "قائمة الأوامر ونتائجها"],
  audit: ["Hash-chained audit entries", "سجلات تدقيق مترابطة بالبصمات"],
  admins: ["Administrator accounts", "حسابات المسؤولين"],
  settings: ["Preferences and worker heartbeat", "التفضيلات ونبضة العامل"],
};

function System() {
  const { t } = useLang(),
    toast = useToast();
  const { data, error, load, refreshing } = useData("/system", 15000);
  const settings = useData("/settings", 60000);
  const [minutes, setMinutes] = useState(30),
    [saving, setSaving] = useState(false);
  useEffect(() => {
    if (settings.data)
      setMinutes(Number(settings.data.values.approval_minutes));
  }, [settings.data]);
  if (!data)
    return error ? <ErrorBox message={error} retry={load} /> : <Loading />;
  async function save(e: FormEvent) {
    e.preventDefault();
    setSaving(true);
    try {
      await api("/settings", {
        method: "POST",
        body: JSON.stringify({ approval_minutes: minutes }),
      });
      toast(t("Approval duration saved.", "حُفظت مدة الاعتماد."));
      void settings.load();
    } catch (e) {
      toast((e as Error).message, true);
    } finally {
      setSaving(false);
    }
  }
  const services = [
    {
      name: t("Backend API", "واجهة الخدمة الخلفية"),
      sub: t("Authenticated console and agent endpoints", "نقاط اللوحة والوكلاء الموثقة"),
      ok: true,
      icon: Server,
    },
    {
      name: t("Agent ingestion", "استقبال بيانات الوكلاء"),
      sub: t("Dedicated Windows-agent API", "واجهة مخصصة لوكلاء Windows"),
      ok: data.agent.connected,
      icon: Wifi,
    },
    {
      name:
        data.database.engine === "mysql"
          ? t("MySQL database", "قاعدة بيانات MySQL")
          : t("Database", "قاعدة البيانات"),
      sub: data.database.version,
      ok: data.database.connected,
      icon: Database,
    },
    {
      name: t("Background worker", "العامل الخلفي"),
      sub: data.worker.last_seen
        ? `${t("Heartbeat", "آخر نبضة")} ${relative(data.worker.last_seen)}`
        : t("Waiting for a worker heartbeat", "في انتظار نبضة من العامل"),
      ok: data.worker.online,
      icon: Activity,
    },
  ];
  return (
    <>
      <PageHeader
        eyebrow={t("WORKSPACE OPERATIONS", "عمليات مساحة العمل")}
        title={t("System & database", "النظام وقاعدة البيانات")}
        description={t(
          "Check your services, inspect stored data, and review configuration.",
          "تحقق من الخدمات والبيانات المخزنة وإعدادات مساحة العمل.",
        )}
      >
        <button className="btn secondary" onClick={load}>
          <RefreshCw size={15} className={refreshing ? "spin" : ""} />
          {t("Test connections", "اختبار الاتصالات")}
        </button>
      </PageHeader>
      <Box
        sx={{
          display: "grid",
          gridTemplateColumns: { xs: "1fr", sm: "repeat(2, 1fr)", lg: "repeat(4, 1fr)" },
          gap: 2,
          mb: 2,
        }}
      >
        {services.map((s) => (
          <Paper key={s.name} variant="outlined" sx={{ p: 2, borderRadius: 3 }}>
            <Stack direction="row" alignItems="flex-start" justifyContent="space-between" spacing={1}>
              <Avatar
                variant="rounded"
                sx={{ bgcolor: "primary.light", color: "primary.main", width: 38, height: 38 }}
              >
                <s.icon size={20} />
              </Avatar>
              <Chip
                size="small"
                variant="outlined"
                color={s.ok ? "success" : "warning"}
                label={s.ok ? t("Connected", "متصل") : t("Awaiting heartbeat", "في انتظار نبضة")}
              />
            </Stack>
            <Typography variant="h4" component="h2" sx={{ mt: 1.5 }}>
              {s.name}
            </Typography>
            <Typography variant="caption" sx={{ display: "block" }}>
              <bdi dir="auto">{s.sub}</bdi>
            </Typography>
          </Paper>
        ))}
      </Box>
      <Box
        sx={{
          display: "grid",
          gridTemplateColumns: { xs: "1fr", lg: "1.5fr 1fr" },
          gap: 2,
          mb: 2,
          alignItems: "start",
        }}
      >
        <Paper variant="outlined" sx={{ p: 2, borderRadius: 3 }}>
          <Stack direction="row" alignItems="flex-start" spacing={1.5} sx={{ mb: 1.5 }}>
            <Box sx={{ flex: 1 }}>
              <Typography variant="h3" component="h2">
                {t("Database explorer", "مستعرض قاعدة البيانات")}
              </Typography>
              <Typography variant="body2" color="text.secondary">
                {t("Row counts queried from the connected database", "أعداد السجلات من قاعدة البيانات المتصلة")}
              </Typography>
            </Box>
            <Button
              variant="outlined"
              size="small"
              href="/api/console/system/schema"
              startIcon={<ArrowDownToLine size={14} />}
            >
              {t("SQL schema", "مخطط SQL")}
            </Button>
          </Stack>
          <TableContainer>
            <Table>
              <TableHead>
                <TableRow>
                  <TableCell>{t("TABLE", "الجدول")}</TableCell>
                  <TableCell>{t("RECORDS", "السجلات")}</TableCell>
                  <TableCell>{t("CONTENT", "المحتوى")}</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {data.database.tables.map((table: Row) => {
                  const purpose = TABLE_PURPOSE[table.name];
                  return (
                    <TableRow key={table.name} hover>
                      <TableCell>
                        <Stack direction="row" spacing={1} alignItems="center">
                          <Box sx={{ color: "text.secondary", display: "flex" }}>
                            <Database size={14} />
                          </Box>
                          <bdi dir="ltr">{table.name}</bdi>
                        </Stack>
                      </TableCell>
                      <TableCell>
                        <b>{table.rows.toLocaleString()}</b>
                      </TableCell>
                      <TableCell sx={{ color: "text.secondary" }}>
                        {purpose ? t(purpose[0], purpose[1]) : "—"}
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </TableContainer>
          <Stack
            direction="row"
            spacing={1}
            alignItems="center"
            sx={{ mt: 2, pt: 2, borderTop: "1px solid", borderColor: "divider", color: "text.secondary" }}
          >
            <ShieldCheck size={14} />
            <Typography variant="caption">
              {t(
                "Credentials, password hashes, and device keys are not displayed.",
                "لا تُعرض بيانات الدخول ولا بصمات كلمات المرور ولا مفاتيح الأجهزة.",
              )}
            </Typography>
          </Stack>
        </Paper>
        <Stack spacing={2}>
          <Paper variant="outlined" sx={{ p: 2, borderRadius: 3 }}>
            <Typography variant="h3" component="h2">
              {t("Operating mode", "وضع التشغيل")}
            </Typography>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
              {t("Current runtime configuration", "إعدادات التشغيل الحالية")}
            </Typography>
            <Stack spacing={1}>
              {[
                [t("Endpoint restrictions", "قيود نقاط النهاية"), data.configuration.remote_commands],
                [t("AD membership changes", "تغيير عضوية الدليل"), data.configuration.directory_writes],
                [t("Device enrollment", "تسجيل الأجهزة"), data.configuration.enrollment],
              ].map(([label, enabled]) => (
                <Stack key={String(label)} direction="row" spacing={1} alignItems="center">
                  <Typography variant="body2" sx={{ flex: 1 }}>
                    {String(label)}
                  </Typography>
                  <Chip
                    size="small"
                    variant="outlined"
                    color={enabled ? "success" : "default"}
                    label={enabled ? t("Enabled", "مفعّل") : t("Off", "متوقف")}
                  />
                </Stack>
              ))}
            </Stack>
            <Stack direction="row" spacing={1} alignItems="flex-start" sx={{ mt: 1.5 }}>
              <Box sx={{ color: "primary.main", display: "flex", mt: 0.25 }}>
                <Eye size={17} />
              </Box>
              <Typography variant="caption">
                {data.configuration.monitoring_only
                  ? t(
                      "Connection testing and monitoring only. No blocking or permission changes are applied.",
                      "اختبار اتصال ومراقبة فقط. لا تُطبق أي حجب أو تغيير صلاحيات.",
                    )
                  : t(
                      "Controls are enabled by the server configuration. Review every command before sending.",
                      "التحكم مفعّل بإعداد الخادم. راجع كل أمر قبل إرساله.",
                    )}
              </Typography>
            </Stack>
          </Paper>
          <Paper variant="outlined" sx={{ p: 2, borderRadius: 3 }}>
            <Typography variant="h3" component="h2">
              {t("Approval preferences", "تفضيلات الموافقات")}
            </Typography>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
              {t(
                "Applies when directory approvals are enabled",
                "تُطبق عند تفعيل اعتمادات الدليل",
              )}
            </Typography>
            <Box component="form" onSubmit={save}>
              <Stack direction={{ xs: "column", sm: "row" }} spacing={1.5} alignItems={{ sm: "flex-end" }}>
                <TextField
                  type="number"
                  size="small"
                  label={t("Default grant duration", "مدة المنح الافتراضية")}
                  value={minutes}
                  onChange={(e) => setMinutes(Number(e.target.value))}
                  slotProps={{
                    htmlInput: { min: 5, max: 120, "aria-label": t("Approval duration in minutes", "مدة الاعتماد بالدقائق") },
                    inputLabel: { shrink: true },
                  }}
                  helperText={t("minutes", "دقيقة")}
                  sx={{ width: { xs: "100%", sm: 200 } }}
                />
                <Button type="submit" variant="outlined" disabled={saving} startIcon={saving ? <Loader2 className="spin" size={14} /> : <Check size={14} />}>
                  {t("Save preference", "حفظ التفضيل")}
                </Button>
              </Stack>
            </Box>
          </Paper>
        </Stack>
      </Box>
      <Paper variant="outlined" sx={{ p: 2, borderRadius: 3 }}>
        <Typography variant="h3" component="h2">
          {t("Connect with MySQL Workbench", "الاتصال باستخدام MySQL Workbench")}
        </Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
          {t(
            "Use the published MySQL port from your container environment.",
            "استخدم منفذ MySQL المنشور في بيئة الحاويات.",
          )}
        </Typography>
        <Box
          sx={{
            display: "grid",
            gridTemplateColumns: { xs: "1fr", md: "1.3fr 1fr" },
            gap: 2,
            alignItems: "start",
          }}
        >
          <Stack direction="row" spacing={1.5} alignItems="flex-start">
            <Avatar variant="rounded" sx={{ bgcolor: "primary.light", color: "primary.main", width: 42, height: 42 }}>
              <Database size={22} />
            </Avatar>
            <Box>
              <Typography variant="h4" component="h3">
                {t("Inspect the same database behind your console.", "افحص قاعدة البيانات نفسها خلف لوحتك.")}
              </Typography>
              <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
                {t("For this local test: Standard TCP/IP, host", "لهذا الاختبار المحلي: اتصال TCP/IP قياسي، الخادم")}{" "}
                <bdi dir="ltr">127.0.0.1</bdi>
                {t(", port", "، المنفذ")} <bdi dir="ltr">13306</bdi>
                {t(", schema", "، المخطط")} <bdi dir="ltr">nilehope_fileguard</bdi>
                {t(
                  ". Use the application database account from the generated environment file.",
                  ". استخدم حساب قاعدة بيانات التطبيق من ملف البيئة المولّد.",
                )}
              </Typography>
              <Typography variant="caption" sx={{ display: "block", mt: 1 }}>
                {t(
                  "When deployed to your VM, publish the database to the intended hospital interface and use the VM address from your PC. The cloud lab has no connection to your hospital network.",
                  "عند النشر على جهازك، انشر قاعدة البيانات على واجهة المستشفى المقصودة واستخدم عنوان الجهاز من حاسبك. لا صلة للمختبر السحابي بشبكة مستشفاك.",
                )}
              </Typography>
            </Box>
          </Stack>
          <Box
            component="pre"
            sx={{
              m: 0,
              p: 2,
              borderRadius: 2,
              bgcolor: "action.hover",
              direction: "ltr",
              textAlign: "left",
              fontFamily: "monospace",
              fontSize: 12,
              overflowX: "auto",
            }}
          >
            {
              "USE nilehope_fileguard;\n\nSELECT hostname, ip, agent_version, last_seen\nFROM devices\nORDER BY hostname;"
            }
          </Box>
        </Box>
      </Paper>
    </>
  );
}

function App() {
  const { t } = useLang();
  const [lang, setLang] = useState<Lang>(
      (localStorage.getItem("nile-language") as Lang) || "ar",
    ),
    [session, setSession] = useState<any>(null),
    [ready, setReady] = useState(false),
    [startupError, setStartupError] = useState(""),
    [toast, setToast] = useState<{ message: string; bad: boolean } | null>(
      null,
    );
  const notify = useCallback((message: string, bad = false) => {
    setToast({ message, bad });
  }, []);
  useEffect(() => {
    if (!toast) return;
    const id = setTimeout(() => setToast(null), 5000);
    return () => clearTimeout(id);
  }, [toast]);
  const bootstrap = useCallback(async () => {
    try {
      const data = await api("/session");
      setSession(data);
      setStartupError("");
    } catch (e) {
      setStartupError((e as Error).message);
    } finally {
      setReady(true);
    }
  }, []);
  useEffect(() => {
    void bootstrap();
    const handler = () => {
      setSession((s: any) => ({ ...s, user: null }));
      void bootstrap();
    };
    const needsPassword = () =>
      setSession((s: any) => ({ ...s, must_change_password: true }));
    window.addEventListener("session-expired", handler);
    window.addEventListener("password-change-required", needsPassword);
    return () => {
      window.removeEventListener("session-expired", handler);
      window.removeEventListener("password-change-required", needsPassword);
    };
  }, [bootstrap]);
  useEffect(() => {
    localStorage.setItem("nile-language", lang);
    document.documentElement.lang = lang;
    document.documentElement.dir = lang === "ar" ? "rtl" : "ltr";
  }, [lang]);
  async function logout() {
    try {
      await api("/logout", { method: "POST", body: "{}" });
      await bootstrap();
    } catch (e) {
      notify((e as Error).message, true);
    }
  }
  return (
    <Language.Provider
      value={{
        lang,
        t: (en, ar) => translate(lang as Lang, en, ar),
        toggle: () => setLang(lang === "en" ? "ar" : "en"),
      }}
    >
      <DesignSystem lang={(lang as "ar" | "en") || "ar"}>
      <ToastContext.Provider value={notify}>
        {!ready ? (
          <Loading />
        ) : startupError ? (
          <div className="startup-error">
            <ErrorBox message={startupError} retry={bootstrap} />
          </div>
        ) : session?.user && session.must_change_password ? (
          <PasswordGate session={session} onDone={bootstrap} />
        ) : session?.user ? (
          <BrowserRouter>
            <Shell session={session} onLogout={logout} />
          </BrowserRouter>
        ) : (
          <Login onLogin={(value) => setSession({ ...session, ...value })} />
        )}{" "}
        {toast && (
          <div className={`toast ${toast.bad ? "bad" : ""}`} role="status">
            {toast.bad ? <XCircle size={19} /> : <CheckCircle2 size={19} />}
            <span>{toast.message}</span>
            <button
              className="icon-btn"
              onClick={() => setToast(null)}
              aria-label={t("Dismiss notification")}
            >
              <X size={15} />
            </button>
          </div>
        )}
      </ToastContext.Provider>
      </DesignSystem>
    </Language.Provider>
  );
}
createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);

