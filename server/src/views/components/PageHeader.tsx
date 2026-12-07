import type { Child } from "hono/jsx";

export function PageHeader(props: {
  title: Child;
  subtitle?: Child;
  back?: { href: string; label: string };
  actions?: Child;
}) {
  return (
    <header class="page-head">
      <div class="page-head-main">
        {props.back ? (
          <a class="back-link" href={props.back.href}>
            {props.back.label}
          </a>
        ) : null}
        <h1 class="page-title">{props.title}</h1>
        {props.subtitle !== undefined ? <p class="page-subtitle">{props.subtitle}</p> : null}
      </div>
      {props.actions !== undefined ? <div class="page-actions">{props.actions}</div> : null}
    </header>
  );
}
