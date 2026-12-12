import { and, eq, inArray, sql } from "drizzle-orm";
import { runAtomic, type GymlogDb } from "../db";
import {
  exerciseAliases,
  exerciseCategories,
  exerciseSecondaryMuscleGroups,
  exerciseTargets,
  exercises,
  equipment,
  muscleGroups,
} from "../db/schema";
import {
  buildSearchText,
  CATEGORY_LABELS,
  CATEGORY_ORDER,
  type DatasetExercise,
  EQUIPMENT_KINDS,
  EQUIPMENT_LABELS,
  EQUIPMENT_ORDER,
  getAlias,
  MUSCLE_GROUPS,
  normalizeText,
  resolveExerciseMuscleGroup,
  secondaryMuscleGroups,
  TARGET_LABELS,
} from "./reference";

const MEDIA_BASE = "https://cdn.jsdelivr.net/gh/hasaneyldrm/exercises-dataset@main/";

export const KNOWN_TARGETS = [
  "abs",
  "quads",
  "pectorals",
  "lats",
  "delts",
  "glutes",
  "hamstrings",
  "calves",
  "biceps",
  "triceps",
  "forearms",
  "traps",
  "spine",
  "upper back",
  "levator scapulae",
  "serratus anterior",
  "adductors",
  "abductors",
  "cardiovascular system",
];

const MUSCLE_LABELS_EN: Record<string, string> = {
  chest: "Chest",
  back: "Back",
  shoulders: "Shoulders",
  biceps: "Biceps",
  triceps: "Triceps",
  forearms: "Forearms",
  core: "Core",
  quads: "Quads",
  hamstrings: "Hamstrings",
  glutes: "Glutes",
  calves: "Calves",
};

function capitalizeWords(value: string) {
  return value.replace(/(^|[\s-])([a-z])/g, (_match, sep: string, char: string) => sep + char.toUpperCase());
}

export async function seedReference(db: GymlogDb, targets: string[] = KNOWN_TARGETS) {
  for (const [index, group] of MUSCLE_GROUPS.entries()) {
    await db
      .insert(muscleGroups)
      .values({
        id: group.id,
        labelRu: group.label,
        labelEn: MUSCLE_LABELS_EN[group.id] ?? capitalizeWords(group.id),
        hintRu: group.hint,
        sortOrder: index + 1,
        growthBase: group.growthBase,
        sizeWeight: group.sizeWeight,
      })
      .onConflictDoUpdate({
        target: muscleGroups.id,
        set: {
          labelRu: sql`excluded.label_ru`,
          labelEn: sql`excluded.label_en`,
          hintRu: sql`excluded.hint_ru`,
          sortOrder: sql`excluded.sort_order`,
          growthBase: sql`excluded.growth_base`,
          sizeWeight: sql`excluded.size_weight`,
        },
      });
  }

  for (const [index, id] of EQUIPMENT_ORDER.entries()) {
    await db
      .insert(equipment)
      .values({
        id,
        labelRu: EQUIPMENT_LABELS[id] ?? capitalizeWords(id),
        labelEn: capitalizeWords(id),
        kind: EQUIPMENT_KINDS[id] ?? "other",
        sortOrder: index + 1,
      })
      .onConflictDoUpdate({
        target: equipment.id,
        set: {
          labelRu: sql`excluded.label_ru`,
          labelEn: sql`excluded.label_en`,
          kind: sql`excluded.kind`,
          sortOrder: sql`excluded.sort_order`,
        },
      });
  }

  for (const [index, id] of CATEGORY_ORDER.entries()) {
    await db
      .insert(exerciseCategories)
      .values({
        id,
        labelRu: CATEGORY_LABELS[id] ?? capitalizeWords(id),
        labelEn: capitalizeWords(id),
        sortOrder: index + 1,
      })
      .onConflictDoUpdate({
        target: exerciseCategories.id,
        set: {
          labelRu: sql`excluded.label_ru`,
          labelEn: sql`excluded.label_en`,
          sortOrder: sql`excluded.sort_order`,
        },
      });
  }

  const uniqueTargets = [...new Set(targets)].sort();
  for (const id of uniqueTargets) {
    await db
      .insert(exerciseTargets)
      .values({
        id,
        labelRu: TARGET_LABELS[id] ?? capitalizeWords(id),
        labelEn: capitalizeWords(id),
      })
      .onConflictDoUpdate({
        target: exerciseTargets.id,
        set: {
          labelRu: sql`excluded.label_ru`,
          labelEn: sql`excluded.label_en`,
        },
      });
  }
}

export interface SeedStats {
  exercises: number;
  aliases: number;
  secondary: number;
  chunks: number;
}

export async function seedDataset(db: GymlogDb, dataset: DatasetExercise[]): Promise<SeedStats> {
  const targets = [...new Set(dataset.map((item) => item.target).filter(Boolean))];
  await seedReference(db, [...new Set([...targets, ...KNOWN_TARGETS])]);

  const knownEquipment = new Set<string>(EQUIPMENT_ORDER);
  const knownCategories = new Set<string>(CATEGORY_ORDER);
  const knownTargets = new Set(targets);
  let aliases = 0;
  let secondary = 0;
  let chunks = 0;
  const now = Date.now();

  for (let offset = 0; offset < dataset.length; offset += 25) {
    const chunk = dataset.slice(offset, offset + 25);
    chunks += 1;
    const rows = chunk.map((item) => {
      const aliasRu = getAlias(item.name);
      const nameRu = (item.name_ru ?? item.name).trim();
      const primary = resolveExerciseMuscleGroup({ ...item, aliasRu });
      const secondaryGroups = secondaryMuscleGroups(item, primary);
      const equipmentId = knownEquipment.has(item.equipment) ? item.equipment : "body weight";
      const categoryId = knownCategories.has(item.category) ? item.category : "waist";
      const targetId = knownTargets.has(item.target) ? item.target : null;
      const media = item.gif || item.image;
      return {
        id: `ds-${item.id}`,
        datasetId: item.id,
        ownerId: null,
        nameEn: item.name,
        nameRu,
        searchText: buildSearchText(item.name, nameRu, aliasRu),
        primaryMuscleGroupId: primary,
        equipmentId,
        categoryId,
        targetId,
        instructionsRu: JSON.stringify(item.steps_ru ?? []),
        mediaUrl: media ? MEDIA_BASE + media : null,
        attribution: item.attribution ?? null,
        isCustom: false,
        isActive: true,
        createdAt: now,
        updatedAt: now,
        aliasRu,
        secondaryGroups,
      };
    });

    const ids = rows.map((row) => row.id);
    // One transaction per 25 exercises. The callback is rebuilt for the
    // transaction handle because PGlite and Neon bind queries differently.
    await runAtomic(db, (tx) => {
      const statements: Array<PromiseLike<unknown>> = [
        tx
          .delete(exerciseAliases)
          .where(and(inArray(exerciseAliases.exerciseId, ids), eq(exerciseAliases.source, "dataset"))),
        tx
          .delete(exerciseSecondaryMuscleGroups)
          .where(inArray(exerciseSecondaryMuscleGroups.exerciseId, ids)),
      ];

      for (const row of rows) {
        const { aliasRu, secondaryGroups, ...values } = row;
        statements.push(
          tx
            .insert(exercises)
            .values(values)
            .onConflictDoUpdate({
              target: exercises.id,
              set: {
                datasetId: sql`excluded.dataset_id`,
                nameEn: sql`excluded.name_en`,
                nameRu: sql`excluded.name_ru`,
                searchText: sql`excluded.search_text`,
                primaryMuscleGroupId: sql`excluded.primary_muscle_group_id`,
                equipmentId: sql`excluded.equipment_id`,
                categoryId: sql`excluded.category_id`,
                targetId: sql`excluded.target_id`,
                instructionsRu: sql`excluded.instructions_ru`,
                mediaUrl: sql`excluded.media_url`,
                attribution: sql`excluded.attribution`,
                isCustom: sql`excluded.is_custom`,
                isActive: sql`excluded.is_active`,
                updatedAt: sql`excluded.updated_at`,
              },
            }),
        );
        if (aliasRu) {
          aliases += 1;
          statements.push(
            tx
              .insert(exerciseAliases)
              .values({
                id: `dsa-${row.datasetId}-ru`,
                exerciseId: row.id,
                alias: aliasRu,
                normalizedAlias: normalizeText(aliasRu),
                locale: "ru",
                userId: null,
                source: "dataset",
              })
              .onConflictDoNothing(),
          );
        }
        if (secondaryGroups.length) {
          secondary += secondaryGroups.length;
          statements.push(
            tx
              .insert(exerciseSecondaryMuscleGroups)
              .values(
                secondaryGroups.map((groupId, index) => ({
                  exerciseId: row.id,
                  muscleGroupId: groupId,
                  position: index + 1,
                })),
              )
              .onConflictDoNothing(),
          );
        }
      }
      return statements;
    });
  }

  return { exercises: dataset.length, aliases, secondary, chunks };
}
