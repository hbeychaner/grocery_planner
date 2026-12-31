import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

export type AppLang = "en" | "cs";

interface LanguageContextValue {
  lang: AppLang;
  setLang: (next: AppLang) => void;
  t: (en: string, cs: string) => string;
}

const LanguageContext = createContext<LanguageContextValue>({
  lang: "en",
  setLang: () => {},
  t: (en) => en,
});

export function LanguageProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<AppLang>(() => {
    try {
      const saved = localStorage.getItem("gp_lang");
      return saved === "cs" ? "cs" : "en";
    } catch {
      return "en";
    }
  });

  function setLang(next: AppLang) {
    setLangState(next);
    try {
      localStorage.setItem("gp_lang", next);
    } catch {
      // ignore storage errors
    }
  }

  useEffect(() => {
    document.documentElement.lang = lang;
    document.title =
      lang === "cs" ? "Nákupní plánovač — ceny v Praze" : "Grocery Planner — Prague prices";
  }, [lang]);

  function t(en: string, cs: string): string {
    return lang === "cs" ? cs : en;
  }

  return (
    <LanguageContext.Provider value={{ lang, setLang, t }}>
      {children}
    </LanguageContext.Provider>
  );
}

export function useLang() {
  return useContext(LanguageContext);
}

export const STORE_NAMES: Record<string, string> = { rohlik: "Rohlík", kosik: "Košík" };

const BASE_UNITS: Record<string, string> = { g: "kg", ml: "l" };

/** Prices, units and dates in the chosen language. */
export function useMoney() {
  const { lang, t } = useLang();
  const locale = lang === "cs" ? "cs-CZ" : "en-GB";
  const number = (value: number, digits: number) =>
    value.toLocaleString(locale, { minimumFractionDigits: digits, maximumFractionDigits: digits });
  return {
    money: (value: number) => `${number(value, 2)}\u00a0Kč`,
    /** Unit prices are quoted per kilogram and litre even when the pack is in grams. */
    unitName: (unit: string) =>
      unit === "pcs"
        ? t("pc", "ks")
        : unit === "wash"
          ? t("wash", "dávka")
          : unit === "unknown"
            ? t("unit", "jedn.")
            : BASE_UNITS[unit] ?? unit,
    pack: (size: number, unit: string) => {
      const trim = (value: number) => Number(value.toPrecision(3)).toLocaleString(locale);
      if (unit === "kg" && size < 1) return `${trim(size * 1000)} g`;
      if (unit === "l" && size < 1) return `${trim(size * 1000)} ml`;
      return unit === "unknown" ? "" : `${trim(size)} ${unit === "pcs" ? t("pcs", "ks") : unit}`;
    },
    date: (iso: string) => new Date(iso).toLocaleDateString(locale, { day: "numeric", month: "long" }),
  };
}
