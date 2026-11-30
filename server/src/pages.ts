const SCOPES: Record<string, string> = {
  "gymlog:read": "Чтение тренировок и упражнений",
  "gymlog:write": "Запись тренировок и упражнений",
  openid: "Базовый профиль (OpenID)",
  profile: "Профиль",
  email: "Email",
  offline_access: "Доступ без повторного входа (refresh token)",
};

export function escapeHtml(value: string) {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function layout(title: string, body: string) {
  return `<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>${escapeHtml(title)} · Gymlog</title>
<style>
  :root { color-scheme: light dark; --bg:#f6f5f2; --panel:#fff; --ink:#171717; --muted:#6b6b6b; --line:#e5e2dc; --brand:#2563eb; --danger:#b42318; }
  @media (prefers-color-scheme: dark) { :root { --bg:#111; --panel:#1a1a1a; --ink:#f4f4f5; --muted:#a1a1aa; --line:#2e2e2e; --brand:#60a5fa; --danger:#f87171; } }
  * { box-sizing:border-box; }
  body { margin:0; min-height:100vh; display:grid; place-items:center; padding:24px; background:var(--bg); color:var(--ink); font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif; }
  main { width:100%; max-width:420px; background:var(--panel); border:1px solid var(--line); border-radius:16px; padding:24px; }
  h1 { margin:0 0 6px; font-size:20px; }
  p { margin:0 0 16px; color:var(--muted); }
  label { display:block; margin:12px 0 6px; font-size:13px; font-weight:600; }
  input { width:100%; padding:11px 12px; border:1px solid var(--line); border-radius:10px; background:transparent; color:var(--ink); font:inherit; }
  button { width:100%; padding:11px 12px; margin-top:16px; border:0; border-radius:10px; background:var(--brand); color:#fff; font:inherit; font-weight:600; cursor:pointer; }
  button.secondary { background:transparent; color:var(--ink); border:1px solid var(--line); }
  ul { margin:0 0 16px; padding-left:18px; }
  li { margin:4px 0; }
  .meta { font-size:13px; color:var(--muted); }
  .error { padding:10px 12px; border-radius:10px; background:color-mix(in srgb, var(--danger) 12%, transparent); color:var(--danger); margin-bottom:14px; }
  .row { display:grid; grid-template-columns:1fr 1fr; gap:10px; }
  .row button { margin-top:0; }
</style>
</head>
<body><main>${body}</main></body>
</html>`;
}

export function renderSignIn(input: {
  oauthQuery?: string;
  error?: string;
  csrf: string;
}) {
  const body = `
<h1>Вход в Gymlog</h1>
<p>Аккаунт создаёт администратор. Публичной регистрации нет.</p>
${input.error ? `<div class="error">${escapeHtml(input.error)}</div>` : ""}
<form method="post" action="/sign-in">
  <input type="hidden" name="csrf" value="${escapeHtml(input.csrf)}" />
  <input type="hidden" name="oauth_query" value="${escapeHtml(input.oauthQuery ?? "")}" />
  <label for="email">Email</label>
  <input id="email" name="email" type="email" autocomplete="username" required />
  <label for="password">Пароль</label>
  <input id="password" name="password" type="password" autocomplete="current-password" required />
  <button type="submit">Войти</button>
</form>
<p class="meta" style="margin-top:16px">Если вы открыли эту страницу из MCP-клиента, после входа вернитесь в клиент.</p>`;
  return layout("Вход", body);
}

export function renderConsent(input: {
  clientName: string;
  clientId: string;
  email: string;
  scopes: string[];
  oauthQuery: string;
  csrf: string;
  error?: string;
}) {
  const scopeItems = input.scopes
    .map((scope) => `<li>${escapeHtml(SCOPES[scope] ?? scope)} <span class="meta">(${escapeHtml(scope)})</span></li>`)
    .join("");
  const body = `
<h1>Разрешить доступ?</h1>
<p><strong>${escapeHtml(input.clientName)}</strong> запрашивает доступ к вашему дневнику тренировок.</p>
${input.error ? `<div class="error">${escapeHtml(input.error)}</div>` : ""}
<p class="meta">Пользователь: ${escapeHtml(input.email)}</p>
<p class="meta">Client ID: ${escapeHtml(input.clientId)}</p>
<ul>${scopeItems}</ul>
<form method="post" action="/consent">
  <input type="hidden" name="csrf" value="${escapeHtml(input.csrf)}" />
  <input type="hidden" name="oauth_query" value="${escapeHtml(input.oauthQuery)}" />
  <div class="row">
    <button type="submit" name="decision" value="allow">Разрешить</button>
    <button type="submit" name="decision" value="deny" class="secondary">Запретить</button>
  </div>
</form>`;
  return layout("Согласие", body);
}
