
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
  .button-row .button { width: auto; }
  .link-row { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 10px 18px; margin-top: 20px; font-size: 13px; }
  .link-row-primary, .link-row-secondary { display: flex; flex-wrap: wrap; gap: 8px 16px; }
  .link-row-secondary { margin-left: auto; }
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
  .consent-client { margin-bottom: 18px; }
  .consent-form { margin: 0; }
  .footer { padding: 22px 24px 28px; text-align: center; color: var(--quiet); font-size: 12px; }
  code { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: .92em; }
  .nowrap { white-space: nowrap; }
  .muted { color: var(--quiet); }
  @media (max-width: 760px) {
    .topbar, .auth-main { padding-left: 16px; padding-right: 16px; }
    .auth-card { grid-template-columns: 1fr; border-radius: 20px; }
    .auth-hero { min-height: 210px; padding: 26px; }
    .hero-title { font-size: 36px; }
    .hero-copy { display: none; }
    .hero-mark { display: none; }
    .auth-panel { padding: 26px; }
  }
`;
