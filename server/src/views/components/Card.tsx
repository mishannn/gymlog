import type { Child } from "hono/jsx";

export function Card(props: {
  title?: Child;
  description?: Child;
  actions?: Child;
  class?: string;
  id?: string;
  children: Child;
}) {
  const classes = ["card"];
  if (props.class) classes.push(props.class);
  const hasHead =
    props.title !== undefined || props.description !== undefined || props.actions !== undefined;
  return (
    <section class={classes.join(" ")} id={props.id}>
      {hasHead ? (
        <header class="card-head">
          <div class="card-head-text">
            {props.title !== undefined ? <h2>{props.title}</h2> : null}
            {props.description !== undefined ? <p class="meta">{props.description}</p> : null}
          </div>
          {props.actions !== undefined ? <div class="card-actions">{props.actions}</div> : null}
        </header>
      ) : null}
      {props.children}
    </section>
  );
}
