import type { Child } from "hono/jsx";

export type BadgeTone =
  | "neutral"
  | "pending"
  | "approved"
  | "admin"
  | "rejected"
  | "banned"
  | "deleted"
  | "info";

export function Badge(props: {
  tone?: BadgeTone;
  dot?: boolean;
  title?: string;
  children: Child;
}) {
  const classes = ["badge"];
  if (props.tone && props.tone !== "neutral") classes.push(props.tone);
  if (props.dot) classes.push("badge-status");
  return (
    <span class={classes.join(" ")} title={props.title}>
      {props.children}
    </span>
  );
}
