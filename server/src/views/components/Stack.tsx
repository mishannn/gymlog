import type { Child } from "hono/jsx";

export function Stack(props: { class?: string; children: Child }) {
  return <div class={props.class ? `stack ${props.class}` : "stack"}>{props.children}</div>;
}
