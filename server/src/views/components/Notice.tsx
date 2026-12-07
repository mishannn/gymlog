import type { Child } from "hono/jsx";

export type NoticeTone = "success" | "warning" | "error";

export function Notice(props: { tone?: NoticeTone; children: Child }) {
  const tone = props.tone ?? "success";
  const className = tone === "error" ? "error" : tone === "warning" ? "notice" : "success";
  return (
    <div class={className} role={tone === "error" ? "alert" : "status"}>
      {props.children}
    </div>
  );
}
