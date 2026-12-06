import { raw } from "hono/html";
import type { Child } from "hono/jsx";
import { t, type Locale } from "../i18n";

/**
 * The Worker renders a handful of pages without a client bundle. The palette,
 * radii and typography track the SPA (`src/index.css`), including the lime
 * brand block and a system-driven dark theme.
 */
export const appStyles = `
  :root {
    color-scheme: light;
    --radius: 0.75rem;
    --canvas: #f4f6ef;
    --panel: #ffffff;
    --panel-2: #e9ede0;
    --line: #d6dcc9;
    --line-strong: #a8b496;
    --ink: #1a1e16;
    --quiet: #5c6656;
    --brand: #4d7c0f;
    --brand-strong: #42690d;
    --brand-ink: #f4ffe4;
    --brand-block: #c6f24e;
    --brand-block-ink: #11150a;
    --danger: #c0332a;
    --warn: #a16207;
    --shadow: 0 24px 70px -32px rgba(26, 30, 22, 0.35);
  }
  @media (prefers-color-scheme: dark) {
    :root {
      color-scheme: dark;
      --canvas: #0b0c0b;
      --panel: #141614;
      --panel-2: #1b1e1a;
      --line: #262b24;
      --line-strong: #3a4036;
      --ink: #f1f3ee;
      --quiet: #98a194;
      --brand: #c6f24e;
      --brand-strong: #d7ff6b;
      --brand-ink: #11150a;
      --brand-block: #c6f24e;
      --brand-block-ink: #11150a;
      --danger: #ff6f61;
      --warn: #f2c94c;
      --shadow: 0 28px 90px -36px rgba(0, 0, 0, 0.85);
    }
  }
  * { box-sizing: border-box; }
  html { min-height: 100%; }
  body {
    margin: 0;
    min-height: 100dvh;
    background:
      radial-gradient(circle at 8% 0%, color-mix(in srgb, var(--brand) 10%, transparent), transparent 32rem),
      radial-gradient(circle at 100% 20%, color-mix(in srgb, var(--brand-block) 16%, transparent), transparent 28rem),
      var(--canvas);
    color: var(--ink);
    font-family: "Inter Variable", Inter, ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif;
    -webkit-font-smoothing: antialiased;
  }
  ::selection { background: var(--brand); color: var(--brand-ink); }
  a { color: var(--brand); text-decoration: none; }
  a:hover { text-decoration: underline; }
  button, input, select { font: inherit; }
  .app-shell { min-height: 100dvh; display: flex; flex-direction: column; }
  .topbar {
    width: 100%; max-width: 1120px; margin: 0 auto; padding: 20px 24px;
    display: flex; align-items: center; justify-content: space-between; gap: 20px;
  }
  .brand { display: inline-flex; align-items: center; gap: 10px; color: var(--ink); font-weight: 800; letter-spacing: -0.03em; font-size: 19px; }
  .brand:hover { text-decoration: none; opacity: .82; }
  .brand-mark { width: 38px; height: 38px; border-radius: 12px; display: grid; place-items: center; background: var(--brand); color: var(--brand-ink); }
  .brand-mark svg { width: 21px; height: 21px; }
  .brand-dot { color: var(--brand); }
  .lang-switch { display: inline-flex; padding: 3px; border: 1px solid var(--line); border-radius: 999px; background: color-mix(in srgb, var(--panel) 78%, transparent); }
  .lang-switch a { padding: 6px 11px; border-radius: 999px; color: var(--quiet); font-size: 12px; font-weight: 700; letter-spacing: .04em; }
  .lang-switch a:hover { text-decoration: none; color: var(--ink); }
  .lang-switch a[aria-current="true"] { background: var(--ink); color: var(--panel); }
  .auth-main { flex: 1; display: grid; place-items: center; padding: 12px 24px 48px; }
  .auth-card {
    width: min(100%, 920px); display: grid; grid-template-columns: 1.02fr .98fr;
    background: var(--panel); border: 1px solid var(--line); border-radius: 26px;
    overflow: hidden; box-shadow: var(--shadow);
  }
  .auth-hero {
    position: relative; overflow: hidden; padding: 42px; min-height: 520px;
    display: flex; flex-direction: column; justify-content: space-between;
    background: var(--brand-block); color: var(--brand-block-ink);
  }
  .auth-hero::after {
    content: ""; position: absolute; width: 320px; height: 320px; right: -120px; bottom: -120px;
    border: 2px solid currentColor; border-radius: 50%; opacity: .18;
  }
  .auth-hero::before {
    content: ""; position: absolute; width: 170px; height: 170px; right: 30px; bottom: 30px;
    border: 2px solid currentColor; border-radius: 50%; opacity: .12;
  }
  .hero-kicker { font-size: 12px; font-weight: 800; letter-spacing: .16em; text-transform: uppercase; opacity: .7; }
  .hero-title { margin: 16px 0 12px; font-size: clamp(32px, 3.7vw, 46px); line-height: .98; letter-spacing: -.055em; font-weight: 850; overflow-wrap: break-word; }
  .hero-copy { max-width: 300px; margin: 0; font-size: 15px; line-height: 1.55; opacity: .78; }
  .hero-badge { display: inline-flex; align-items: center; gap: 8px; width: fit-content; padding: 8px 12px; border-radius: 999px; background: rgba(17, 21, 10, .1); font-size: 12px; font-weight: 700; }
  .hero-mark { position: relative; z-index: 1; width: 64px; height: 64px; border-radius: 20px; display: grid; place-items: center; background: var(--brand-block-ink); color: var(--brand-block); }
  .hero-mark svg { width: 33px; height: 33px; }
  .auth-panel { padding: 42px; display: flex; flex-direction: column; justify-content: center; }
  .auth-panel.wide { justify-content: flex-start; }
  .eyebrow { margin: 0 0 8px; color: var(--brand); font-size: 12px; font-weight: 800; letter-spacing: .13em; text-transform: uppercase; }
  h1 { margin: 0 0 10px; font-size: clamp(26px, 3vw, 34px); line-height: 1.1; letter-spacing: -.035em; }
  h2 { margin: 0 0 14px; font-size: 18px; letter-spacing: -.015em; }
  h3 { margin: 0 0 8px; font-size: 15px; }
  .lede { margin: 0 0 24px; color: var(--quiet); font-size: 14px; line-height: 1.6; }
  .meta { color: var(--quiet); font-size: 13px; line-height: 1.55; }
  .fineprint { margin: 20px 0 0; padding-top: 18px; border-top: 1px solid var(--line); color: var(--quiet); font-size: 12px; line-height: 1.55; }
  .form-grid { display: grid; gap: 16px; }
  .field { display: grid; gap: 7px; }
  .field label { font-size: 13px; font-weight: 700; }
  .field input, .field select {
    width: 100%; padding: 12px 13px; border: 1px solid var(--line); border-radius: 12px;
    background: color-mix(in srgb, var(--canvas) 55%, var(--panel)); color: var(--ink);
    outline: none; transition: border-color .15s, box-shadow .15s;
  }
  .field input:focus, .field select:focus { border-color: var(--brand); box-shadow: 0 0 0 3px color-mix(in srgb, var(--brand) 18%, transparent); }
  .field .hint { color: var(--quiet); font-size: 12px; }
  .check-field { display: flex; align-items: flex-start; gap: 9px; font-size: 13px; line-height: 1.5; }
  .check-field input { margin: 3px 0 0; flex: none; }
  .danger-block { margin-top: 8px; padding-top: 8px; border-top: 1px dashed color-mix(in srgb, var(--danger) 30%, transparent); }
  .danger-block summary { list-style: none; cursor: pointer; }
  .danger-block summary::-webkit-details-marker { display: none; }
  .danger-form { margin-top: 10px; max-width: 340px; }
  .danger-form .button { width: auto; }
  .danger-form .meta { margin: 0; font-size: 12px; }
  .button {
    display: inline-flex; align-items: center; justify-content: center; gap: 8px;
    width: 100%; min-height: 46px; padding: 11px 16px; border: 1px solid transparent;
    border-radius: 12px; background: var(--brand); color: var(--brand-ink);
    font-weight: 750; cursor: pointer; transition: filter .15s, transform .1s;
  }
  .button:hover { filter: brightness(1.04); }
  .button:active { transform: translateY(1px); }
  .button.secondary { background: transparent; color: var(--ink); border-color: var(--line); }
  .button.danger { background: color-mix(in srgb, var(--danger) 15%, transparent); color: var(--danger); border-color: color-mix(in srgb, var(--danger) 30%, transparent); }
  .button.small { width: auto; min-height: 34px; padding: 6px 11px; border-radius: 9px; font-size: 12px; }
  .button-row { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
  .link-row { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 12px; margin-top: 20px; font-size: 13px; }
  .error, .notice, .success {
    padding: 12px 14px; border-radius: 12px; margin: 0 0 18px; font-size: 13px; line-height: 1.5;
  }
  .error { background: color-mix(in srgb, var(--danger) 12%, transparent); color: var(--danger); }
  .notice { background: color-mix(in srgb, var(--warn) 14%, transparent); color: var(--warn); }
  .success { background: color-mix(in srgb, var(--brand) 13%, transparent); color: var(--brand-strong); }
  .hp { position: absolute; left: -9999px; width: 1px; height: 1px; overflow: hidden; }
  .scopes { display: grid; gap: 8px; margin: 0 0 22px; padding: 0; list-style: none; }
  .scopes li { padding: 11px 12px; border: 1px solid var(--line); border-radius: 11px; font-size: 13px; }
  .scopes code { color: var(--quiet); font-size: 11px; }
  .scope-pair { display: flex; justify-content: space-between; gap: 12px; }
  .footer { padding: 22px 24px 28px; text-align: center; color: var(--quiet); font-size: 12px; }
  .admin-shell { min-height: 100dvh; display: flex; flex-direction: column; }
  .admin-topbar { border-bottom: 1px solid var(--line); background: color-mix(in srgb, var(--canvas) 86%, transparent); backdrop-filter: blur(10px); }
  .admin-topbar-inner { max-width: 1180px; margin: 0 auto; padding: 14px 24px; display: flex; align-items: center; gap: 22px; flex-wrap: wrap; }
  .admin-nav { display: flex; flex-wrap: wrap; align-items: center; gap: 4px; }
  .admin-nav a { padding: 8px 11px; border-radius: 9px; color: var(--quiet); font-size: 13px; font-weight: 650; }
  .admin-nav a:hover { background: color-mix(in srgb, var(--ink) 5%, transparent); color: var(--ink); text-decoration: none; }
  .admin-nav a[aria-current="page"] { background: color-mix(in srgb, var(--brand) 14%, transparent); color: var(--brand); }
  .admin-account { margin-left: auto; display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
  .admin-account form { margin: 0; }
  .admin-main { width: 100%; max-width: 1180px; margin: 0 auto; padding: 28px 24px 56px; flex: 1; }
  .page-title { margin: 0 0 6px; font-size: clamp(27px, 3vw, 36px); letter-spacing: -.035em; }
  .page-subtitle { margin: 0 0 24px; color: var(--quiet); font-size: 14px; }
  .stat-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(145px, 1fr)); gap: 12px; margin-bottom: 24px; }
  .stat { padding: 18px; border: 1px solid var(--line); border-radius: 16px; background: var(--panel); }
  .stat-label { color: var(--quiet); font-size: 12px; font-weight: 650; }
  .stat-value { margin-top: 6px; font-size: 28px; font-weight: 800; letter-spacing: -.04em; font-variant-numeric: tabular-nums; }
  .stat-value.accent { color: var(--brand); }
  .card { background: var(--panel); border: 1px solid var(--line); border-radius: 18px; padding: 20px; margin-bottom: 20px; box-shadow: 0 12px 34px -30px rgba(0, 0, 0, .5); }
  .card-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; margin-bottom: 16px; }
  .card-head p { margin: 4px 0 0; }
  .filter-form { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; align-items: end; margin-bottom: 18px; }
  .filter-form .button { width: auto; min-width: 110px; }
  .table-box { overflow-x: auto; border: 1px solid var(--line); border-radius: 14px; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th, td { padding: 12px 13px; text-align: left; vertical-align: top; border-bottom: 1px solid var(--line); }
  th { background: color-mix(in srgb, var(--panel-2) 60%, transparent); color: var(--quiet); font-size: 11px; font-weight: 800; letter-spacing: .07em; text-transform: uppercase; white-space: nowrap; }
  tr:last-child td { border-bottom: 0; }
  td .sub { margin-top: 3px; color: var(--quiet); font-size: 11px; }
  .num { font-variant-numeric: tabular-nums; white-space: nowrap; }
  .badge { display: inline-flex; align-items: center; padding: 4px 8px; border-radius: 999px; background: var(--panel-2); color: var(--quiet); font-size: 11px; font-weight: 750; white-space: nowrap; }
  .badge.pending { background: color-mix(in srgb, var(--warn) 16%, transparent); color: var(--warn); }
  .badge.approved { background: color-mix(in srgb, var(--brand) 15%, transparent); color: var(--brand-strong); }
  .badge.admin { background: var(--brand-block); color: var(--brand-block-ink); }
  .badge.rejected, .badge.banned, .badge.deleted { background: color-mix(in srgb, var(--danger) 14%, transparent); color: var(--danger); }
  .inline-form { display: inline-flex; gap: 6px; align-items: center; margin: 2px 4px 2px 0; flex-wrap: wrap; }
  .inline-form input { width: 130px; padding: 6px 8px; border: 1px solid var(--line); border-radius: 8px; background: transparent; color: var(--ink); font-size: 12px; }
  .inline-form select { padding: 6px 8px; border: 1px solid var(--line); border-radius: 8px; background: var(--panel); color: var(--ink); font-size: 12px; }
  .empty { padding: 26px; text-align: center; color: var(--quiet); font-size: 14px; }
  .stack { display: grid; gap: 12px; }
  .split { display: grid; grid-template-columns: minmax(0, 1.6fr) minmax(260px, .8fr); gap: 20px; align-items: start; }
  .kv { display: grid; grid-template-columns: 130px minmax(0, 1fr); gap: 8px 14px; font-size: 13px; }
  .kv dt { color: var(--quiet); }
  .kv dd { margin: 0; overflow-wrap: anywhere; }
  .exercise-block { padding: 16px; border: 1px solid var(--line); border-radius: 14px; margin-bottom: 12px; }
  .exercise-head { display: flex; justify-content: space-between; gap: 12px; margin-bottom: 10px; flex-wrap: wrap; }
  .set-list { display: grid; gap: 6px; }
  .set-row { display: grid; grid-template-columns: 34px 1fr 1fr auto; gap: 10px; padding: 7px 9px; border-radius: 8px; background: color-mix(in srgb, var(--panel-2) 45%, transparent); font-size: 12px; align-items: center; }
  .set-row.deleted { opacity: .55; text-decoration: line-through; }
  .audit-list { display: grid; gap: 0; }
  .audit-row { display: grid; grid-template-columns: minmax(140px, .8fr) minmax(160px, 1fr) minmax(180px, 1.4fr) auto; gap: 12px; padding: 11px 0; border-bottom: 1px solid var(--line); font-size: 12px; align-items: center; }
  .audit-row:last-child { border-bottom: 0; }
  code { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: .92em; }
  .pagination { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-top: 14px; color: var(--quiet); font-size: 12px; }
  .pagination .button { width: auto; }
  .nowrap { white-space: nowrap; }
  .muted { color: var(--quiet); }
  .danger-text { color: var(--danger); }
  .admin-footer { padding: 18px 24px 28px; color: var(--quiet); font-size: 12px; text-align: center; }
  @media (max-width: 760px) {
    .topbar, .auth-main, .admin-main, .admin-topbar-inner { padding-left: 16px; padding-right: 16px; }
    .auth-card { grid-template-columns: 1fr; border-radius: 20px; }
    .auth-hero { min-height: 210px; padding: 26px; }
    .hero-title { font-size: 36px; }
    .hero-copy { display: none; }
    .hero-mark { display: none; }
    .auth-panel { padding: 26px; }
    .split { grid-template-columns: 1fr; }
    .admin-account { width: 100%; margin-left: 0; justify-content: space-between; }
    .audit-row { grid-template-columns: 1fr; gap: 3px; }
    .kv { grid-template-columns: 1fr; gap: 2px; }
    .kv dt { margin-top: 6px; }
  }
`;

const brandIcon = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6.5 6.5v11M17.5 6.5v11M3.5 9v6M20.5 9v6M6.5 12h11"/></svg>`;

export function localeHref(path: string, locale: Locale) {
  try {
    const url = new URL(path || "/", "https://gymlog.invalid");
    url.searchParams.set("lang", locale);
    return `${url.pathname}${url.search}${url.hash}`;
  } catch {
    return `/?lang=${locale}`;
  }
}

export function Brand() {
  return (
    <a class="brand" href="/">
      <span class="brand-mark">{raw(brandIcon)}</span>
      <span>
        gymlog<span class="brand-dot">.</span>
      </span>
    </a>
  );
}

function LocaleSwitch(props: {
  locale: Locale;
  currentPath?: string;
  hrefs?: { en: string; ru: string };
}) {
  const path = props.currentPath ?? "/";
  return (
    <nav class="lang-switch" aria-label={t(props.locale, "language.label")}>
      <a
        href={props.hrefs?.en ?? localeHref(path, "en")}
        aria-current={props.locale === "en" ? "true" : undefined}
        lang="en"
      >
        EN
      </a>
      <a
        href={props.hrefs?.ru ?? localeHref(path, "ru")}
        aria-current={props.locale === "ru" ? "true" : undefined}
        lang="ru"
      >
        RU
      </a>
    </nav>
  );
}

export function Layout(props: {
  title: string;
  children: Child;
  locale: Locale;
  currentPath?: string;
  localeHrefs?: { en: string; ru: string };
  noindex?: boolean;
}) {
  return (
    <>
      {raw("<!doctype html>")}
      <html lang={props.locale}>
        <head>
          <meta charset="utf-8" />
          <meta name="viewport" content="width=device-width, initial-scale=1" />
          <meta name="color-scheme" content="light dark" />
          {props.noindex ? <meta name="robots" content={t(props.locale, "admin.robots")} /> : null}
          <title>{props.title} · Gymlog</title>
          <style>{raw(appStyles)}</style>
        </head>
        <body>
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
                <div class="auth-hero">
                  <div>
                    <p class="hero-kicker">{t(props.locale, "hero.kicker")}</p>
                    <h2 class="hero-title">
                      {t(props.locale, "hero.line1")}
                      <br />
                      {t(props.locale, "hero.line2")}
                      <br />
                      {t(props.locale, "hero.line3")}
                    </h2>
                    <p class="hero-copy">{t(props.locale, "hero.description")}</p>
                  </div>
                  <div class="hero-badge">
                    <span class="hero-mark">{raw(brandIcon)}</span>
                    <span>{t(props.locale, "hero.sync")}</span>
                  </div>
                </div>
                <div class="auth-panel">{props.children}</div>
              </section>
            </main>
            <footer class="footer">{t(props.locale, "footer.tagline")}</footer>
          </div>
        </body>
      </html>
    </>
  );
}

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
  return (
    <>
      {raw("<!doctype html>")}
      <html lang={props.locale}>
        <head>
          <meta charset="utf-8" />
          <meta name="viewport" content="width=device-width, initial-scale=1" />
          <meta name="color-scheme" content="light dark" />
          <meta name="robots" content={t(props.locale, "admin.robots")} />
          <title>{props.title} · Gymlog</title>
          <style>{raw(appStyles)}</style>
        </head>
        <body>
          <div class="admin-shell">
            <header class="admin-topbar">
              <div class="admin-topbar-inner">
                <Brand />
                <nav class="admin-nav" aria-label={t(props.locale, "account.title")}>
                  <a href="/account" aria-current="page">
                    {t(props.locale, "account.nav.account")}
                  </a>
                  {props.isAdmin ? (
                    <a href="/admin/panel">{t(props.locale, "admin.title")}</a>
                  ) : null}
                  {props.homeUrl ? (
                    <a href={props.homeUrl}>{t(props.locale, "common.openApp")}</a>
                  ) : null}
                </nav>
                <div class="admin-account">
                  <span class="meta">{props.email}</span>
                  <LocaleSwitch locale={props.locale} currentPath={props.currentPath} />
                  <form method="post" action="/sign-out">
                    <input type="hidden" name="csrf" value={props.csrf} />
                    <input type="hidden" name="lang" value={props.locale} />
                    <button class="button secondary small" type="submit">
                      {t(props.locale, "common.signOut")}
                    </button>
                  </form>
                </div>
              </div>
            </header>
            <main class="admin-main">{props.children}</main>
            <footer class="admin-footer">Gymlog · {t(props.locale, "account.title")}</footer>
          </div>
        </body>
      </html>
    </>
  );
}

export function AdminLayout(props: {
  title: string;
  children: Child;
  locale: Locale;
  currentPath?: string;
  email: string;
  csrf: string;
}) {
  const current = props.currentPath ?? "/admin/panel";
  const pathOnly = current.split("?")[0] ?? current;
  const nav = [
    { href: "/admin/panel", label: "admin.nav.dashboard" as const, match: "/admin/panel" },
    { href: "/admin/panel/users", label: "admin.nav.users" as const, match: "/admin/panel/users" },
    {
      href: "/admin/panel/workouts",
      label: "admin.nav.workouts" as const,
      match: "/admin/panel/workouts",
    },
    { href: "/admin/panel/audit", label: "admin.nav.audit" as const, match: "/admin/panel/audit" },
    { href: "/account", label: "admin.nav.account" as const, match: "/account" },
  ];
  return (
    <>
      {raw("<!doctype html>")}
      <html lang={props.locale}>
        <head>
          <meta charset="utf-8" />
          <meta name="viewport" content="width=device-width, initial-scale=1" />
          <meta name="color-scheme" content="light dark" />
          <meta name="robots" content={t(props.locale, "admin.robots")} />
          <title>{props.title} · Gymlog</title>
          <style>{raw(appStyles)}</style>
        </head>
        <body>
          <div class="admin-shell">
            <header class="admin-topbar">
              <div class="admin-topbar-inner">
                <Brand />
                <nav class="admin-nav" aria-label={t(props.locale, "admin.title")}>
                  {nav.map((item) => (
                    <a
                      href={item.href}
                      aria-current={
                        (item.match === "/admin/panel"
                          ? pathOnly === item.match
                          : pathOnly === item.match || pathOnly.startsWith(`${item.match}/`))
                          ? "page"
                          : undefined
                      }
                    >
                      {t(props.locale, item.label)}
                    </a>
                  ))}
                </nav>
                <div class="admin-account">
                  <span class="meta">{props.email}</span>
                  <LocaleSwitch locale={props.locale} currentPath={props.currentPath} />
                  <form method="post" action="/sign-out">
                    <input type="hidden" name="csrf" value={props.csrf} />
                    <input type="hidden" name="lang" value={props.locale} />
                    <button class="button secondary small" type="submit">
                      {t(props.locale, "common.signOut")}
                    </button>
                  </form>
                </div>
              </div>
            </header>
            <main class="admin-main">{props.children}</main>
            <footer class="admin-footer">Gymlog · {t(props.locale, "admin.title")}</footer>
          </div>
        </body>
      </html>
    </>
  );
}
