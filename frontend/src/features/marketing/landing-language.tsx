"use client";

import { createContext, useContext, useEffect, type ReactNode } from "react";
import { usePreferences } from "@/features/studio/preferences";
import { getUiLocale, normalizeUiLanguage, UI_LANGUAGES, type UiLanguage } from "@/features/studio/i18n";
import translations from "./landing-translations.json";

export const LANDING_LANGUAGES = UI_LANGUAGES.map(option => [option.id, option.label] as const);

type LandingLanguage = UiLanguage;
type ContextValue = { language: LandingLanguage; setLanguage: (language: LandingLanguage) => void };

const LandingLanguageContext = createContext<ContextValue | null>(null);
const languageCodes = new Set<string>(UI_LANGUAGES.map(option => option.id));

function normalizeLandingLanguage(raw: string | null | undefined): LandingLanguage | null {
  if (!raw) return null;
  if (raw === "zh-CN" || raw === "zh-TW") return "zh";
  if (languageCodes.has(raw)) return normalizeUiLanguage(raw);
  return null;
}

export function LandingLanguageProvider({ children }: { children: ReactNode }) {
  const base = usePreferences();

  useEffect(() => {
    try {
      const legacyStored = localStorage.getItem("reviewlab.landing-language");
      if (legacyStored) {
        const normalized = normalizeLandingLanguage(legacyStored);
        if (normalized && normalized !== base.language) {
          base.setLanguage(normalized);
        }
        localStorage.removeItem("reviewlab.landing-language");
      }
    } catch {
      /* storage is optional */
    }
    // Migrate legacy landing-only preference once on mount.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    document.documentElement.setAttribute("data-landing-language", "");
    document.documentElement.lang = getUiLocale(base.language);
    return () => {
      document.documentElement.removeAttribute("data-landing-language");
      document.documentElement.lang = getUiLocale(base.language);
    };
  }, [base.language]);

  function setLanguage(value: LandingLanguage) {
    base.setLanguage(normalizeUiLanguage(value));
  }

  return (
    <LandingLanguageContext.Provider value={{ language: base.language, setLanguage }}>
      {children}
    </LandingLanguageContext.Provider>
  );
}

export function useLandingPreferences() {
  const base = usePreferences();
  const landing = useContext(LandingLanguageContext);
  const language: UiLanguage = landing?.language ?? base.language;
  const dictionary = translations as Record<string, Record<string, string>>;

  return {
    ...base,
    language,
    isLanding: Boolean(landing),
    setLanguage: (value: string) => {
      const normalized = normalizeLandingLanguage(value);
      if (normalized) {
        if (landing) landing.setLanguage(normalized);
        else base.setLanguage(normalized);
      }
    },
    t: (vi: string, en: string) => {
      if (language === "vi") return vi;
      if (language === "en") return en;
      return dictionary[language]?.[en] ?? base.t(vi, en);
    },
    number: (value: number) => value.toLocaleString(getUiLocale(language)),
  };
}
