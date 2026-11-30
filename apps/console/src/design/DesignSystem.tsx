/**
 * One provider around the whole console: the theme, the right-to-left cache, and the baseline.
 *
 * The RTL cache is what makes every Material component lay itself out for Arabic; without it the
 * console would be Arabic text in a left-to-right skeleton, which is what the old screens looked
 * like. Switching language swaps the cache and the theme direction together, so nothing has to be
 * styled twice.
 */
import { useMemo, type ReactNode } from "react";
import { CacheProvider } from "@emotion/react";
import createCache from "@emotion/cache";
import rtlPlugin from "stylis-plugin-rtl";
// stylis ships no types of its own; the prefixer is a plain function and this is its whole shape.
// eslint-disable-next-line @typescript-eslint/ban-ts-comment
// @ts-expect-error untyped package
import { prefixer } from "stylis";
import CssBaseline from "@mui/material/CssBaseline";
import { ThemeProvider } from "@mui/material/styles";
import { buildTheme } from "./theme";

const rtlCache = createCache({ key: "fg-rtl", stylisPlugins: [prefixer, rtlPlugin] });
const ltrCache = createCache({ key: "fg-ltr", stylisPlugins: [prefixer] });

export function DesignSystem({
  lang,
  children,
}: {
  lang: "ar" | "en";
  children: ReactNode;
}) {
  const theme = useMemo(() => buildTheme(lang === "ar" ? "rtl" : "ltr"), [lang]);
  const cache = lang === "ar" ? rtlCache : ltrCache;
  return (
    <CacheProvider value={cache}>
      <ThemeProvider theme={theme}>
        <CssBaseline />
        {children}
      </ThemeProvider>
    </CacheProvider>
  );
}
