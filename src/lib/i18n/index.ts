import { useSyncExternalStore } from 'react';
import { en, messages, type Message, type MessageKey } from './messages';

export type Language = 'en' | 'ru';
export type LanguagePreference = 'system' | Language;

export interface I18nState {
  preference: LanguagePreference;
  locale: Language;
  systemLanguage: Language;
}

const STORAGE_KEY = 'gymlog-language';
const listeners = new Set<() => void>();

function isLanguage(value: unknown): value is Language {
  return value === 'en' || value === 'ru';
}

function isPreference(value: unknown): value is LanguagePreference {
  return value === 'system' || isLanguage(value);
}

export function normalizeLanguage(tag?: string | null): Language | null {
  if (!tag) return null;
  const base = tag.toLowerCase().split(/[-_]/)[0];
  if (base === 'ru') return 'ru';
  if (base === 'en') return 'en';
  return null;
}

/** The primary system language, limited to the supported ones. */
export function detectSystemLanguage(): Language {
  if (typeof navigator === 'undefined') return 'en';
  return normalizeLanguage(navigator.language) ?? 'en';
}

function readPreference(): LanguagePreference {
  try {
    const stored = localStorage.getItem(STORAGE_KEY);
    if (isPreference(stored)) return stored;
  } catch {
    /* localStorage may be unavailable in private mode */
  }
  return 'system';
}

function resolve(preference: LanguagePreference, system: Language): Language {
  return preference === 'system' ? system : preference;
}

let state: I18nState = {
  preference: readPreference(),
  systemLanguage: detectSystemLanguage(),
  locale: 'en',
};
state = { ...state, locale: resolve(state.preference, state.systemLanguage) };

function getState() {
  return state;
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function notify() {
  for (const listener of listeners) listener();
}

function pluralForm(locale: Language, count: number) {
  try {
    return new Intl.PluralRules(locale === 'ru' ? 'ru-RU' : 'en-US').select(count);
  } catch {
    return 'other';
  }
}

function interpolate(template: string, params?: Record<string, string | number>) {
  if (!params) return template;
  return template.replace(/\{(\w+)\}/g, (match, name: string) => {
    const value = params[name];
    return value === undefined ? match : String(value);
  });
}

function selectMessage(message: Message, params?: Record<string, string | number>) {
  if (typeof message === 'string') return message;
  const count = Number(params?.count ?? 0);
  const form = pluralForm(state.locale, count);
  const byForm = message[form as keyof typeof message];
  if (byForm) return byForm;
  if (form === 'one') return message.one;
  if (form === 'few') return message.few ?? message.many ?? message.other ?? message.one;
  if (form === 'many') return message.many ?? message.other ?? message.few ?? message.one;
  return message.other ?? message.many ?? message.few ?? message.one;
}

/**
 * Translate a message key for the current language.
 * Count messages are chosen automatically when `count` is provided.
 */
export function t(key: MessageKey, params?: Record<string, string | number>) {
  const message = (messages[state.locale] as Record<string, Message>)[key] ?? en[key];
  if (!message) return String(key);
  return interpolate(selectMessage(message, params), params);
}

/** Translate a catalog value by its normalized key, falling back to a humanized form. */
export function translateCatalog(
  prefix: 'category' | 'equipment' | 'target',
  value: string,
  fallback: string,
) {
  const key = `${prefix}.${value}`.replace(/\s+/g, '_');
  const fullKey = `catalog.${key}` as MessageKey;
  if (fullKey in en) return t(fullKey);
  return fallback;
}

export function hasMessage(key: string): key is MessageKey {
  return key in en;
}

export function getLocale(): Language {
  return state.locale;
}

export function getLanguagePreference(): LanguagePreference {
  return state.preference;
}

export function setLanguagePreference(next: LanguagePreference) {
  if (!isPreference(next)) return;
  try {
    if (next === 'system') localStorage.removeItem(STORAGE_KEY);
    else localStorage.setItem(STORAGE_KEY, next);
  } catch {
    /* the choice still lasts until reload */
  }
  update({ ...state, preference: next, locale: resolve(next, state.systemLanguage) });
}

function applyToDocument() {
  if (typeof document === 'undefined') return;
  document.documentElement.lang = state.locale;
  document.title = t('app.title');
  document
    .querySelector('meta[name="description"]')
    ?.setAttribute('content', t('app.description'));
}

function update(next: I18nState) {
  const changed =
    next.preference !== state.preference ||
    next.locale !== state.locale ||
    next.systemLanguage !== state.systemLanguage;
  state = next;
  if (!changed) return;
  applyToDocument();
  notify();
}

function refreshSystemLanguage() {
  const system = detectSystemLanguage();
  const locale = resolve(state.preference, system);
  update({ ...state, systemLanguage: system, locale });
}

/** Reactive language state for UI. */
export function useI18n() {
  const snapshot = useSyncExternalStore(subscribe, getState, getState);
  return {
    ...snapshot,
    t,
    setLanguagePreference,
    detectSystemLanguage,
  };
}

if (typeof window !== 'undefined') {
  applyToDocument();
  window.addEventListener('languagechange', refreshSystemLanguage);
}
