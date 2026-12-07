import { raw } from "hono/html";

const brandIcon = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6.5 6.5v11M17.5 6.5v11M3.5 9v6M20.5 9v6M6.5 12h11"/></svg>`;

export function BrandIcon(props: { class?: string }) {
  return <span class={props.class}>{raw(brandIcon)}</span>;
}

export function Brand() {
  return (
    <a class="brand" href="/">
      <BrandIcon class="brand-mark" />
      <span>
        gymlog<span class="brand-dot">.</span>
      </span>
    </a>
  );
}
