import type { Child } from "hono/jsx";

export function AuthLede(props: { children: Child }) {
  return <p class="lede">{props.children}</p>;
}
