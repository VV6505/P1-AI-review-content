"use client";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import type { Theme } from "./model";
import { getUiLocale, normalizeUiLanguage, translateUi, type UiLanguage } from "./i18n";

export type VideoView = "grid" | "list";
export type WorkflowMode = "manual" | "automation";
export type ComposerStyle = "classic" | "dock";

type Preferences = {
  language: UiLanguage;
  theme: Theme;
  videoView: VideoView;
  composerStyle: ComposerStyle;
  sidebarCollapsed: boolean;
  workflowMode: WorkflowMode;
  setLanguage: (value: UiLanguage) => void;
  setTheme: (value: Theme) => void;
  setVideoView: (value: VideoView) => void;
  setComposerStyle: (value: ComposerStyle) => void;
  setSidebarCollapsed: (value: boolean) => void;
  setWorkflowMode: (value: WorkflowMode) => void;
  t: (vi: string, en: string) => string;
  number: (value: number) => string;
  date: (value: string) => string;
};

const Context = createContext<Preferences | null>(null);

export function PreferencesProvider({ children }: { children: ReactNode }) {
  const [language, changeLanguage] = useState<UiLanguage>("vi");
  const [theme, changeTheme] = useState<Theme>("light");
  const [videoView, changeVideoView] = useState<VideoView>("grid");
  const [composerStyle, changeComposerStyle] = useState<ComposerStyle>("classic");
  const [sidebarCollapsed, changeSidebarCollapsed] = useState(false);
  const [workflowMode, changeWorkflowMode] = useState<WorkflowMode>("manual");

  useEffect(() => {
    let alive = true;
    const restore = () => {
      if (!alive) return;
      try {
        changeLanguage(normalizeUiLanguage(localStorage.getItem("reviewlab.language")));
        changeTheme(localStorage.getItem("reviewlab.theme") === "dark" ? "dark" : "light");
        changeVideoView(localStorage.getItem("reviewlab.video-view") === "list" ? "list" : "grid");
        changeComposerStyle(localStorage.getItem("reviewlab.composer-style") === "dock" ? "dock" : "classic");
        changeSidebarCollapsed(localStorage.getItem("reviewlab.sidebar") === "collapsed");
        changeWorkflowMode(localStorage.getItem("reviewlab.workflow-mode") === "automation" ? "automation" : "manual");
      } catch {
        /* Preferences remain available for this session. */
      }
    };
    queueMicrotask(restore);
    const sync = (event: StorageEvent) => {
      if (event.key?.startsWith("reviewlab.")) restore();
    };
    window.addEventListener("storage", sync);
    return () => {
      alive = false;
      window.removeEventListener("storage", sync);
    };
  }, []);

  useEffect(() => {
    if (!document.documentElement.hasAttribute("data-landing-language")) document.documentElement.lang = language;
    document.documentElement.classList.toggle("dark", theme === "dark");
    document.documentElement.dataset.composerStyle = composerStyle;
  }, [language, theme, composerStyle]);

  const save = useCallback((key: string, value: string) => {
    try {
      localStorage.setItem(key, value);
    } catch {
      // Ignore storage quota errors
    }
  }, []);

  const setLanguage = useCallback((value: UiLanguage) => {
    const safe = normalizeUiLanguage(value);
    changeLanguage(safe);
    save("reviewlab.language", safe);
  }, [save]);

  const setTheme = useCallback((value: Theme) => {
    changeTheme(value);
    save("reviewlab.theme", value);
  }, [save]);

  const setVideoView = useCallback((value: VideoView) => {
    changeVideoView(value);
    save("reviewlab.video-view", value);
  }, [save]);

  const setComposerStyle = useCallback((value: ComposerStyle) => {
    changeComposerStyle(value);
    save("reviewlab.composer-style", value);
  }, [save]);

  const setSidebarCollapsed = useCallback((value: boolean) => {
    changeSidebarCollapsed(value);
    save("reviewlab.sidebar", value ? "collapsed" : "expanded");
  }, [save]);

  const setWorkflowMode = useCallback((value: WorkflowMode) => {
    changeWorkflowMode(value);
    save("reviewlab.workflow-mode", value);
  }, [save]);

  const locale = getUiLocale(language);

  const t = useCallback((vi: string, en: string) => translateUi(language, vi, en), [language]);
  const number = useCallback((value: number) => value.toLocaleString(locale), [locale]);
  const date = useCallback(
    (value: string) =>
      new Date(value).toLocaleString(locale, {
        timeZone: "Asia/Ho_Chi_Minh",
        dateStyle: "short",
        timeStyle: "short",
      }),
    [locale],
  );

  const contextValue = useMemo<Preferences>(
    () => ({
      language,
      theme,
      videoView,
      composerStyle,
      sidebarCollapsed,
      workflowMode,
      setLanguage,
      setTheme,
      setVideoView,
      setComposerStyle,
      setSidebarCollapsed,
      setWorkflowMode,
      t,
      number,
      date,
    }),
    [
      language,
      theme,
      videoView,
      composerStyle,
      sidebarCollapsed,
      workflowMode,
      setLanguage,
      setTheme,
      setVideoView,
      setComposerStyle,
      setSidebarCollapsed,
      setWorkflowMode,
      t,
      number,
      date,
    ],
  );

  return <Context.Provider value={contextValue}>{children}</Context.Provider>;
}

export function usePreferences() {
  const value = useContext(Context);
  if (!value) throw new Error("PreferencesProvider required");
  return value;
}
