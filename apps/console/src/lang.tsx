import { createContext, useContext } from "react";
import { ar } from "./ar";

/**
 * The console's two languages.
 *
 * `t("English")` looks the English string up in `ar` and returns the Arabic
 * when the console is in Arabic. A call that passes the Arabic explicitly,
 * `t("English", "عربي")`, wins over the dictionary. A string with no Arabic
 * entry falls back to English, so a half-filled dictionary never breaks a
 * screen: it shows English until the entry lands.
 */
export type Lang = "en" | "ar";

export type LangValue = {
  lang: Lang;
  t: (en: string, arabic?: string) => string;
  toggle: () => void;
};

export const Language = createContext<LangValue>({
  lang: "en",
  t: (en: string) => en,
  toggle: () => {},
});

export const useLang = () => useContext(Language);

export function translate(lang: Lang, en: string, arabic?: string) {
  if (lang !== "ar") return en;
  return arabic ?? ar[en] ?? en;
}
