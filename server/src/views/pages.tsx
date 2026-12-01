import { Layout } from "./layout";

const SCOPE_LABELS: Record<string, string> = {
  "gymlog:read": "Чтение тренировок и упражнений",
  "gymlog:write": "Запись тренировок и упражнений",
  openid: "Базовый профиль (OpenID)",
  profile: "Профиль",
  email: "Email",
  offline_access: "Доступ без повторного входа (refresh token)",
};

export function HomePage() {
  return (
    <Layout title="Gymlog API">
      <h1>Gymlog API</h1>
      <p>Сервер дневника тренировок.</p>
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

export function SignInPage(props: { oauthQuery?: string; error?: string; csrf: string }) {
  return (
    <Layout title="Вход">
      <h1>Вход в Gymlog</h1>
      <p>Аккаунт создаёт администратор. Публичной регистрации нет.</p>
      {props.error ? <div class="error">{props.error}</div> : null}
      <form method="post" action="/sign-in">
        <input type="hidden" name="csrf" value={props.csrf} />
        <input type="hidden" name="oauth_query" value={props.oauthQuery ?? ""} />
        <label for="email">Email</label>
        <input id="email" name="email" type="email" autocomplete="username" required />
        <label for="password">Пароль</label>
        <input id="password" name="password" type="password" autocomplete="current-password" required />
        <button type="submit">Войти</button>
      </form>
      <p class="meta" style="margin-top:16px">
        Если вы открыли эту страницу из MCP-клиента, после входа вернитесь в клиент.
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
}) {
  return (
    <Layout title="Согласие">
      <h1>Разрешить доступ?</h1>
      <p>
        <strong>{props.clientName}</strong> запрашивает доступ к вашему дневнику тренировок.
      </p>
      {props.error ? <div class="error">{props.error}</div> : null}
      <p class="meta">Пользователь: {props.email}</p>
      <p class="meta">Client ID: {props.clientId}</p>
      <ul>
        {props.scopes.map((scope) => (
          <li>
            {SCOPE_LABELS[scope] ?? scope} <span class="meta">({scope})</span>
          </li>
        ))}
      </ul>
      <form method="post" action="/consent">
        <input type="hidden" name="csrf" value={props.csrf} />
        <input type="hidden" name="oauth_query" value={props.oauthQuery} />
        <div class="row">
          <button type="submit" name="decision" value="allow">
            Разрешить
          </button>
          <button type="submit" name="decision" value="deny" class="secondary">
            Запретить
          </button>
        </div>
      </form>
    </Layout>
  );
}

export function MessagePage(props: { title: string; message: string }) {
  return (
    <Layout title={props.title}>
      <h1>{props.title}</h1>
      <p>{props.message}</p>
      <p class="meta">
        <a href="/">На главную</a>
      </p>
    </Layout>
  );
}
