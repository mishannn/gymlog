import { clsx, type ClassValue } from 'clsx';
import { twMerge } from 'tailwind-merge';

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function capitalize(value: string) {
  return value.charAt(0).toUpperCase() + value.slice(1);
}

export function capitalizeWords(value: string) {
  return value.replace(/(^|[\s-])([a-zа-яё])/gi, (_match, sep: string, ch: string) => sep + ch.toUpperCase());
}

export function plural(count: number, forms: [string, string, string]) {
  const n10 = count % 10;
  const n100 = count % 100;
  if (n10 === 1 && n100 !== 11) return forms[0];
  if (n10 >= 2 && n10 <= 4 && (n100 < 10 || n100 >= 20)) return forms[1];
  return forms[2];
}

const numberFmt = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 1 });

export function formatNumber(value: number, maxFractionDigits = 1) {
  return new Intl.NumberFormat('ru-RU', { maximumFractionDigits: maxFractionDigits }).format(value);
}

export function formatWeight(value: number) {
  return numberFmt.format(value);
}

export function formatVolume(kg: number) {
  if (kg >= 1000) return `${formatNumber(kg / 1000, 1)} т`;
  return `${formatNumber(kg, 0)} кг`;
}

export function formatDuration(ms: number) {
  const totalMinutes = Math.max(0, Math.round(ms / 60000));
  if (totalMinutes < 1) return 'меньше минуты';
  const hours = Math.floor(totalMinutes / 60);
  const minutes = totalMinutes % 60;
  return hours > 0 ? `${hours} ч ${minutes} мин` : `${minutes} мин`;
}

const dayMonthFmt = new Intl.DateTimeFormat('ru-RU', { day: 'numeric', month: 'short' });
const dayMonthLongFmt = new Intl.DateTimeFormat('ru-RU', { day: 'numeric', month: 'long' });
const weekdayFmt = new Intl.DateTimeFormat('ru-RU', { weekday: 'long', day: 'numeric', month: 'long' });
const monthYearFmt = new Intl.DateTimeFormat('ru-RU', { month: 'long', year: 'numeric' });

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
  if (workout.endTime) return `до ${workout.endTime}`;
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
  if (style === 'short') return dayMonthFmt.format(new Date(ts)).replace('.', '');
  if (style === 'weekday') return weekdayFmt.format(new Date(ts));
  return dayMonthLongFmt.format(new Date(ts));
}

export function formatMonthYear(ts: number) {
  return capitalize(monthYearFmt.format(new Date(ts)));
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
  if (isSameDay(ts, now)) return 'Сегодня';
  if (isSameDay(ts, now - 86400000)) return 'Вчера';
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
