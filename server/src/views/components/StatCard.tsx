import type { Child } from "hono/jsx";

export type StatTone = "neutral" | "brand" | "warn" | "danger";

export function StatGrid(props: { children: Child }) {
  return <div class="stat-grid">{props.children}</div>;
}

export function StatCard(props: { label: Child; value: number | string; tone?: StatTone }) {
  const tone = props.tone ?? "neutral";
  return (
    <article class={tone === "neutral" ? "stat" : `stat tone-${tone}`}>
      <span class="stat-label">{props.label}</span>
      <strong class={tone === "neutral" ? "stat-value" : `stat-value ${tone}`}>
        {props.value}
      </strong>
    </article>
  );
}
