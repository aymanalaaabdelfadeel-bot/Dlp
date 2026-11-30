/**
 * The FileGuard design system, defined once.
 *
 * Foundation: Material UI v6 on Emotion, with the RTL stylis plugin. It was chosen over a headless
 * kit (Radix/shadcn) because this console is tables, forms, dialogs and status at 1366px in Arabic:
 * MUI ships those patterns already right-to-left, with a type scale and spacing rhythm we can own.
 * The tokens below are ours, not Material's defaults - the hospital's own colour roles, an Arabic
 * type scale that holds at 100% zoom, and one spacing unit.
 */
import { createTheme, type ThemeOptions } from "@mui/material/styles";

/** Colour roles. One name per job, so no screen invents its own green. */
export const roles = {
  // The hospital's own identity, taken from brand.css rather than invented: the magenta is Nile
  // Hope's, the navy and blue are its secondaries, the paper is the tint its documents use.
  ink: "#241E28",
  inkSoft: "#7C7280",
  line: "#ECE0E7",
  surface: "#FFFFFF",
  canvas: "#FAF6F9",
  primary: "#9A1A5F",
  primarySoft: "#FBEBF6",
  info: "#1A75BB",
  success: "#0B7A53",
  successSoft: "#E7F6EF",
  warning: "#B45309",
  warningSoft: "#FDF3E7",
  danger: "#C8102E",
  dangerSoft: "#FDECEA",
  focus: "#9A1A5F",
};

const heading = '"Noto Kufi Arabic", "Inter", system-ui, sans-serif';
const body = '"Noto Naskh Arabic", "Inter", system-ui, sans-serif';

/** A type scale for Arabic first: Naskh for reading, Kufi for labels and numbers in headings. */
const typography = {
  fontFamily: body,
  fontSize: 14,
  h1: { fontFamily: heading, fontSize: 26, fontWeight: 700, lineHeight: 1.5 },
  h2: { fontFamily: heading, fontSize: 21, fontWeight: 700, lineHeight: 1.5 },
  h3: { fontFamily: heading, fontSize: 17, fontWeight: 600, lineHeight: 1.6 },
  h4: { fontFamily: heading, fontSize: 15, fontWeight: 600, lineHeight: 1.6 },
  h5: { fontFamily: heading, fontSize: 14, fontWeight: 600, lineHeight: 1.6 },
  h6: { fontFamily: heading, fontSize: 13, fontWeight: 600, lineHeight: 1.6 },
  body1: { fontSize: 14, lineHeight: 1.75 },
  body2: { fontSize: 13, lineHeight: 1.75 },
  caption: { fontSize: 12, lineHeight: 1.7, color: roles.inkSoft },
  button: { fontFamily: heading, fontSize: 13, fontWeight: 600, textTransform: "none" as const },
  overline: {
    fontFamily: heading,
    fontSize: 11,
    letterSpacing: "0.06em",
    fontWeight: 600,
    color: roles.inkSoft,
  },
};

export function buildTheme(direction: "rtl" | "ltr" = "rtl") {
  const options: ThemeOptions = {
    direction,
    palette: {
      mode: "light",
      primary: { main: roles.primary, light: roles.primarySoft, contrastText: "#FFFFFF" },
      secondary: { main: roles.info },
      // Navy is the hospital's second identity colour and is used for structure, not for actions.
      
      success: { main: roles.success, light: roles.successSoft },
      warning: { main: roles.warning, light: roles.warningSoft },
      error: { main: roles.danger, light: roles.dangerSoft },
      info: { main: roles.info },
      text: { primary: roles.ink, secondary: roles.inkSoft },
      divider: roles.line,
      background: { default: roles.canvas, paper: roles.surface },
    },
    typography,
    shape: { borderRadius: 10 },
    spacing: 8,
    shadows: [
      "none",
      "0 1px 2px rgba(11,18,32,0.06)",
      "0 2px 6px rgba(11,18,32,0.07)",
      "0 4px 14px rgba(11,18,32,0.08)",
      "0 8px 24px rgba(11,18,32,0.10)",
      ...Array(20).fill("0 12px 32px rgba(11,18,32,0.12)"),
    ] as ThemeOptions["shadows"],
    components: {
      MuiCssBaseline: {
        styleOverrides: {
          body: { backgroundColor: roles.canvas, color: roles.ink },
          "::selection": { background: roles.primarySoft },
          // Arabic first: Naskh reads at 13-14px, and the numbers inside a Latin run keep their order.
          '[dir="rtl"] .numeric, [dir="rtl"] code, [dir="rtl"] .mono': { direction: "ltr", unicodeBidi: "isolate" },
        },
      },
      MuiPaper: {
        defaultProps: { elevation: 0 },
        styleOverrides: {
          root: { backgroundImage: "none" },
          outlined: { borderColor: roles.line },
        },
      },
      MuiButton: {
        defaultProps: { disableElevation: true },
        styleOverrides: {
          root: { minHeight: 36, paddingInline: 16, borderRadius: 8 },
          sizeSmall: { minHeight: 30, paddingInline: 12 },
        },
      },
      MuiTable: { defaultProps: { size: "small" } },
      MuiTableCell: {
        styleOverrides: {
          root: { borderColor: roles.line, paddingBlock: 10, fontSize: 13 },
          head: {
            fontFamily: heading,
            fontSize: 11,
            letterSpacing: "0.06em",
            color: roles.inkSoft,
            backgroundColor: roles.canvas,
            fontWeight: 600,
          },
        },
      },
      MuiTableRow: {
        styleOverrides: {
          root: {
            "&:hover": { backgroundColor: roles.primarySoft },
            "&:last-child td": { borderBottom: 0 },
          },
        },
      },
      MuiChip: {
        styleOverrides: {
          root: { fontFamily: heading, fontSize: 12, fontWeight: 600, borderRadius: 6 },
          sizeSmall: { height: 24 },
        },
      },
      MuiTextField: { defaultProps: { size: "small" } },
      MuiOutlinedInput: {
        styleOverrides: {
          root: { backgroundColor: roles.surface, borderRadius: 8 },
          notchedOutline: { borderColor: roles.line },
        },
      },
      MuiDialog: {
        styleOverrides: {
          paper: { borderRadius: 14, border: `1px solid ${roles.line}`, boxShadow: "0 16px 40px rgba(11,18,32,0.16)" },
        },
      },
      MuiDialogTitle: {
        styleOverrides: { root: { fontFamily: heading, fontSize: 17, fontWeight: 700 } },
      },
      MuiTooltip: {
        styleOverrides: { tooltip: { fontFamily: body, fontSize: 12, backgroundColor: roles.ink } },
      },
    },
  };
  return createTheme(options);
}
