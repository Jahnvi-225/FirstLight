"use client";

import { useEffect, useState } from "react";

export type Theme = "dark" | "light";
const KEY = "opspilot-theme";

export function getTheme(): Theme {
  if (typeof document === "undefined") return "dark";
  return document.documentElement.dataset.theme === "light" ? "light" : "dark";
}

export function applyTheme(theme: Theme) {
  document.documentElement.dataset.theme = theme;
  try { localStorage.setItem(KEY, theme); } catch { /* private mode */ }
}

export function useTheme(): [Theme, (t: Theme) => void] {
  const [theme, setTheme] = useState<Theme>("dark");
  useEffect(() => {
    const saved = (localStorage.getItem(KEY) as Theme | null) ?? "dark";
    applyTheme(saved);
    setTheme(saved);
  }, []);
  const set = (t: Theme) => { applyTheme(t); setTheme(t); };
  return [theme, set];
}
