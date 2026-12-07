import type { Locale } from "../../i18n";

const localeTag = (locale: Locale) => (locale === "ru" ? "ru-RU" : "en-US");

export function formatWhen(locale: Locale, value: number | Date | null | undefined) {
  if (value === null || value === undefined) return "—";
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat(localeTag(locale), {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: "UTC",
  }).format(date);
}

export function formatDate(locale: Locale, value: number | Date | null | undefined) {
  if (value === null || value === undefined) return "—";
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat(localeTag(locale), {
    dateStyle: "medium",
    timeZone: "UTC",
  }).format(date);
}

/** Formats an ISO calendar date (YYYY-MM-DD) without shifting the day in local time. */
export function formatDay(locale: Locale, value: string | null | undefined) {
  if (!value) return "—";
  const date = new Date(`${value}T00:00:00Z`);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat(localeTag(locale), {
    dateStyle: "medium",
    timeZone: "UTC",
  }).format(date);
}

export function formatNumber(locale: Locale, value: number) {
  return new Intl.NumberFormat(localeTag(locale)).format(value);
}

export function formatWeight(locale: Locale, value: number) {
  return new Intl.NumberFormat(localeTag(locale), {
    maximumFractionDigits: 2,
  }).format(value);
}

export function withQuery(path: string, params: Record<string, string | number | undefined | null>) {
  const url = new URL(path, "https://gymlog.invalid");
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") {
      url.searchParams.set(key, String(value));
    }
  }
  return `${url.pathname}${url.search}`;
}

export function pageHref(path: string, params: Record<string, string>, page: number) {
  return withQuery(path, { ...params, page });
}
