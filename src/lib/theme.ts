import { useSyncExternalStore } from 'react';

export type ThemeChoice = 'light' | 'dark' | 'system';

export type ResolvedTheme = 'light' | 'dark';

const STORAGE_KEY = 'gymlog-theme';
const CANVAS_DARK = '#0b0c0b';
const CANVAS_LIGHT = '#f4f6ef';

function isThemeChoice(value: unknown): value is ThemeChoice {
  return value === 'light' || value === 'dark' || value === 'system';
}

function readChoice(): ThemeChoice {
  try {
    const value = localStorage.getItem(STORAGE_KEY);
    if (isThemeChoice(value)) return value;
  } catch {
    /* private browsing — fall back to light */
  }
  return 'light';
}

let choice: ThemeChoice = readChoice();
const listeners = new Set<() => void>();

function prefersDark(): boolean {
  return window.matchMedia('(prefers-color-scheme: dark)').matches;
}

/** Effective theme for a choice: "system" resolves to light/dark. */
export function resolveTheme(value: ThemeChoice = choice): ResolvedTheme {
  if (value === 'dark') return 'dark';
  if (value === 'system') return prefersDark() ? 'dark' : 'light';
  return 'light';
}

function applyTheme() {
  const resolved = resolveTheme();
  document.documentElement.classList.toggle('dark', resolved === 'dark');
  document
    .querySelector('meta[name="theme-color"]')
    ?.setAttribute('content', resolved === 'dark' ? CANVAS_DARK : CANVAS_LIGHT);
}

function notify() {
  for (const listener of listeners) listener();
}

export function getTheme(): ThemeChoice {
  return choice;
}

export function setTheme(next: ThemeChoice) {
  choice = next;
  try {
    localStorage.setItem(STORAGE_KEY, next);
  } catch {
    /* without localStorage the theme lasts until reload */
  }
  applyTheme();
  notify();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** Reactive theme choice for the UI. */
export function useTheme(): [ThemeChoice, (next: ThemeChoice) => void] {
  const value = useSyncExternalStore(subscribe, getTheme);
  return [value, setTheme];
}

// Initialization: the boot script in index.html already set the class before
// the first frame; here we only bring meta theme-color up to date.
if (typeof window !== 'undefined' && typeof document !== 'undefined') {
  applyTheme();
  window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => {
    // System mode reacts to system theme changes on the fly.
    if (choice === 'system') {
      applyTheme();
      notify();
    }
  });
}
