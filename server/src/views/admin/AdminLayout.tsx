import type { Child } from "hono/jsx";
import { t, type Locale } from "../../i18n";
import { ConsoleLayout, type ConsoleNavItem } from "../layouts/ConsoleLayout";

type AdminNavLabel =
  | "admin.nav.dashboard"
  | "admin.nav.users"
  | "admin.nav.workouts"
  | "admin.nav.audit"
  | "admin.nav.account";

const nav: Array<{ href: string; label: AdminNavLabel; exact?: boolean }> = [
  { href: "/admin/panel", label: "admin.nav.dashboard", exact: true },
  { href: "/admin/panel/users", label: "admin.nav.users" },
  { href: "/admin/panel/workouts", label: "admin.nav.workouts" },
  { href: "/admin/panel/audit", label: "admin.nav.audit" },
  { href: "/account", label: "admin.nav.account", exact: true },
];

export function AdminLayout(props: {
  title: string;
  children: Child;
  locale: Locale;
  currentPath?: string;
  email: string;
  csrf: string;
}) {
  const items: ConsoleNavItem[] = nav.map((item) => ({
    href: item.href,
    label: t(props.locale, item.label),
    exact: item.exact,
  }));
  return (
    <ConsoleLayout
      title={props.title}
      locale={props.locale}
      currentPath={props.currentPath}
      email={props.email}
      csrf={props.csrf}
      navLabel={t(props.locale, "admin.title")}
      nav={items}
      footer={`Gymlog · ${t(props.locale, "admin.title")}`}
    >
      {props.children}
    </ConsoleLayout>
  );
}
