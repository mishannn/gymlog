/**
 * Styles for the server-rendered console pages (`/account` and `/admin/panel`).
 * The auth pages keep their own compact stylesheet in `layout.tsx`; this file
 * owns everything that reads like an application shell: navigation, cards,
 * data tables, filters, status badges and the audit feed.
 */
export const consoleStyles = `
  .admin-shell { min-height: 100dvh; display: flex; flex-direction: column; }
  .admin-topbar {
    position: sticky; top: 0; z-index: 20;
    border-bottom: 1px solid var(--line);
    background: color-mix(in srgb, var(--canvas) 88%, transparent);
    backdrop-filter: blur(14px);
  }
  .admin-topbar-inner {
    max-width: 1200px; margin: 0 auto; padding: 12px 24px;
    display: flex; align-items: center; gap: 18px; flex-wrap: wrap;
  }
  .admin-nav {
    display: flex; flex-wrap: wrap; align-items: center; gap: 2px;
    padding: 3px; border: 1px solid var(--line); border-radius: 999px;
    background: color-mix(in srgb, var(--panel) 65%, transparent);
  }
  .admin-nav a {
    padding: 7px 12px; border-radius: 999px;
    color: var(--quiet); font-size: 13px; font-weight: 650;
  }
  .admin-nav a:hover {
    background: color-mix(in srgb, var(--ink) 6%, transparent);
    color: var(--ink); text-decoration: none;
  }
  .admin-nav a[aria-current="page"] {
    background: color-mix(in srgb, var(--brand) 15%, transparent);
    color: var(--brand-strong);
  }
  .admin-account {
    margin-left: auto; display: flex; align-items: center; gap: 12px; flex-wrap: wrap;
  }
  .admin-account form { margin: 0; }
  .admin-main {
    width: 100%; max-width: 1200px; margin: 0 auto;
    padding: 32px 24px 64px; flex: 1;
  }
  .admin-footer {
    padding: 18px 24px 28px; color: var(--quiet); font-size: 12px; text-align: center;
  }

  .page-head {
    display: flex; align-items: flex-end; justify-content: space-between;
    gap: 18px; margin-bottom: 24px;
  }
  .page-head-main { min-width: 0; }
  .page-title { margin: 0; font-size: clamp(28px, 3vw, 38px); letter-spacing: -.04em; }
  .page-subtitle { margin: 7px 0 0; color: var(--quiet); font-size: 14px; line-height: 1.5; }
  .page-actions { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .back-link {
    display: inline-flex; align-items: center; gap: 6px;
    margin-bottom: 10px; color: var(--quiet); font-size: 12px; font-weight: 650;
  }
  .back-link::before { content: "←"; opacity: .7; }
  .back-link:hover { color: var(--ink); text-decoration: none; }

  .card {
    background: var(--panel); border: 1px solid var(--line); border-radius: 18px;
    padding: 22px; margin-bottom: 20px;
    box-shadow: 0 18px 48px -40px rgba(0, 0, 0, .55);
  }
  .card-head {
    display: flex; align-items: flex-start; justify-content: space-between;
    gap: 16px; margin-bottom: 18px; padding-bottom: 15px;
    border-bottom: 1px solid var(--line);
  }
  .card-head h2 { margin: 0; font-size: 17px; letter-spacing: -.02em; }
  .card-head .meta { margin: 5px 0 0; }
  .card-head-text { min-width: 0; }
  .card-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }

  .stat-grid {
    display: grid; grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 12px; margin-bottom: 24px;
  }
  .stat {
    position: relative; overflow: hidden;
    padding: 17px 18px; border: 1px solid var(--line); border-radius: 16px;
    background: linear-gradient(180deg, color-mix(in srgb, var(--panel) 96%, var(--brand) 4%), var(--panel));
  }
  .stat::before {
    content: ""; position: absolute; inset: 0 0 auto 0; height: 3px;
    background: var(--line);
  }
  .stat.tone-brand::before { background: var(--brand); }
  .stat.tone-warn::before { background: var(--warn); }
  .stat.tone-danger::before { background: var(--danger); }
  .stat-label {
    display: block; min-height: 2.45em;
    color: var(--quiet); font-size: 12px; font-weight: 650; line-height: 1.25;
  }
  .stat-value {
    display: block; margin-top: 7px;
    font-size: 30px; font-weight: 820; line-height: 1;
    letter-spacing: -.045em; font-variant-numeric: tabular-nums;
  }
  .stat-value.brand { color: var(--brand); }
  .stat-value.warn { color: var(--warn); }
  .stat-value.danger { color: var(--danger); }

  .filter-form { display: grid; gap: 14px; margin-bottom: 18px; }
  .filter-fields {
    display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
    gap: 12px; align-items: end;
  }
  .filter-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .filter-actions .button { width: auto; min-width: 96px; }

  .table-box {
    overflow-x: auto; border: 1px solid var(--line); border-radius: 14px;
    background: var(--panel); scrollbar-width: thin;
    -webkit-overflow-scrolling: touch;
  }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th, td {
    padding: 12px 13px; text-align: left; vertical-align: top;
    border-bottom: 1px solid var(--line);
  }
  th {
    background: color-mix(in srgb, var(--panel-2) 62%, transparent);
    color: var(--quiet); font-size: 11px; font-weight: 800;
    letter-spacing: .07em; text-transform: uppercase; white-space: nowrap;
  }
  tbody tr:last-child td { border-bottom: 0; }
  tbody tr:hover { background: color-mix(in srgb, var(--brand) 4%, transparent); }
  .sub { color: var(--quiet); font-size: 11px; line-height: 1.4; }
  td .sub { margin-top: 3px; }
  .users-table { min-width: 900px; }
  .users-table th:first-child { width: 30%; }
  .users-table th:last-child, .users-table td:last-child { width: 280px; }
  .workouts-table { min-width: 760px; }
  .workouts-table time { white-space: nowrap; }
  .note-cell { max-width: 280px; overflow-wrap: anywhere; }
  .table-link { font-weight: 700; }
  .num { font-variant-numeric: tabular-nums; white-space: nowrap; }

  .user-cell { display: flex; align-items: center; gap: 10px; min-width: 0; }
  .user-cell.small .avatar { width: 30px; height: 30px; font-size: 10px; }
  .avatar {
    width: 36px; height: 36px; flex: none; display: grid; place-items: center;
    border-radius: 11px; background: color-mix(in srgb, var(--brand) 16%, transparent);
    color: var(--brand-strong); font-size: 12px; font-weight: 820; letter-spacing: -.02em;
  }
  .user-cell-text { display: grid; gap: 2px; min-width: 0; }
  .user-cell-text strong {
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 13px;
  }
  .user-cell-text .sub {
    margin: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  }

  .badge {
    display: inline-flex; align-items: center; gap: 6px;
    padding: 4px 8px; border-radius: 999px;
    background: var(--panel-2); color: var(--quiet);
    font-size: 11px; font-weight: 750; white-space: nowrap;
  }
  .badge-status::before {
    content: ""; width: 6px; height: 6px; border-radius: 50%;
    background: currentColor; flex: none;
  }
  .badge.pending { background: color-mix(in srgb, var(--warn) 16%, transparent); color: var(--warn); }
  .badge.approved { background: color-mix(in srgb, var(--brand) 15%, transparent); color: var(--brand-strong); }
  .badge.admin { background: var(--brand-block); color: var(--brand-block-ink); }
  .badge.rejected, .badge.banned, .badge.deleted {
    background: color-mix(in srgb, var(--danger) 14%, transparent); color: var(--danger);
  }
  .role-pill {
    display: inline-flex; padding: 3px 8px; border-radius: 999px;
    background: var(--panel-2); color: var(--quiet);
    font-size: 11px; font-weight: 750; text-transform: lowercase;
  }
  .role-pill.admin {
    background: color-mix(in srgb, var(--brand) 15%, transparent);
    color: var(--brand-strong);
  }
  .ban-reason { max-width: 260px; overflow-wrap: anywhere; }

  .row-actions { display: flex; align-items: flex-start; gap: 6px; flex-wrap: wrap; }
  .row-actions > * { flex: 0 0 auto; }
  .row-actions-hint { display: grid; gap: 3px; max-width: 250px; font-size: 12px; line-height: 1.4; }
  .inline-form { display: inline-flex; gap: 6px; align-items: center; margin: 0; flex-wrap: wrap; }
  .inline-form input { width: 130px; padding: 6px 8px; border: 1px solid var(--line); border-radius: 8px; background: transparent; color: var(--ink); font-size: 12px; }
  .inline-form select { padding: 6px 8px; border: 1px solid var(--line); border-radius: 8px; background: var(--panel); color: var(--ink); font-size: 12px; }

  .row-menu { position: relative; min-width: 0; max-width: 100%; }
  .row-menu[open] { width: 100%; }
  .row-menu summary { list-style: none; cursor: pointer; }
  .row-menu summary::-webkit-details-marker { display: none; }
  .row-menu[open] > summary { background: color-mix(in srgb, var(--ink) 6%, transparent); }
  .row-menu-panel {
    margin-top: 8px; padding: 12px; display: grid; gap: 12px;
    width: 100%; min-width: 0; border: 1px solid var(--line); border-radius: 12px;
    background: color-mix(in srgb, var(--canvas) 55%, var(--panel));
    box-shadow: 0 18px 40px -30px rgba(0, 0, 0, .55);
  }
  .row-menu-panel .danger-form { max-width: none; width: 100%; min-width: 0; }
  .row-menu-panel .danger-form .field { min-width: 0; }
  .row-menu-panel .danger-form .field label { overflow-wrap: anywhere; }
  .row-menu-panel .danger-form .button { width: 100%; }
  .menu-section { display: grid; gap: 8px; }
  .menu-label {
    color: var(--quiet); font-size: 10px; font-weight: 800;
    letter-spacing: .1em; text-transform: uppercase;
  }
  .menu-form { display: grid; gap: 6px; }
  .menu-form input {
    width: 100%; padding: 6px 8px; border: 1px solid var(--line); border-radius: 8px;
    background: var(--panel); color: var(--ink); font-size: 12px;
  }
  .menu-form .button { width: 100%; }
  .menu-hint { margin: 0; font-size: 11px; }
  .row-menu-panel > .danger-block:first-child {
    margin-top: 0; padding-top: 0; border-top: 0;
  }

  .empty {
    padding: 28px; border: 1px dashed var(--line); border-radius: 14px;
    color: var(--quiet); font-size: 14px; text-align: center;
    background: color-mix(in srgb, var(--canvas) 45%, transparent);
  }
  .empty.compact { padding: 16px; border: 0; background: transparent; }
  .stack { display: grid; gap: 12px; }
  .stack .card { margin-bottom: 0; }
  .split {
    display: grid; grid-template-columns: minmax(0, 1.6fr) minmax(280px, .8fr);
    gap: 20px; align-items: start;
  }

  .queue-list { display: grid; gap: 10px; }
  .queue-item {
    padding: 14px 16px; border: 1px solid var(--line); border-radius: 14px;
    background: color-mix(in srgb, var(--canvas) 40%, var(--panel));
  }
  .queue-main {
    display: flex; align-items: center; justify-content: space-between;
    gap: 12px; flex-wrap: wrap;
  }
  .queue-when { color: var(--quiet); font-size: 12px; white-space: nowrap; }
  .queue-actions { margin-top: 11px; }

  .audit-feed { display: grid; }
  .audit-item {
    display: grid; grid-template-columns: 12px minmax(0, 1fr);
    gap: 12px; padding: 14px 0; border-bottom: 1px solid var(--line);
  }
  .audit-item:last-child { border-bottom: 0; }
  .audit-feed.compact .audit-item { padding: 10px 0; }
  .audit-dot {
    width: 9px; height: 9px; margin-top: 5px; border-radius: 50%;
    background: var(--brand);
    box-shadow: 0 0 0 4px color-mix(in srgb, var(--brand) 14%, transparent);
  }
  .audit-body { min-width: 0; }
  .audit-line { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .audit-line strong { font-size: 13px; }
  .audit-time { margin-left: auto; color: var(--quiet); font-size: 12px; white-space: nowrap; }
  .audit-target {
    display: flex; align-items: baseline; gap: 6px; flex-wrap: wrap;
    margin-top: 4px; font-size: 12px; color: var(--quiet);
  }
  .audit-target code { color: var(--ink); overflow-wrap: anywhere; }
  .audit-detail { margin: 5px 0 0; color: var(--quiet); font-size: 12px; line-height: 1.5; overflow-wrap: anywhere; }

  .kv { display: grid; grid-template-columns: 130px minmax(0, 1fr); gap: 8px 14px; font-size: 13px; }
  .kv dt { color: var(--quiet); }
  .kv dd { margin: 0; overflow-wrap: anywhere; }
  .kv dd code { word-break: break-all; }
  .workout-summary .kv { grid-template-columns: 104px minmax(0, 1fr); }
  .workout-summary .kv dd code { font-size: 11px; }
  .workout-hint { margin: 16px 0 0; }
  .workout-action-form { margin-top: 14px; }
  .workout-action-form .button { width: 100%; }

  .exercise-card {
    padding: 16px; border: 1px solid var(--line); border-radius: 14px;
    margin-bottom: 12px;
  }
  .exercise-card:last-child { margin-bottom: 0; }
  .exercise-head {
    display: flex; align-items: flex-start; justify-content: space-between;
    gap: 12px; margin-bottom: 12px; flex-wrap: wrap;
  }
  .exercise-title { min-width: 0; }
  .exercise-title h3 { margin: 0; font-size: 15px; letter-spacing: -.01em; }
  .exercise-title .meta { margin: 4px 0 0; overflow-wrap: anywhere; }
  .set-table { display: grid; gap: 4px; }
  .set-row {
    display: grid; grid-template-columns: 36px minmax(76px, 1fr) minmax(76px, 1fr) auto;
    gap: 10px; align-items: center;
    padding: 7px 9px; border-radius: 8px;
    background: color-mix(in srgb, var(--panel-2) 45%, transparent);
    font-size: 12px;
  }
  .set-row.set-head {
    padding: 3px 9px; background: transparent; color: var(--quiet);
    font-size: 10px; font-weight: 800; letter-spacing: .07em; text-transform: uppercase;
  }
  .set-position { color: var(--quiet); }
  .set-state { display: flex; justify-content: flex-end; }
  .set-row.deleted .num { opacity: .55; text-decoration: line-through; }

  .pagination {
    display: flex; align-items: center; justify-content: space-between;
    gap: 12px; margin-top: 16px; color: var(--quiet); font-size: 12px;
  }
  .pagination-info { font-variant-numeric: tabular-nums; }
  .pagination-actions { display: flex; align-items: center; gap: 8px; }
  .pagination .button { width: auto; }
  .button.is-disabled { opacity: .42; pointer-events: none; }

  .danger-text { color: var(--danger); }
  .mono { font-variant-numeric: tabular-nums; }

  @media (min-width: 1100px) {
    .stat-grid { grid-template-columns: repeat(7, minmax(0, 1fr)); }
  }
  @media (max-width: 980px) {
    .split { grid-template-columns: 1fr; }
    .stat-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); }
    .page-head { align-items: flex-start; flex-direction: column; }
    .page-actions { width: 100%; }
  }
  @media (max-width: 760px) {
    .admin-topbar-inner, .admin-main { padding-left: 16px; padding-right: 16px; }
    .admin-account { width: 100%; margin-left: 0; justify-content: space-between; }
    .admin-account .meta { display: none; }
    .admin-nav { width: 100%; overflow-x: auto; flex-wrap: nowrap; border-radius: 14px; }
    .admin-nav a { white-space: nowrap; }
    .stat-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .card-head { flex-direction: column; align-items: flex-start; }
    .card-actions { width: 100%; }
    .filter-fields { grid-template-columns: 1fr; }
    .filter-actions .button { flex: 1; }
    .queue-main { align-items: flex-start; flex-direction: column; }
    .queue-when { white-space: normal; }
    .audit-line { align-items: flex-start; }
    .audit-time { margin-left: 0; width: 100%; }
    .kv, .workout-summary .kv { grid-template-columns: 1fr; gap: 2px; }
    .kv dt { margin-top: 6px; }
    .pagination { align-items: flex-start; flex-direction: column; }
    .page-actions .button { flex: 1; }
  }
`;
