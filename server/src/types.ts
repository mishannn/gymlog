export interface MuscleGroupRef {
  id: string;
  label_ru: string;
}

export interface EquipmentRef {
  id: string;
  label_ru: string;
  kind: string;
}

export interface ExerciseRef {
  id: string;
  name_ru: string;
  name_en: string;
  primary_muscle_group: MuscleGroupRef;
  secondary_muscle_groups: MuscleGroupRef[];
  equipment: EquipmentRef;
  category: MuscleGroupRef;
  target: MuscleGroupRef | null;
}

export interface ExerciseCard extends ExerciseRef {
  aliases: Array<{ alias: string; locale: string }>;
  instructions_ru: string[];
  media_url: string | null;
  attribution: string | null;
  last_used: string | null;
  usage_count: number;

  pr: number;
  pr_reps: number;
  e1rm: number;
}

export interface SetInput {
  id: string;
  position?: number;
  weight: number;
  reps: number;
  createdAt?: number;
  updatedAt?: number;
}

export interface WorkoutBundleExerciseInput {
  id?: string;
  exerciseId: string;
  position?: number;
  sets: SetInput[];
}

export interface WorkoutBundleInput {
  workout: {
    id: string;
    date: string;
    startTime?: string | null;
    endTime?: string | null;
    note?: string | null;
    createdAt?: number;
    updatedAt?: number;
    deletedAt?: number | null;
  };
  exercises: WorkoutBundleExerciseInput[];
}

export interface WorkoutBundleExerciseOutput {
  id: string;
  exerciseId: string;
  position: number;
  exercise: ExerciseRef;
  volume: number;
  sets: Array<{
    id: string;
    position: number;
    weight: number;
    reps: number;
    createdAt: number;
    updatedAt: number;
    deletedAt: number | null;
  }>;
}

export interface WorkoutBundleOutput {
  workout: {
    id: string;
    date: string;
    startTime: string | null;
    endTime: string | null;
    note: string | null;
    createdAt: number;
    updatedAt: number;
    deletedAt: number | null;
    source: string;
  };
  exercises: WorkoutBundleExerciseOutput[];
}

export interface CustomExerciseOutput {
  id: string;
  datasetId?: string;
  source: "custom";
  name: string;
  nameRu: string;
  aliasRu?: string;
  category: string;
  equipment: string;
  target: string;
  muscleGroup: string;
  secondaryMuscles: string[];
  instructionStepsRu: string[];
  mediaUrl?: string;
  attribution?: string;
  isActive: boolean;
  searchText: string;
  createdAt: number;
  updatedAt: number;
  exerciseRef: ExerciseRef;
}

export interface SyncPayload {
  workouts: WorkoutBundleInput[];
  /** Workouts deleted in the SPA: the server sets deletedAt. */
  deletedWorkoutIds?: string[];
  /** Sets deleted in the SPA: the server sets deletedAt. */
  deletedSetIds?: string[];
  deletedExerciseIds?: string[];
  customExercises?: Array<{
    id: string;
    name: string;
    nameRu?: string;
    aliasRu?: string;
    category: string;
    equipment: string;
    target?: string;
    muscleGroup?: string;
    secondaryMuscles?: string[];
    instructionStepsRu?: string[];
    mediaUrl?: string;
    attribution?: string;
    isActive?: boolean;
    createdAt?: number;
    updatedAt?: number;
  }>;
}

export interface SyncResponse {
  workouts: WorkoutBundleOutput[];
  customExercises: CustomExerciseOutput[];
  syncedAt: number;
}
