export type Locale = "en" | "ru";

const en = {
  "home.description": "Workout diary server.",
  "signIn.title": "Sign in",
  "signIn.heading": "Sign in to Gymlog",
  "signIn.description": "An administrator creates accounts. There is no public registration.",
  "signIn.email": "Email",
  "signIn.password": "Password",
  "signIn.submit": "Sign in",
  "signIn.mcpHint":
    "If you opened this page from an MCP client, return to the client after signing in.",
  "signIn.formExpired": "The form session expired. Try again.",
  "signIn.invalidCredentials": "Invalid email or password.",
  "consent.title": "Consent",
  "consent.heading": "Allow access?",
  "consent.request": "{client} is requesting access to your workout diary.",
  "consent.user": "User: {email}",
  "consent.clientId": "Client ID: {id}",
  "consent.allow": "Allow",
  "consent.deny": "Deny",
  "consent.invalidLinkTitle": "Invalid link",
  "consent.invalidLinkMessage": "The consent link expired. Start sign-in again.",
  "consent.errorTitle": "Error",
  "consent.missingClientId": "client_id is missing.",
  "consent.expiredTitle": "Session expired",
  "consent.csrfFailed": "CSRF check failed. Open the consent page again.",
  "consent.failedTitle": "Could not process consent",
  "consent.failedMessage": "Try starting sign-in again.",
  "scope.gymlog:read": "Read workouts and exercises",
  "scope.gymlog:write": "Write workouts and exercises",
  "scope.openid": "Basic profile (OpenID)",
  "scope.profile": "Profile",
  "scope.email": "Email",
  "scope.offline_access": "Access without signing in again (refresh token)",
  "message.home": "Back to home",
} as const;

type MessageKey = keyof typeof en;

const ru: Record<MessageKey, string> = {
  "home.description": "Сервер дневника тренировок.",
  "signIn.title": "Вход",
  "signIn.heading": "Вход в Gymlog",
  "signIn.description": "Аккаунт создаёт администратор. Публичной регистрации нет.",
  "signIn.email": "Email",
  "signIn.password": "Пароль",
  "signIn.submit": "Войти",
  "signIn.mcpHint":
    "Если вы открыли эту страницу из MCP-клиента, после входа вернитесь в клиент.",
  "signIn.formExpired": "Сессия формы истекла. Попробуйте снова.",
  "signIn.invalidCredentials": "Неверный email или пароль.",
  "consent.title": "Согласие",
  "consent.heading": "Разрешить доступ?",
  "consent.request": "{client} запрашивает доступ к вашему дневнику тренировок.",
  "consent.user": "Пользователь: {email}",
  "consent.clientId": "Client ID: {id}",
  "consent.allow": "Разрешить",
  "consent.deny": "Запретить",
  "consent.invalidLinkTitle": "Ссылка недействительна",
  "consent.invalidLinkMessage": "Ссылка согласия истекла. Начните вход заново.",
  "consent.errorTitle": "Ошибка",
  "consent.missingClientId": "client_id отсутствует.",
  "consent.expiredTitle": "Сессия истекла",
  "consent.csrfFailed": "CSRF-проверка не пройдена. Откройте страницу согласия заново.",
  "consent.failedTitle": "Не удалось обработать согласие",
  "consent.failedMessage": "Попробуйте начать вход заново.",
  "scope.gymlog:read": "Чтение тренировок и упражнений",
  "scope.gymlog:write": "Запись тренировок и упражнений",
  "scope.openid": "Базовый профиль (OpenID)",
  "scope.profile": "Профиль",
  "scope.email": "Email",
  "scope.offline_access": "Доступ без повторного входа (refresh token)",
  "message.home": "На главную",
};

const dictionaries = { en, ru } as const;

/**
 * Picks the page language from Accept-Language. Only the primary language
 * matters: Russian uses ru, everything else falls back to English.
 */
export function detectLocale(header?: string | null): Locale {
  if (!header) return "en";
  const primary = header.split(",")[0]?.trim().toLowerCase() ?? "";
  return primary.startsWith("ru") ? "ru" : "en";
}

export function t(
  locale: Locale,
  key: MessageKey,
  params?: Record<string, string | number>,
) {
  const template = dictionaries[locale][key] ?? en[key];
  if (!params) return template;
  return template.replace(/\{(\w+)\}/g, (match, name: string) => {
    const value = params[name];
    return value === undefined ? match : String(value);
  });
}

export function scopeLabel(locale: Locale, scope: string) {
  const key = `scope.${scope}` as MessageKey;
  return key in en ? t(locale, key) : scope;
}
