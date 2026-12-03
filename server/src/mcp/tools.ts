import type { McpServer } from "@modelcontextprotocol/server";
import { createInsufficientScopeError, isInsufficientScopeError } from "better-auth/oauth2";
import { z } from "zod";
import type { GymlogDb } from "../db";
import { ToolError, errorResult } from "../lib/errors";
import { requireRequestId, withIdempotency } from "../services/idempotency";
import {
  createCustomExercise,
  getExerciseCard,
  getExerciseFacets,
  listEquipmentValues,
  listExerciseCategories,
  listMuscleGroups,
  searchExercises,
} from "../services/exercises";
import {
  appendSets,
  deleteSet,
  getContext,
  getExerciseHistory,
  getWeekSummary,
  getWorkout,
  listWorkouts,
  logWorkout,
  updateProfile,
  updateSet,
  softDeleteWorkout,
  workoutSnapshot,
} from "../services/workouts";
import { consumeConfirmToken, createDeleteWorkoutConfirm } from "../services/pending";
import { profileSnapshot, recordAudit, setSnapshot, undoLastChange } from "../services/audit";

export interface ToolContext {
  db: GymlogDb;
  userId: string;
  clientId: string | null;
  scopes: Set<string>;
}

const READ_SCOPE = "gymlog:read";
const WRITE_SCOPE = "gymlog:write";

function ensureScope(ctx: ToolContext, scope: string) {
  if (ctx.scopes.has(scope)) return;
  throw createInsufficientScopeError([scope], `Missing required scope ${scope}`);
}

function result(payload: unknown, isError = false) {
  const text = JSON.stringify(payload);
  return {
    content: [{ type: "text" as const, text }],
    structuredContent: payload as Record<string, unknown>,
    ...(isError ? { isError: true } : {}),
  };
}

async function safe(fn: () => Promise<unknown>) {
  try {
    return result(await fn());
  } catch (error) {
    if (isInsufficientScopeError(error)) throw error;
    if (error instanceof ToolError) return result(error.toJSON(), true);
    return result(errorResult(error), true);
  }
}

function write<T extends Record<string, unknown>>(
  ctx: ToolContext,
  tool: string,
  requestId: unknown,
  fn: () => Promise<T>,
) {
  const id = requireRequestId(requestId);
  return withIdempotency(ctx.db, ctx.userId, id, tool, fn);
}

export function registerGymlogTools(server: McpServer, ctx: ToolContext) {
  // ---------------------------------------------------------------- vocabulary
  server.registerTool(
    "get_exercise_facets",
    {
      title: "Exercise vocabulary",
      description:
        "Return all muscle groups, equipment, categories and targets with exercise counts. Call this first if you do not know the ids for search_exercises.",
      inputSchema: z.object({}),
    },
    async () => {
      ensureScope(ctx, READ_SCOPE);
      return safe(async () => {
        const facets = await getExerciseFacets(ctx.db, ctx.userId);
        return { ok: true, ...facets };
      });
    },
  );

  server.registerTool(
    "list_muscle_groups",
    {
      title: "Muscle groups",
      description:
        "List the 11 canonical muscle groups. include_counts=true adds the exercise count.",
      inputSchema: z.object({
        include_counts: z.boolean().optional().describe("Add exercise_count"),
      }),
    },
    async (args) => {
      ensureScope(ctx, READ_SCOPE);
      return safe(async () => {
        const items = await listMuscleGroups(ctx.db, ctx.userId, Boolean(args.include_counts));
        return { ok: true, items };
      });
    },
  );

  server.registerTool(
    "list_equipment",
    {
      title: "Equipment",
      description:
        "List equipment with Russian labels. kind filters free_weight, machine, bodyweight, cardio, other.",
      inputSchema: z.object({
        kind: z
          .enum(["free_weight", "machine", "bodyweight", "cardio", "other"])
          .optional()
          .describe("Equipment type"),
      }),
    },
    async (args) => {
      ensureScope(ctx, READ_SCOPE);
      return safe(async () => {
        const items = await listEquipmentValues(ctx.db, args.kind);
        return { ok: true, items };
      });
    },
  );

  server.registerTool(
    "list_exercise_categories",
    {
      title: "Exercise categories",
      description: "List the 10 dataset categories with Russian labels.",
      inputSchema: z.object({}),
    },
    async () => {
      ensureScope(ctx, READ_SCOPE);
      return safe(async () => {
        const items = await listExerciseCategories(ctx.db);
        return { ok: true, items };
      });
    },
  );

  server.registerTool(
    "search_exercises",
    {
      title: "Search exercises",
      description:
        "Find exercises by name and/or filters. Filters accept an id or a Russian label. Call get_exercise_facets first if you do not know a group or equipment id.",
      inputSchema: z.object({
        query: z.string().optional().describe("Name in Russian or English"),
        muscle_group: z.string().optional().describe("group id or Russian label"),
        equipment: z.string().optional().describe("equipment id or Russian label"),
        category: z.string().optional(),
        target: z.string().optional(),
        include_secondary: z.boolean().optional(),
        limit: z.number().int().min(1).max(50).optional(),
      }),
    },
    async (args) => {
      ensureScope(ctx, READ_SCOPE);
      return safe(() => searchExercises(ctx.db, ctx.userId, args));
    },
  );

  server.registerTool(
    "get_exercise",
    {
      title: "Exercise card",
      description:
        "Full card: instructions, media, all groups, history, PR and e1RM. Use after search_exercises.",
      inputSchema: z.object({
        exercise_id: z.string().optional(),
        name: z.string().optional(),
      }),
    },
    async (args) => {
      ensureScope(ctx, READ_SCOPE);
      return safe(async () => {
        const value = args.exercise_id ?? args.name;
        if (!value) throw new ToolError("INVALID_INPUT", "Provide exercise_id or name.");
        const card = await getExerciseCard(ctx.db, ctx.userId, value);
        return { ok: true, exercise: card };
      });
    },
  );

  // ------------------------------------------------------------------ reading
  server.registerTool(
    "get_context",
    {
      title: "User context",
      description:
        "Profile, local date, weekly totals and the latest workout. Call at the start of a conversation.",
      inputSchema: z.object({}),
    },
    async () => {
      ensureScope(ctx, READ_SCOPE);
      return safe(() => getContext(ctx.db, ctx.userId));
    },
  );

  server.registerTool(
    "get_workout",
    {
      title: "Workout",
      description: "Workout with exercises and sets by id or date (YYYY-MM-DD).",
      inputSchema: z.object({
        id: z.string().optional(),
        date: z.string().optional().describe("YYYY-MM-DD"),
      }),
    },
    async (args) => {
      ensureScope(ctx, READ_SCOPE);
      return safe(async () => {
        if (!args.id && !args.date) {
          throw new ToolError("INVALID_INPUT", "Provide id or date.");
        }
        const workout = await getWorkout(ctx.db, ctx.userId, args);
        return { ok: true, workout };
      });
    },
  );

  server.registerTool(
    "list_workouts",
    {
      title: "Workout history",
      description: "Workout summaries for a period. Returns exercises as ExerciseRef without duplicates.",
      inputSchema: z.object({
        from: z.string().optional().describe("YYYY-MM-DD"),
        to: z.string().optional().describe("YYYY-MM-DD"),
        limit: z.number().int().min(1).max(100).optional(),
      }),
    },
    async (args) => {
      ensureScope(ctx, READ_SCOPE);
      return safe(() => listWorkouts(ctx.db, ctx.userId, args));
    },
  );

  server.registerTool(
    "get_exercise_history",
    {
      title: "Exercise history",
      description:
        "History of a single exercise: PR, e1RM, sessions. Use get_exercise for instructions and GIFs.",
      inputSchema: z.object({
        exercise: z.string().describe("id or name"),
        limit: z.number().int().min(1).max(50).optional(),
      }),
    },
    async (args) => {
      ensureScope(ctx, READ_SCOPE);
      return safe(() => getExerciseHistory(ctx.db, ctx.userId, args.exercise, args.limit ?? 10));
    },
  );

  server.registerTool(
    "get_week_summary",
    {
      title: "Week summary",
      description: "Volume, sets and workouts broken down by muscle group and equipment.",
      inputSchema: z.object({
        from: z.string().optional().describe("YYYY-MM-DD"),
        to: z.string().optional().describe("YYYY-MM-DD"),
      }),
    },
    async (args) => {
      ensureScope(ctx, READ_SCOPE);
      return safe(() => getWeekSummary(ctx.db, ctx.userId, args));
    },
  );

  // ------------------------------------------------------------------ writing
  server.registerTool(
    "log_workout",
    {
      title: "Log workout",
      description:
        "Create a workout with exercises and sets. request_id is required and makes retries safe.",
      inputSchema: z.object({
        request_id: z.string(),
        date: z.string().optional().describe("YYYY-MM-DD; defaults to today in the timezone"),
        note: z.string().optional(),
        exercises: z
          .array(
            z.object({
              exercise: z.string().describe("id or name"),
              sets: z
                .array(z.object({ weight: z.number().min(0).max(500), reps: z.number().int().min(1).max(100) }))
                .min(1),
            }),
          )
          .min(1),
      }),
    },
    async (args) => {
      ensureScope(ctx, WRITE_SCOPE);
      return safe(() =>
        write(ctx, "log_workout", args.request_id, async () => {
          const response = await logWorkout(ctx.db, ctx.userId, args);
          await recordAudit(ctx.db, {
            userId: ctx.userId,
            clientId: ctx.clientId,
            tool: "log_workout",
            args,
            resultSummary: `workout ${response.workout.workout.id}`,
            before: null,
            after: { kind: "workout", workout: response.workout },
          });
          return response;
        }),
      );
    },
  );

  server.registerTool(
    "append_sets",
    {
      title: "Append sets",
      description: "Append sets to an existing workout. request_id is required.",
      inputSchema: z.object({
        request_id: z.string(),
        workout_id: z.string(),
        exercise: z.string(),
        sets: z
          .array(z.object({ weight: z.number().min(0).max(500), reps: z.number().int().min(1).max(100) }))
          .min(1),
      }),
    },
    async (args) => {
      ensureScope(ctx, WRITE_SCOPE);
      return safe(() =>
        write(ctx, "append_sets", args.request_id, async () => {
          const before = await workoutSnapshot(ctx.db, ctx.userId, args.workout_id);
          const response = await appendSets(ctx.db, ctx.userId, {
            workoutId: args.workout_id,
            exercise: args.exercise,
            sets: args.sets,
          });
          await recordAudit(ctx.db, {
            userId: ctx.userId,
            clientId: ctx.clientId,
            tool: "append_sets",
            args,
            resultSummary: `workout ${args.workout_id}`,
            before: before ? { kind: "workout", workout: before } : null,
            after: { kind: "workout", workout: response.workout },
          });
          return response;
        }),
      );
    },
  );

  server.registerTool(
    "update_set",
    {
      title: "Update set",
      description: "Update a set's weight and/or reps. request_id is required.",
      inputSchema: z.object({
        request_id: z.string(),
        set_id: z.string(),
        weight: z.number().min(0).max(500).optional(),
        reps: z.number().int().min(1).max(100).optional(),
      }),
    },
    async (args) => {
      ensureScope(ctx, WRITE_SCOPE);
      return safe(() =>
        write(ctx, "update_set", args.request_id, async () => {
          const before = await setSnapshot(ctx.db, ctx.userId, args.set_id);
          const response = await updateSet(ctx.db, ctx.userId, {
            setId: args.set_id,
            weight: args.weight,
            reps: args.reps,
          });
          const after = await setSnapshot(ctx.db, ctx.userId, args.set_id);
          await recordAudit(ctx.db, {
            userId: ctx.userId,
            clientId: ctx.clientId,
            tool: "update_set",
            args,
            resultSummary: `set ${args.set_id}`,
            before,
            after,
          });
          return response;
        }),
      );
    },
  );

  server.registerTool(
    "delete_set",
    {
      title: "Delete set",
      description: "Soft-delete a set. request_id is required.",
      inputSchema: z.object({
        request_id: z.string(),
        set_id: z.string(),
      }),
    },
    async (args) => {
      ensureScope(ctx, WRITE_SCOPE);
      return safe(() =>
        write(ctx, "delete_set", args.request_id, async () => {
          const before = await setSnapshot(ctx.db, ctx.userId, args.set_id);
          const response = await deleteSet(ctx.db, ctx.userId, args.set_id);
          const after = await setSnapshot(ctx.db, ctx.userId, args.set_id);
          await recordAudit(ctx.db, {
            userId: ctx.userId,
            clientId: ctx.clientId,
            tool: "delete_set",
            args,
            resultSummary: `set ${args.set_id}`,
            before,
            after,
          });
          return response;
        }),
      );
    },
  );

  server.registerTool(
    "delete_workout",
    {
      title: "Delete workout",
      description:
        "Two-step deletion: without confirm_token returns a preview and a one-time token valid for 5 minutes; with the token it deletes.",
      inputSchema: z.object({
        request_id: z.string(),
        workout_id: z.string(),
        confirm_token: z.string().optional(),
      }),
    },
    async (args) => {
      ensureScope(ctx, WRITE_SCOPE);
      return safe(() =>
        write(ctx, "delete_workout", args.request_id, async () => {
          if (!args.confirm_token) {
            const preview = await workoutSnapshot(ctx.db, ctx.userId, args.workout_id);
            if (!preview) throw new ToolError("WORKOUT_NOT_FOUND", "Workout not found.");
            const confirm = await createDeleteWorkoutConfirm(ctx.db, ctx.userId, args.workout_id);
            return {
              ok: true as const,
              requires_confirmation: true as const,
              preview,
              confirm_token: confirm.token,
              expires_at: confirm.expiresAt,
              hint: "Show the preview to the user. To proceed, call delete_workout with confirm_token.",
            };
          }
          const payload = await consumeConfirmToken(
            ctx.db,
            ctx.userId,
            args.confirm_token,
            "delete_workout",
          );
          if (payload.workoutId !== args.workout_id) {
            throw new ToolError("CONFIRM_INVALID", "The token was issued for a different workout.");
          }
          const before = await workoutSnapshot(ctx.db, ctx.userId, args.workout_id);
          const response = await softDeleteWorkout(ctx.db, ctx.userId, args.workout_id);
          const after = await workoutSnapshot(ctx.db, ctx.userId, args.workout_id);
          await recordAudit(ctx.db, {
            userId: ctx.userId,
            clientId: ctx.clientId,
            tool: "delete_workout",
            args,
            resultSummary: `workout ${args.workout_id}`,
            before: before ? { kind: "workout", workout: before } : null,
            after: after ? { kind: "workout", workout: after } : null,
          });
          return {
            ok: true as const,
            requires_confirmation: false as const,
            deleted_workout_id: response.workout.workout.id,
            deleted_at: response.deleted_at,
            workout: response.workout,
          };
        }),
      );
    },
  );

  server.registerTool(
    "create_custom_exercise",
    {
      title: "Create custom exercise",
      description:
        "Create a personal exercise. muscle_group, equipment, category and target accept an id or a Russian label.",
      inputSchema: z.object({
        request_id: z.string(),
        name: z.string(),
        name_ru: z.string().optional(),
        muscle_group: z.string(),
        equipment: z.string(),
        category: z.string().optional(),
        target: z.string().optional(),
        instructions: z.array(z.string()).optional(),
      }),
    },
    async (args) => {
      ensureScope(ctx, WRITE_SCOPE);
      return safe(() =>
        write(ctx, "create_custom_exercise", args.request_id, async () => {
          const created = await createCustomExercise(ctx.db, ctx.userId, {
            name: args.name,
            nameRu: args.name_ru,
            muscleGroup: args.muscle_group,
            equipment: args.equipment,
            category: args.category,
            target: args.target,
            instructions: args.instructions,
          });
          await recordAudit(ctx.db, {
            userId: ctx.userId,
            clientId: ctx.clientId,
            tool: "create_custom_exercise",
            args,
            resultSummary: `exercise ${created.id}`,
            before: null,
            after: { kind: "exercise", exerciseId: created.id },
          });
          return { ok: true, exercise: created.ref };
        }),
      );
    },
  );

  server.registerTool(
    "set_profile",
    {
      title: "Profile settings",
      description: "Update experience, mode, workout count, focus groups or timezone.",
      inputSchema: z.object({
        request_id: z.string(),
        experience: z.enum(["beginner", "intermediate", "advanced"]).optional(),
        mode: z.enum(["growth", "maintain"]).optional(),
        days_per_week: z.number().int().min(2).max(6).optional(),
        focus_groups: z.array(z.string()).max(3).optional(),
        timezone: z.string().optional(),
      }),
    },
    async (args) => {
      ensureScope(ctx, WRITE_SCOPE);
      return safe(() =>
        write(ctx, "set_profile", args.request_id, async () => {
          const before = await profileSnapshot(ctx.db, ctx.userId);
          const profile = await updateProfile(ctx.db, ctx.userId, args);
          await recordAudit(ctx.db, {
            userId: ctx.userId,
            clientId: ctx.clientId,
            tool: "set_profile",
            args,
            resultSummary: "profile",
            before,
            after: { kind: "profile", profile },
          });
          return { ok: true, profile };
        }),
      );
    },
  );

  server.registerTool(
    "undo_last_change",
    {
      title: "Undo last change",
      description: "Roll back the last write made through MCP. request_id is required.",
      inputSchema: z.object({ request_id: z.string() }),
    },
    async (args) => {
      ensureScope(ctx, WRITE_SCOPE);
      return safe(() => write(ctx, "undo_last_change", args.request_id, () => undoLastChange(ctx.db, ctx.userId)));
    },
  );
}
