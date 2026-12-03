import { scopeLabel, t, type Locale } from "../i18n";
import { Layout } from "./layout";

export function HomePage(props: { locale: Locale }) {
  return (
    <Layout title="Gymlog API" locale={props.locale}>
      <h1>Gymlog API</h1>
      <p>{t(props.locale, "home.description")}</p>
      <ul>
        <li>
          MCP: <code>/mcp</code>
        </li>
        <li>
          Sync: <code>/api/sync</code>
        </li>
        <li>
          Auth: <code>/api/auth</code>
        </li>
      </ul>
      <p class="meta">
        <a href="/health">/health</a>
      </p>
    </Layout>
  );
}

export function SignInPage(props: {
  oauthQuery?: string;
  error?: string;
  csrf: string;
  locale: Locale;
}) {
  return (
    <Layout title={t(props.locale, "signIn.title")} locale={props.locale}>
      <h1>{t(props.locale, "signIn.heading")}</h1>
      <p>{t(props.locale, "signIn.description")}</p>
      {props.error ? <div class="error">{props.error}</div> : null}
      <form method="post" action="/sign-in">
        <input type="hidden" name="csrf" value={props.csrf} />
        <input type="hidden" name="oauth_query" value={props.oauthQuery ?? ""} />
        <label for="email">{t(props.locale, "signIn.email")}</label>
        <input id="email" name="email" type="email" autocomplete="username" required />
        <label for="password">{t(props.locale, "signIn.password")}</label>
        <input id="password" name="password" type="password" autocomplete="current-password" required />
        <button type="submit">{t(props.locale, "signIn.submit")}</button>
      </form>
      <p class="meta" style="margin-top:16px">
        {t(props.locale, "signIn.mcpHint")}
      </p>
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
}) {
  return (
    <Layout title={t(props.locale, "consent.title")} locale={props.locale}>
      <h1>{t(props.locale, "consent.heading")}</h1>
      <p>{t(props.locale, "consent.request", { client: props.clientName })}</p>
      {props.error ? <div class="error">{props.error}</div> : null}
      <p class="meta">{t(props.locale, "consent.user", { email: props.email })}</p>
      <p class="meta">{t(props.locale, "consent.clientId", { id: props.clientId })}</p>
      <ul>
        {props.scopes.map((scope) => (
          <li>
            {scopeLabel(props.locale, scope)} <span class="meta">({scope})</span>
          </li>
        ))}
      </ul>
      <form method="post" action="/consent">
        <input type="hidden" name="csrf" value={props.csrf} />
        <input type="hidden" name="oauth_query" value={props.oauthQuery} />
        <div class="row">
          <button type="submit" name="decision" value="allow">
            {t(props.locale, "consent.allow")}
          </button>
          <button type="submit" name="decision" value="deny" class="secondary">
            {t(props.locale, "consent.deny")}
          </button>
        </div>
      </form>
    </Layout>
  );
}


export function MessagePage(props: { title: string; message: string; locale: Locale }) {
  return (
    <Layout title={props.title} locale={props.locale}>
      <h1>{props.title}</h1>
      <p>{props.message}</p>
      <p class="meta">
        <a href="/">{t(props.locale, "message.home")}</a>
      </p>
    </Layout>
  );
}
