import { raw } from "hono/html";
import type { Child } from "hono/jsx";
import type { Locale } from "../i18n";

/**
 * The Worker owns a few plain HTML pages (sign-in, consent, API index). They
 * are JSX components, not string templates: Hono renders them on the server,
 * escapes every interpolated value by default, and the markup is type-checked
 * next to the route that returns it.
 *
 * The stylesheet is a compile-time constant, so `raw` only bypasses escaping
 * for our own CSS — never for user input.
 */
const styles = `
  :root { color-scheme: light dark; --bg:#f6f5f2; --panel:#fff; --ink:#171717; --muted:#6b6b6b; --line:#e5e2dc; --brand:#2563eb; --danger:#b42318; }
  @media (prefers-color-scheme: dark) { :root { --bg:#111; --panel:#1a1a1a; --ink:#f4f4f5; --muted:#a1a1aa; --line:#2e2e2e; --brand:#60a5fa; --danger:#f87171; } }
  * { box-sizing:border-box; }
  body { margin:0; min-height:100vh; display:grid; place-items:center; padding:24px; background:var(--bg); color:var(--ink); font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif; }
  main { width:100%; max-width:420px; background:var(--panel); border:1px solid var(--line); border-radius:16px; padding:24px; }
  h1 { margin:0 0 6px; font-size:20px; }
  p { margin:0 0 16px; color:var(--muted); }
  a { color:var(--brand); }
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
`;

export function Layout(props: { title: string; children: Child; locale: Locale }) {
  return (
    <>
      {raw("<!doctype html>")}
      <html lang={props.locale}>
        <head>
          <meta charset="utf-8" />
          <meta name="viewport" content="width=device-width, initial-scale=1" />
          <title>{props.title} · Gymlog</title>
          <style>{raw(styles)}</style>
        </head>
        <body>
          <main>{props.children}</main>
        </body>
      </html>
    </>
  );
}
