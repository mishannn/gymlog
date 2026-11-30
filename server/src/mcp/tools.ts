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
      title: "Словарь упражнений",
      description:
        "Вернуть все группы мышц, снаряды, категории и цели с количеством упражнений. Вызывай первым, если не знаешь id для search_exercises.",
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
      title: "Группы мышц",
      description:
        "Список 11 канонических групп мышц. include_counts=true добавляет число упражнений.",
      inputSchema: z.object({
        include_counts: z.boolean().optional().describe("Добавить exercise_count"),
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
      title: "Снаряды",
      description:
        "Список снарядов с русскими подписями. kind фильтрует free_weight, machine, bodyweight, cardio, other.",
      inputSchema: z.object({
        kind: z
          .enum(["free_weight", "machine", "bodyweight", "cardio", "other"])
          .optional()
          .describe("Тип снаряда"),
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
      title: "Категории упражнений",
      description: "Список 10 категорий датасета с русскими подписями.",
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
      title: "Поиск упражнений",
      description:
        "Найти упражнения по названию и/или фильтрам. Фильтры принимают id или русскую подпись. Сначала вызови get_exercise_facets, если не знаешь id группы или снаряда.",
      inputSchema: z.object({
        query: z.string().optional().describe("Название на русском или английском"),
        muscle_group: z.string().optional().describe("id или русская подпись группы"),
        equipment: z.string().optional().describe("id или русская подпись снаряда"),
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
      title: "Карточка упражнения",
      description:
        "Полная карточка: инструкция, медиа, все группы, история, PR и e1RM. Используй после search_exercises.",
      inputSchema: z.object({
        exercise_id: z.string().optional(),
        name: z.string().optional(),
      }),
    },
    async (args) => {
      ensureScope(ctx, READ_SCOPE);
      return safe(async () => {
        const value = args.exercise_id ?? args.name;
        if (!value) throw new ToolError("INVALID_INPUT", "Укажи exercise_id или name.");
        const card = await getExerciseCard(ctx.db, ctx.userId, value);
        return { ok: true, exercise: card };
      });
    },
  );

  // ------------------------------------------------------------------ reading
  server.registerTool(
    "get_context",
    {
      title: "Контекст пользователя",
      description:
        "Профиль, локальная дата, итоги недели и последняя тренировка. Вызывай в начале диалога.",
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
      title: "Тренировка",
      description: "Тренировка с упражнениями и подходами по id или дате (YYYY-MM-DD).",
      inputSchema: z.object({
        id: z.string().optional(),
        date: z.string().optional().describe("YYYY-MM-DD"),
      }),
    },
    async (args) => {
      ensureScope(ctx, READ_SCOPE);
      return safe(async () => {
        if (!args.id && !args.date) {
          throw new ToolError("INVALID_INPUT", "Укажи id или date.");
        }
        const workout = await getWorkout(ctx.db, ctx.userId, args);
        return { ok: true, workout };
      });
    },
  );

  server.registerTool(
    "list_workouts",
    {
      title: "История тренировок",
      description: "Сводки тренировок за период. Возвращает упражнения как ExerciseRef без дублей.",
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
      title: "История упражнения",
      description:
        "История одного упражнения: PR, e1RM, сессии. Для инструкции и GIF используй get_exercise.",
      inputSchema: z.object({
        exercise: z.string().describe("id или название"),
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
      title: "Итоги недели",
      description: "Объём, подходы и тренировки с разбивкой по группам мышц и снарядам.",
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
      title: "Записать тренировку",
      description:
        "Создать тренировку с упражнениями и подходами. request_id обязателен и делает повтор безопасным.",
      inputSchema: z.object({
        request_id: z.string(),
        date: z.string().optional().describe("YYYY-MM-DD; по умолчанию сегодня в таймзоне"),
        note: z.string().optional(),
        exercises: z
          .array(
            z.object({
              exercise: z.string().describe("id или название"),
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
      title: "Добавить подходы",
      description: "Добавить подходы к существующей тренировке. request_id обязателен.",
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
      title: "Изменить подход",
      description: "Обновить вес и/или повторения подхода. request_id обязателен.",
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
      title: "Удалить подход",
      description: "Мягко удалить подход. request_id обязателен.",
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
      title: "Удалить тренировку",
      description:
        "Удаление в два шага: без confirm_token вернёт preview и одноразовый токен на 5 минут; с токеном удалит.",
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
            if (!preview) throw new ToolError("WORKOUT_NOT_FOUND", "Тренировка не найдена.");
            const confirm = await createDeleteWorkoutConfirm(ctx.db, ctx.userId, args.workout_id);
            return {
              ok: true as const,
              requires_confirmation: true as const,
              preview,
              confirm_token: confirm.token,
              expires_at: confirm.expiresAt,
              hint: "Покажи preview пользователю. Для выполнения вызови delete_workout с confirm_token.",
            };
          }
          const payload = await consumeConfirmToken(
            ctx.db,
            ctx.userId,
            args.confirm_token,
            "delete_workout",
          );
          if (payload.workoutId !== args.workout_id) {
            throw new ToolError("CONFIRM_INVALID", "Токен выдан для другой тренировки.");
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
      title: "Своё упражнение",
      description:
        "Создать личное упражнение. muscle_group, equipment, category и target принимают id или русскую подпись.",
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
      title: "Настройки профиля",
      description: "Обновить опыт, режим, число тренировок, фокусные группы или таймзону.",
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
      title: "Отменить последнее изменение",
      description: "Откатить последнюю запись, сделанную через MCP. request_id обязателен.",
      inputSchema: z.object({ request_id: z.string() }),
    },
    async (args) => {
      ensureScope(ctx, WRITE_SCOPE);
      return safe(() => write(ctx, "undo_last_change", args.request_id, () => undoLastChange(ctx.db, ctx.userId)));
    },
  );
}
