import type { Context } from "hono";
import { Hono } from "hono";
import { z } from "zod";
import type { AppBindings } from "../env";
import { authenticateApi, ApiAuthError } from "../api-auth";
import { getAuth } from "../auth-instance";
import { createDb } from "../db";
import { getSyncState, syncAll } from "../services/sync";
import { ToolError } from "../lib/errors";
import type { SyncPayload } from "../types";

const setSchema = z.object({
  id: z.string().min(1).max(200),
  position: z.number().int().optional(),
  weight: z.number().min(0).max(500),
  reps: z.number().int().min(1).max(100),
  createdAt: z.number().optional(),
  updatedAt: z.number().optional(),
});

const workoutSchema = z.object({
  workout: z.object({
    id: z.string().min(1).max(200),
    date: z.string().regex(/^\d{4}-\d{2}-\d{2}$/),
    startTime: z.string().nullable().optional(),
    endTime: z.string().nullable().optional(),
    note: z.string().nullable().optional(),
    createdAt: z.number().optional(),
    updatedAt: z.number().optional(),
    deletedAt: z.number().nullable().optional(),
  }),
  exercises: z
    .array(
      z.object({
        id: z.string().min(1).max(200).optional(),
        exerciseId: z.string().min(1).max(200),
        position: z.number().int().optional(),
        sets: z.array(setSchema).max(500),
      }),
    )
    .max(200),
});

const syncSchema = z.object({
  workouts: z.array(workoutSchema).max(5000),
  deletedExerciseIds: z.array(z.string().min(1).max(200)).max(5000).optional(),
  customExercises: z
    .array(
      z.object({
        id: z.string().min(1).max(200),
        name: z.string().min(1).max(300),
        nameRu: z.string().max(300).optional(),
        aliasRu: z.string().max(300).optional(),
        category: z.string().max(100).optional(),
        equipment: z.string().max(100).optional(),
        target: z.string().max(100).optional(),
        muscleGroup: z.string().max(100).optional(),
        secondaryMuscles: z.array(z.string()).optional(),
        instructionStepsRu: z.array(z.string()).optional(),
        mediaUrl: z.string().max(1000).optional(),
        attribution: z.string().max(1000).optional(),
        isActive: z.boolean().optional(),
        createdAt: z.number().optional(),
        updatedAt: z.number().optional(),
      }),
    )
    .max(5000)
    .optional(),
});

async function handleAuthError(c: Context<AppBindings>, error: unknown) {
  if (error instanceof ApiAuthError) {
    if (error.challenge) c.header("WWW-Authenticate", error.challenge);
    return c.json({ ok: false, error: { code: "UNAUTHORIZED", message: error.message } }, error.status);
  }
  throw error;
}

export const syncRoutes = new Hono<AppBindings>();

syncRoutes.get("/", async (c) => {
  try {
    const identity = await authenticateApi(c.req.raw, getAuth(c.env), c.env);
    const state = await getSyncState(createDb(c.env.DB), identity.userId);
    return c.json(state);
  } catch (error) {
    return handleAuthError(c, error);
  }
});

const MAX_PAYLOAD_BYTES = 8 * 1024 * 1024;

syncRoutes.post("/", async (c) => {
  const length = Number(c.req.header("content-length") ?? 0);
  if (length > MAX_PAYLOAD_BYTES) {
    return c.json({ ok: false, error: { code: "PAYLOAD_TOO_LARGE", message: "Максимум 8 МБ." } }, 413);
  }
  try {
    const identity = await authenticateApi(c.req.raw, getAuth(c.env), c.env, ["gymlog:write"]);
    // `content-length` is optional (chunked bodies), so enforce the limit on
    // the actual text as well before parsing.
    const raw = await c.req.text();
    if (raw.length > MAX_PAYLOAD_BYTES) {
      return c.json({ ok: false, error: { code: "PAYLOAD_TOO_LARGE", message: "Максимум 8 МБ." } }, 413);
    }
    let parsed: unknown;
    try {
      parsed = JSON.parse(raw);
    } catch {
      return c.json({ ok: false, error: { code: "INVALID_INPUT", message: "Некорректный JSON." } }, 400);
    }
    const body = syncSchema.parse(parsed) as SyncPayload;
    const state = await syncAll(createDb(c.env.DB), identity.userId, body);
    return c.json(state);
  } catch (error) {
    if (error instanceof ToolError) {
      const status = error.code === "WORKOUT_ID_CONFLICT" ? 409 : 400;
      return c.json({ ok: false, error: { code: error.code, message: error.message } }, status);
    }
    if (error instanceof z.ZodError) {
      return c.json(
        {
          ok: false,
          error: {
            code: "INVALID_INPUT",
            message: error.issues.map((issue) => `${issue.path.join(".")}: ${issue.message}`).join("; "),
          },
        },
        400,
      );
    }
    return handleAuthError(c, error);
  }
});
