import type { Child } from "hono/jsx";

export function AuthFineprint(props: { children: Child }) {
  return <p class="fineprint">{props.children}</p>;
}
