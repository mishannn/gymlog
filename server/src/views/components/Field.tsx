import type { Child } from "hono/jsx";

export function Field(props: {
  id: string;
  label: Child;
  hint?: Child;
  class?: string;
  children: Child;
}) {
  const classes = ["field"];
  if (props.class) classes.push(props.class);
  return (
    <div class={classes.join(" ")}>
      <label for={props.id}>{props.label}</label>
      {props.children}
      {props.hint !== undefined ? <span class="hint">{props.hint}</span> : null}
    </div>
  );
}
