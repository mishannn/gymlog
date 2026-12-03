export type ToolErrorCode =
  | "INVALID_INPUT"
  | "NOT_FOUND"
  | "AMBIGUOUS_EXERCISE"
  | "EMPTY_QUERY"
  | "WORKOUT_NOT_FOUND"
  | "WORKOUT_ID_CONFLICT"
  | "SET_NOT_FOUND"
  | "SET_ID_CONFLICT"
  | "CONFIRM_REQUIRED"
  | "CONFIRM_EXPIRED"
  | "CONFIRM_INVALID"
  | "DUPLICATE_REQUEST_MISMATCH"
  | "DUPLICATE_REQUEST_IN_PROGRESS"
  | "UNKNOWN_FACET"
  | "INTERNAL";

export class ToolError extends Error {
  readonly code: ToolErrorCode;
  readonly candidates?: unknown;
  readonly hint?: string;

  constructor(
    code: ToolErrorCode,
    message: string,
    options?: { candidates?: unknown; hint?: string },
  ) {
    super(message);
    this.name = "ToolError";
    this.code = code;
    this.candidates = options?.candidates;
    this.hint = options?.hint;
  }

  toJSON() {
    return {
      ok: false as const,
      error: {
        code: this.code,
        message: this.message,
        ...(this.hint ? { hint: this.hint } : {}),
      },
      ...(this.candidates ? { candidates: this.candidates } : {}),
    };
  }
}

export function errorResult(error: unknown) {
  if (error instanceof ToolError) return error.toJSON();
  return {
    ok: false as const,
    error: {
      code: "INTERNAL" as const,
      message: error instanceof Error ? error.message : "Неизвестная ошибка",
    },
  };
}
