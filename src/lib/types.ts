export type ExerciseSource = 'dataset' | 'custom';

export type MuscleGroupId =
  | 'chest'
  | 'back'
  | 'shoulders'
  | 'biceps'
  | 'triceps'
  | 'forearms'
  | 'core'
  | 'quads'
  | 'hamstrings'
  | 'glutes'
  | 'calves';

export type ExperienceLevel = 'beginner' | 'intermediate' | 'advanced';

export type TrainingGoal = 'gain' | 'maintain' | 'lean';

export interface UserProfile {
  bodyWeightKg?: number;
  experience: ExperienceLevel;
  goal: TrainingGoal;
  daysPerWeek: number;
  focusGroups: MuscleGroupId[];
  /** Пользователь сохранял параметры вручную. */
  configured: boolean;
  updatedAt: number;
}

export interface Exercise {
  id: string;
  datasetId?: string;
  source: ExerciseSource;
  name: string;
  nameRu?: string;
  aliasRu?: string;
  category: string;
  equipment: string;
  target: string;
  muscleGroup?: string;
  secondaryMuscles: string[];
  instructionStepsRu: string[];
  imagePath?: string;
  gifPath?: string;
  attribution?: string;
  isActive: boolean;
  searchText: string;
  createdAt: number;
  updatedAt: number;
}

export interface Workout {
  id: string;
  /** Локальная дата тренировки в формате YYYY-MM-DD. */
  date: string;
  /** Необязательное время начала в формате HH:mm. */
  startTime?: string;
  /** Необязательное время окончания в формате HH:mm. */
  endTime?: string;
  note?: string;
  createdAt: number;
  updatedAt: number;
}

export interface WorkoutExercise {
  id: string;
  workoutId: string;
  exerciseId: string;
  position: number;
  createdAt: number;
  updatedAt: number;
}

export interface WorkoutSet {
  id: string;
  workoutId: string;
  exerciseId: string;
  position: number;
  weight: number;
  reps: number;
  createdAt: number;
  updatedAt: number;
}

export interface WorkoutImportSet {
  weight: number;
  reps: number;
}

export interface WorkoutImportExercise {
  exerciseId: string;
  sets: WorkoutImportSet[];
}

export interface WorkoutImport {
  date: string;
  startTime?: string;
  endTime?: string;
  note?: string;
  exercises: WorkoutImportExercise[];
}

export interface MetaRecord {
  key: string;
  value: number;
}

export interface AppSetting {
  key: string;
  value: unknown;
}
