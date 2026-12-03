import { Hono } from "hono";
import { z } from "zod";
import { authenticateApi } from "../api-auth";
import { getAuth, SCOPES } from "../auth";
import { createDb } from "../db";
import type { AppBindings } from "../env";
import { jsonError } from "../lib/http";
import { getSyncState, syncAll } from "../services/sync";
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
  deletedWorkoutIds: z.array(z.string().min(1).max(200)).max(5000).optional(),
  deletedSetIds: z.array(z.string().min(1).max(200)).max(5000).optional(),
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

export const syncRoutes = new Hono<AppBindings>();

syncRoutes.get("/", async (c) => {
  const identity = await authenticateApi(c.req.raw, getAuth(c.env), c.env);
  return c.json(await getSyncState(createDb(c.env.DB), identity.userId));
});

const MAX_PAYLOAD_BYTES = 8 * 1024 * 1024;

syncRoutes.post("/", async (c) => {
  const length = Number(c.req.header("content-length") ?? 0);
  if (length > MAX_PAYLOAD_BYTES) {
    return jsonError(c, 413, "PAYLOAD_TOO_LARGE", "Максимум 8 МБ.");
  }

  const identity = await authenticateApi(c.req.raw, getAuth(c.env), c.env, [SCOPES.write]);
  // `content-length` is optional (chunked bodies), so enforce the limit on the
  // actual text as well before parsing.
  const raw = await c.req.text();
  if (raw.length > MAX_PAYLOAD_BYTES) {
    return jsonError(c, 413, "PAYLOAD_TOO_LARGE", "Максимум 8 МБ.");
  }

  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return jsonError(c, 400, "INVALID_INPUT", "Некорректный JSON.");
  }

  const body = syncSchema.parse(parsed) as SyncPayload;
  return c.json(await syncAll(createDb(c.env.DB), identity.userId, body));
});
