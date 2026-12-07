import type { Child } from "hono/jsx";
import { t, type Locale } from "../../i18n";
import {
  ConsoleLayout,
  type ConsoleNavItem,
} from "../layouts/ConsoleLayout";

export function AccountLayout(props: {
  title: string;
  children: Child;
  locale: Locale;
  currentPath?: string;
  email: string;
  csrf: string;
  homeUrl?: string;
  isAdmin?: boolean;
}) {
  const nav: ConsoleNavItem[] = [
    { href: "/account", label: t(props.locale, "account.nav.account"), exact: true },
  ];
  if (props.isAdmin) {
    nav.push({ href: "/admin/panel", label: t(props.locale, "admin.title") });
  }
  if (props.homeUrl) {
    nav.push({ href: props.homeUrl, label: t(props.locale, "common.openApp") });
  }
  return (
    <ConsoleLayout
      title={props.title}
      locale={props.locale}
      currentPath={props.currentPath}
      email={props.email}
      csrf={props.csrf}
      navLabel={t(props.locale, "account.title")}
      nav={nav}
      footer={`Gymlog · ${t(props.locale, "account.title")}`}
    >
      {props.children}
    </ConsoleLayout>
  );
}
