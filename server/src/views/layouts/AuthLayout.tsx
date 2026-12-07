import type { Child } from "hono/jsx";
import { t, type Locale } from "../../i18n";
import { Brand } from "../components/Brand";
import { LocaleSwitch } from "../components/LocaleSwitch";
import { appStyles } from "../styles/app-styles";
import { AuthHero } from "../auth/widgets/AuthHero";
import { DocumentLayout } from "./DocumentLayout";

export function AuthLayout(props: {
  title: string;
  children: Child;
  locale: Locale;
  currentPath?: string;
  localeHrefs?: { en: string; ru: string };
  noindex?: boolean;
}) {
  return (
    <DocumentLayout
      title={props.title}
      locale={props.locale}
      styles={appStyles}
      noindex={props.noindex}
    >
      <div class="app-shell">
        <header class="topbar">
          <Brand />
          <LocaleSwitch
            locale={props.locale}
            currentPath={props.currentPath}
            hrefs={props.localeHrefs}
          />
        </header>
        <main class="auth-main">
          <section class="auth-card">
            <AuthHero locale={props.locale} />
            <div class="auth-panel">{props.children}</div>
          </section>
        </main>
        <footer class="footer">{t(props.locale, "footer.tagline")}</footer>
      </div>
    </DocumentLayout>
  );
}
