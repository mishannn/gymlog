import { raw } from "hono/html";
import type { Child } from "hono/jsx";
import { t, type Locale } from "../../i18n";

export function DocumentLayout(props: {
  title: string;
  locale: Locale;
  styles: string;
  noindex?: boolean;
  children: Child;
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
          <style>{raw(props.styles)}</style>
        </head>
        <body>{props.children}</body>
      </html>
    </>
  );
}
