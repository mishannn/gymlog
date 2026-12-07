import type { Locale } from "../../i18n";

function withParams(path: string, params: Record<string, string | undefined>) {
  const url = new URL(path, "https://gymlog.invalid");
  for (const [key, value] of Object.entries(params)) {
    if (value) url.searchParams.set(key, value);
  }
  return `${url.pathname}${url.search}`;
}

export function registerHref(props: {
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

export function signInHref(props: {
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
