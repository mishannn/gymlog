import type { Child } from "hono/jsx";

export function EmptyState(props: { compact?: boolean; children: Child }) {
  return (
    <div class={props.compact ? "empty compact" : "empty"} role="status">
      {props.children}
    </div>
  );
}
