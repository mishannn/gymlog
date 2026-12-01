import type { Context } from "hono";
import type { ContentfulStatusCode } from "hono/utils/http-status";
import type { ToolErrorCode } from "./errors";

export type ApiErrorCode =
  | ToolErrorCode
  | "UNAUTHORIZED"
  | "FORBIDDEN"
  | "NOT_CONFIGURED"
  | "ALREADY_BOOTSTRAPPED"
  | "FETCH_FAILED"
  | "PAYLOAD_TOO_LARGE";

/** Every JSON error in the Worker has the same envelope. */
export function jsonError(
  c: Context,
  status: ContentfulStatusCode,
  code: ApiErrorCode,
  message: string,
) {
  return c.json({ ok: false, error: { code, message } }, status);
}
