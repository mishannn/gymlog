import { db } from './db';
import { addWorkoutToHistory } from './repo';
import type { Workout, WorkoutExercise, WorkoutSet } from './types';
import { formatTimeValue, toDateKey } from './utils';

interface ProgramItem {
  datasetId: string;
  base: number;
  step: number;
  reps: [number, number, number];
}

const PROGRAM_A: ProgramItem[] = [
  // Жим лёжа специально стоит на месте: так демо показывает совет «пора добавить вес».
  { datasetId: '0025', base: 65, step: 0, reps: [8, 8, 7] },
  { datasetId: '0047', base: 45, step: 2.5, reps: [10, 9, 8] },
  { datasetId: '0091', base: 35, step: 2.5, reps: [10, 8, 8] },
  { datasetId: '0334', base: 8, step: 1, reps: [12, 12, 12] },
  { datasetId: '0241', base: 25, step: 2.5, reps: [12, 12, 10] },
  { datasetId: '0294', base: 12, step: 1, reps: [12, 10, 10] },
];

const PROGRAM_B: ProgramItem[] = [
  { datasetId: '0043', base: 80, step: 5, reps: [8, 8, 6] },
  { datasetId: '0085', base: 60, step: 5, reps: [8, 8, 8] },
  { datasetId: '1409', base: 60, step: 5, reps: [10, 10, 10] },
  { datasetId: '0027', base: 50, step: 2.5, reps: [10, 8, 8] },
  { datasetId: '0652', base: 0, step: 0, reps: [8, 7, 6] },
  { datasetId: '0585', base: 40, step: 2.5, reps: [12, 12, 12] },
  { datasetId: '0213', base: 40, step: 2.5, reps: [12, 10, 10] },
];

const DAY_OFFSETS = [25, 23, 18, 16, 11, 9, 4, 2];

export async function generateDemoData() {
  const datasetExercises = await db.exercises.where('source').equals('dataset').toArray();
  if (!datasetExercises.length) {
    throw new Error('Каталог упражнений ещё не загружен');
  }
  const byDatasetId = new Map(
    datasetExercises
      .filter((exercise) => exercise.datasetId)
      .map((exercise) => [exercise.datasetId!, exercise]),
  );

  for (let i = 0; i < DAY_OFFSETS.length; i += 1) {
    const program = i % 2 === 0 ? PROGRAM_A : PROGRAM_B;
    const week = Math.floor(i / 2);
    const date = new Date();
    date.setDate(date.getDate() - DAY_OFFSETS[i]);
    date.setHours(19, 10 + (i % 2) * 5, 0, 0);
    const startedAt = date.getTime();
    const durationMinutes = 58 + ((i * 7) % 18);
    const now = Date.now();

    const workout: Workout = {
      id: crypto.randomUUID(),
      date: toDateKey(date),
      startTime: formatTimeValue(date),
      endTime: formatTimeValue(new Date(startedAt + durationMinutes * 60000)),
      note: i === DAY_OFFSETS.length - 1 ? 'Самочувствие хорошее, движения идут легко.' : undefined,
      createdAt: startedAt,
      updatedAt: now,
    };

    const entries: WorkoutExercise[] = [];
    const sets: WorkoutSet[] = [];

    program.forEach((item, index) => {
      const exercise = byDatasetId.get(item.datasetId);
      if (!exercise) return;

      entries.push({
        id: crypto.randomUUID(),
        workoutId: workout.id,
        exerciseId: exercise.id,
        position: index + 1,
        createdAt: startedAt,
        updatedAt: now,
      });

      const weight = Math.round((item.base + week * item.step) * 2) / 2;
      item.reps.forEach((reps, setIndex) => {
        sets.push({
          id: crypto.randomUUID(),
          workoutId: workout.id,
          exerciseId: exercise.id,
          position: setIndex + 1,
          weight,
          reps,
          createdAt: startedAt + (setIndex + index * 3) * 180000,
          updatedAt: now,
        });
      });
    });

    await addWorkoutToHistory(workout, entries, sets);
  }

  return DAY_OFFSETS.length;
}
