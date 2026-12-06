import { scopeLabel, t, type Locale } from "../i18n";
import { Layout, localeHref } from "./layout";

function withParams(path: string, params: Record<string, string | undefined>) {
  const url = new URL(path, "https://gymlog.invalid");
  for (const [key, value] of Object.entries(params)) {
    if (value) url.searchParams.set(key, value);
  }
  return `${url.pathname}${url.search}`;
}

function registerHref(props: {
  oauthQuery?: string;
  next?: string;
  locale: Locale;
}) {
  return withParams("/register", {
    oauth_query: props.oauthQuery,
    next: props.next,
    lang: props.locale,
  });
}

function signInHref(props: {
  oauthQuery?: string;
  next?: string;
  locale: Locale;
}) {
  return withParams("/sign-in", {
    oauth_query: props.oauthQuery,
    next: props.next,
    lang: props.locale,
  });
}

export function HomePage(props: { locale: Locale; currentPath?: string; homeUrl?: string }) {
  return (
    <Layout title="Gymlog API" locale={props.locale} currentPath={props.currentPath}>
      <p class="eyebrow">Gymlog API</p>
      <h1>{t(props.locale, "home.description")}</h1>
      <p class="lede">
        MCP: <code>/mcp</code> · Sync: <code>/api/sync</code> · Auth: <code>/api/auth</code>
      </p>
      <div class="button-row">
        {props.homeUrl ? (
          <a class="button" href={props.homeUrl}>
            {t(props.locale, "common.openApp")}
          </a>
        ) : null}
        <a class={props.homeUrl ? "button secondary" : "button"} href="/sign-in">
          {t(props.locale, "signIn.submit")}
        </a>
        <a class="button secondary" href="/health">
          /health
        </a>
      </div>
    </Layout>
  );
}

export function SignInPage(props: {
  oauthQuery?: string;
  next?: string;
  error?: string;
  deleted?: boolean;
  csrf: string;
  locale: Locale;
  currentPath?: string;
  homeUrl?: string;
}) {
  return (
    <Layout
      title={t(props.locale, "signIn.title")}
      locale={props.locale}
      currentPath={props.currentPath}
    >
      <p class="eyebrow">Gymlog</p>
      <h1>{t(props.locale, "signIn.heading")}</h1>
      <p class="lede">{t(props.locale, "signIn.description")}</p>
      {props.deleted ? <div class="success">{t(props.locale, "signIn.deleted")}</div> : null}
      {props.error ? <div class="error">{props.error}</div> : null}
      <form class="form-grid" method="post" action="/sign-in">
        <input type="hidden" name="csrf" value={props.csrf} />
        <input type="hidden" name="oauth_query" value={props.oauthQuery ?? ""} />
        <input type="hidden" name="next" value={props.next ?? ""} />
        <input type="hidden" name="lang" value={props.locale} />
        <div class="field">
          <label for="email">{t(props.locale, "signIn.email")}</label>
          <input
            id="email"
            name="email"
            type="email"
            autocomplete="username"
            inputmode="email"
            required
          />
        </div>
        <div class="field">
          <label for="password">{t(props.locale, "signIn.password")}</label>
          <input
            id="password"
            name="password"
            type="password"
            autocomplete="current-password"
            required
          />
        </div>
        <button class="button" type="submit">
          {t(props.locale, "signIn.submit")}
        </button>
      </form>
      <div class="link-row">
        <a href={registerHref(props)}>{t(props.locale, "signIn.createAccount")}</a>
        {props.homeUrl ? (
          <a href={props.homeUrl}>{t(props.locale, "common.openApp")}</a>
        ) : null}
        <a href={localeHref(props.currentPath ?? "/", props.locale === "ru" ? "en" : "ru")}>
          {props.locale === "ru" ? "English" : "Русский"}
        </a>
      </div>
      <p class="fineprint">
        {t(props.locale, "signIn.pendingNotice")} {t(props.locale, "signIn.mcpHint")}
      </p>
    </Layout>
  );
}

export function RegisterPage(props: {
  oauthQuery?: string;
  next?: string;
  error?: string;
  email?: string;
  name?: string;
  csrf: string;
  locale: Locale;
  currentPath?: string;
  homeUrl?: string;
}) {
  return (
    <Layout
      title={t(props.locale, "register.title")}
      locale={props.locale}
      currentPath={props.currentPath}
    >
      <p class="eyebrow">Gymlog</p>
      <h1>{t(props.locale, "register.heading")}</h1>
      <p class="lede">{t(props.locale, "register.description")}</p>
      {props.error ? <div class="error">{props.error}</div> : null}
      <form class="form-grid" method="post" action="/register">
        <input type="hidden" name="csrf" value={props.csrf} />
        <input type="hidden" name="oauth_query" value={props.oauthQuery ?? ""} />
        <input type="hidden" name="next" value={props.next ?? ""} />
        <input type="hidden" name="lang" value={props.locale} />
        <div class="hp" aria-hidden="true">
          <label for="website">Website</label>
          <input id="website" name="website" type="text" tabindex={-1} autocomplete="off" />
        </div>
        <div class="field">
          <label for="name">{t(props.locale, "register.name")}</label>
          <input
            id="name"
            name="name"
            type="text"
            autocomplete="name"
            maxlength={100}
            value={props.name ?? ""}
            required
          />
        </div>
        <div class="field">
          <label for="email">{t(props.locale, "register.email")}</label>
          <input
            id="email"
            name="email"
            type="email"
            autocomplete="username"
            inputmode="email"
            value={props.email ?? ""}
            required
          />
        </div>
        <div class="field">
          <label for="password">{t(props.locale, "register.password")}</label>
          <input
            id="password"
            name="password"
            type="password"
            autocomplete="new-password"
            minlength={8}
            maxlength={200}
            required
          />
          <span class="hint">{t(props.locale, "register.passwordTooShort")}</span>
        </div>
        <div class="field">
          <label for="password_confirm">{t(props.locale, "register.passwordConfirm")}</label>
          <input
            id="password_confirm"
            name="password_confirm"
            type="password"
            autocomplete="new-password"
            minlength={8}
            maxlength={200}
            required
          />
        </div>
        <button class="button" type="submit">
          {t(props.locale, "register.submit")}
        </button>
      </form>
      <div class="link-row">
        <a href={signInHref(props)}>{t(props.locale, "register.haveAccount")}</a>
        {props.homeUrl ? (
          <a href={props.homeUrl}>{t(props.locale, "common.openApp")}</a>
        ) : null}
        <a href={localeHref(props.currentPath ?? "/register", props.locale === "ru" ? "en" : "ru")}>
          {props.locale === "ru" ? "English" : "Русский"}
        </a>
      </div>
      <p class="fineprint">{t(props.locale, "register.approvalNote")}</p>
    </Layout>
  );
}

export function RegisterSuccessPage(props: {
  oauthQuery?: string;
  next?: string;
  locale: Locale;
  currentPath?: string;
}) {
  return (
    <Layout
      title={t(props.locale, "register.successTitle")}
      locale={props.locale}
      currentPath={props.currentPath}
    >
      <p class="eyebrow">Gymlog</p>
      <h1>{t(props.locale, "register.successTitle")}</h1>
      <p class="success">{t(props.locale, "register.successMessage")}</p>
      <p class="lede">{t(props.locale, "register.approvalNote")}</p>
      <a class="button" href={signInHref(props)}>
        {t(props.locale, "register.successSignIn")}
      </a>
      <div class="link-row">
        <a href="/">{t(props.locale, "message.home")}</a>
      </div>
    </Layout>
  );
}

export function ConsentPage(props: {
  clientName: string;
  clientId: string;
  email: string;
  scopes: string[];
  oauthQuery: string;
  csrf: string;
  error?: string;
  locale: Locale;
  currentPath?: string;
  localeHrefs?: { en: string; ru: string };
}) {
  return (
    <Layout
      title={t(props.locale, "consent.title")}
      locale={props.locale}
      currentPath={props.currentPath}
      localeHrefs={props.localeHrefs}
    >
      <p class="eyebrow">Gymlog OAuth</p>
      <h1>{t(props.locale, "consent.heading")}</h1>
      <p class="lede">{t(props.locale, "consent.request", { client: props.clientName })}</p>
      {props.error ? <div class="error">{props.error}</div> : null}
      <p class="meta">{t(props.locale, "consent.user", { email: props.email })}</p>
      <p class="meta" style="margin-bottom:18px">
        {t(props.locale, "consent.clientId", { id: props.clientId })}
      </p>
      <ul class="scopes">
        {props.scopes.map((scope) => (
          <li>
            <span class="scope-pair">
              <span>{scopeLabel(props.locale, scope)}</span>
              <code>{scope}</code>
            </span>
          </li>
        ))}
      </ul>
      <form method="post" action="/consent">
        <input type="hidden" name="csrf" value={props.csrf} />
        <input type="hidden" name="oauth_query" value={props.oauthQuery} />
        <input type="hidden" name="lang" value={props.locale} />
        <div class="button-row">
          <button type="submit" name="decision" value="allow" class="button">
            {t(props.locale, "consent.allow")}
          </button>
          <button type="submit" name="decision" value="deny" class="button secondary">
            {t(props.locale, "consent.deny")}
          </button>
        </div>
      </form>
    </Layout>
  );
}

export function MessagePage(props: {
  title: string;
  message: string;
  locale: Locale;
  currentPath?: string;
  noindex?: boolean;
}) {
  return (
    <Layout
      title={props.title}
      locale={props.locale}
      currentPath={props.currentPath}
      noindex={props.noindex}
    >
      <p class="eyebrow">Gymlog</p>
      <h1>{props.title}</h1>
      <p class="lede">{props.message}</p>
      <a class="button" href="/">
        {t(props.locale, "message.home")}
      </a>
    </Layout>
  );
}
