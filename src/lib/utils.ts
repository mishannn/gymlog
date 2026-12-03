import { clsx, type ClassValue } from 'clsx';
import { twMerge } from 'tailwind-merge';
import { getLocale, t } from './i18n';

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function capitalize(value: string) {
  return value.charAt(0).toUpperCase() + value.slice(1);
}

export function capitalizeWords(value: string) {
  return value.replace(
    /(^|[\s-])([a-zа-яё])/gi,
    (_match, sep: string, ch: string) => sep + ch.toUpperCase(),
  );
}

const numberFormats = new Map<string, Intl.NumberFormat>();

function numberFormat(maxFractionDigits: number) {
  const locale = getLocale();
  const key = `${locale}:${maxFractionDigits}`;
  let format = numberFormats.get(key);
  if (!format) {
    format = new Intl.NumberFormat(locale === 'ru' ? 'ru-RU' : 'en-US', {
      maximumFractionDigits: maxFractionDigits,
    });
    numberFormats.set(key, format);
  }
  return format;
}

export function formatNumber(value: number, maxFractionDigits = 1) {
  return numberFormat(maxFractionDigits).format(value);
}

export function formatWeight(value: number) {
  return formatNumber(value, 1);
}

export function formatVolume(kg: number) {
  if (kg >= 1000) return t('units.tonnes', { value: formatNumber(kg / 1000, 1) });
  return t('units.kgValue', { value: formatNumber(kg, 0) });
}

export function formatDuration(ms: number) {
  const totalMinutes = Math.max(0, Math.round(ms / 60000));
  if (totalMinutes < 1) return t('duration.lessThanMinute');
  const hours = Math.floor(totalMinutes / 60);
  const minutes = totalMinutes % 60;
  return hours > 0
    ? t('duration.hoursMinutes', { hours, minutes })
    : t('duration.minutes', { minutes });
}

const dateFormats = new Map<string, Intl.DateTimeFormat>();

function dateFormat(style: string) {
  const locale = getLocale();
  const key = `${locale}:${style}`;
  let format = dateFormats.get(key);
  if (!format) {
    const tag = locale === 'ru' ? 'ru-RU' : 'en-US';
    format = new Intl.DateTimeFormat(
      tag,
      style === 'short'
        ? { day: 'numeric', month: 'short' }
        : style === 'weekday'
          ? { weekday: 'long', day: 'numeric', month: 'long' }
          : style === 'month-year'
            ? { month: 'long', year: 'numeric' }
            : { day: 'numeric', month: 'long' },
    );
    dateFormats.set(key, format);
  }
  return format;
}

export function toDateKey(value: number | Date = Date.now()) {
  const date = new Date(value);
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
}

export function todayKey() {
  return toDateKey(new Date());
}

export function formatTimeValue(value: number | Date) {
  const date = new Date(value);
  return `${String(date.getHours()).padStart(2, '0')}:${String(date.getMinutes()).padStart(2, '0')}`;
}

export function dateKeyToTs(key: string) {
  const [year, month, day] = key.split('-').map(Number);
  if (!year || !month || !day) return Date.now();
  return new Date(year, month - 1, day, 12, 0, 0, 0).getTime();
}

export function workoutTimestamp(workout: { date: string; startTime?: string }) {
  const [year, month, day] = workout.date.split('-').map(Number);
  if (!year || !month || !day) return Date.now();
  const [hours, minutes] = (workout.startTime ?? '12:00').split(':').map(Number);
  return new Date(year, month - 1, day, hours || 0, minutes || 0, 0, 0).getTime();
}

export function workoutTimeLabel(workout: { startTime?: string; endTime?: string }) {
  if (workout.startTime && workout.endTime) return `${workout.startTime}–${workout.endTime}`;
  if (workout.startTime) return workout.startTime;
  if (workout.endTime) return t('date.until', { time: workout.endTime });
  return undefined;
}

export function workoutDurationMs(workout: { startTime?: string; endTime?: string }) {
  if (!workout.startTime || !workout.endTime) return undefined;
  const [startHours, startMinutes] = workout.startTime.split(':').map(Number);
  const [endHours, endMinutes] = workout.endTime.split(':').map(Number);
  const diff = (endHours * 60 + endMinutes - (startHours * 60 + startMinutes)) * 60000;
  return diff > 0 ? diff : undefined;
}

export function startOfWeekKey(date = new Date()) {
  return toDateKey(startOfWeekTs(date));
}

export function formatDate(ts: number, style: 'short' | 'long' | 'weekday' = 'long') {
  const formatted = dateFormat(style).format(new Date(ts));
  return style === 'short' ? formatted.replace(/\.$/, '') : formatted;
}

export function formatMonthYear(ts: number) {
  return capitalize(dateFormat('month-year').format(new Date(ts)));
}

export function isSameDay(a: number, b: number) {
  const da = new Date(a);
  const db = new Date(b);
  return (
    da.getFullYear() === db.getFullYear() &&
    da.getMonth() === db.getMonth() &&
    da.getDate() === db.getDate()
  );
}

export function formatRelativeDay(ts: number) {
  const now = Date.now();
  if (isSameDay(ts, now)) return t('date.today');
  if (isSameDay(ts, now - 86400000)) return t('date.yesterday');
  return formatDate(ts, 'long');
}

export function startOfWeekTs(date = new Date()) {
  const d = new Date(date);
  const day = d.getDay();
  const diff = day === 0 ? 6 : day - 1;
  d.setHours(0, 0, 0, 0);
  d.setDate(d.getDate() - diff);
  return d.getTime();
}
