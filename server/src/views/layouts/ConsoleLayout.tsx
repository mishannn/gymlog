import type { Child } from "hono/jsx";
import type { Locale } from "../../i18n";
import { Brand } from "../components/Brand";
import { LocaleSwitch } from "../components/LocaleSwitch";
import { SignOutForm } from "../components/SignOutForm";
import { appStyles } from "../styles/app-styles";
import { consoleStyles } from "../styles/console-styles";
import { DocumentLayout } from "./DocumentLayout";

export interface ConsoleNavItem {
  href: string;
  label: string;
  exact?: boolean;
}

/**
 * Shared chrome for the signed-in console pages (`/account`, `/admin/panel`).
 * The admin and account layouts only decide which navigation items to pass.
 */
export function ConsoleLayout(props: {
  title: string;
  children: Child;
  locale: Locale;
  currentPath?: string;
  email: string;
  csrf: string;
  navLabel: string;
  nav: ConsoleNavItem[];
  footer: string;
}) {
  const current = props.currentPath ?? "/";
  const pathOnly = current.split("?")[0] ?? current;
  const isCurrent = (item: ConsoleNavItem) => {
    if (/^https?:/i.test(item.href)) return false;
    return item.exact
      ? pathOnly === item.href
      : pathOnly === item.href || pathOnly.startsWith(`${item.href}/`);
  };

  return (
    <DocumentLayout
      title={props.title}
      locale={props.locale}
      styles={`${appStyles}\n${consoleStyles}`}
      noindex
    >
      <div class="admin-shell">
        <header class="admin-topbar">
          <div class="admin-topbar-inner">
            <Brand />
            <nav class="admin-nav" aria-label={props.navLabel}>
              {props.nav.map((item) => (
                <a href={item.href} aria-current={isCurrent(item) ? "page" : undefined}>
                  {item.label}
                </a>
              ))}
            </nav>
            <div class="admin-account">
              <span class="meta">{props.email}</span>
              <LocaleSwitch locale={props.locale} currentPath={props.currentPath} />
              <SignOutForm locale={props.locale} csrf={props.csrf} />
            </div>
          </div>
        </header>
        <main class="admin-main">{props.children}</main>
        <footer class="admin-footer">{props.footer}</footer>
      </div>
    </DocumentLayout>
  );
}
