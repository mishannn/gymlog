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
    /* приватный режим браузера — просто берём светлую */
  }
  return 'light';
}

let choice: ThemeChoice = readChoice();
const listeners = new Set<() => void>();

function prefersDark(): boolean {
  return window.matchMedia('(prefers-color-scheme: dark)').matches;
}

/** Фактическая тема для выбранного режима: «system» раскрывается в light/dark. */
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
    /* без localStorage тема живёт до перезагрузки */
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

/** Реактивный доступ к выбору темы для UI. */
export function useTheme(): [ThemeChoice, (next: ThemeChoice) => void] {
  const value = useSyncExternalStore(subscribe, getTheme);
  return [value, setTheme];
}

// Инициализация: boot-скрипт в index.html уже поставил класс до первого
// кадра, здесь лишь доводим meta theme-color до актуального значения.
if (typeof window !== 'undefined' && typeof document !== 'undefined') {
  applyTheme();
  window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => {
    // Режим «как в системе» реагирует на смену системной темы на лету.
    if (choice === 'system') {
      applyTheme();
      notify();
    }
  });
}
