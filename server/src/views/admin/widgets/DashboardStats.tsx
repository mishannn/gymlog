import { t, type Locale } from "../../../i18n";
import { StatCard, StatGrid, type StatTone } from "../../components/StatCard";
import type { AdminStats } from "../types";

export function DashboardStats(props: { locale: Locale; stats: AdminStats }) {
  const items: Array<{ label: string; value: number; tone?: StatTone }> = [
    { label: t(props.locale, "admin.dashboard.users"), value: props.stats.users },
    {
      label: t(props.locale, "admin.dashboard.pending"),
      value: props.stats.pending,
      tone: "warn",
    },
    {
      label: t(props.locale, "admin.dashboard.active"),
      value: props.stats.active,
      tone: "brand",
    },
    { label: t(props.locale, "admin.dashboard.admins"), value: props.stats.admins },
    {
      label: t(props.locale, "admin.dashboard.banned"),
      value: props.stats.banned,
      tone: "danger",
    },
    { label: t(props.locale, "admin.dashboard.workouts"), value: props.stats.workouts },
    {
      label: t(props.locale, "admin.dashboard.deletedWorkouts"),
      value: props.stats.deletedWorkouts,
      tone: "danger",
    },
  ];
  return (
    <StatGrid>
      {items.map((item) => (
        <StatCard label={item.label} value={item.value} tone={item.tone} />
      ))}
    </StatGrid>
  );
}
