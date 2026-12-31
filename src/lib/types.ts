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

export type TrainingMode = 'growth' | 'maintain';

export interface UserProfile {
  experience: ExperienceLevel;
  mode: TrainingMode;
  daysPerWeek: number;
  focusGroups: MuscleGroupId[];
  /** The user saved the parameters manually. */
  configured: boolean;
  updatedAt: number;
}

export interface Exercise {
  id: string;
  datasetId?: string;
  source: ExerciseSource;
  /** Common records are a one-way replica of the server catalog. */
  scope?: 'common' | 'personal';
  /** Account that owns a synchronized personal record. */
  syncOwner?: string;
  name: string;
  nameRu?: string;
  aliasRu?: string;
  category: string;
  equipment: string;
  target: string;
  muscleGroup?: string;
  secondaryMuscles: string[];
  instructionStepsEn: string[];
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
  /** Local workout date in YYYY-MM-DD format. */
  date: string;
  /** Optional start time in HH:mm format. */
  startTime?: string;
  /** Optional end time in HH:mm format. */
  endTime?: string;
  note?: string;
  createdAt: number;
  updatedAt: number;
}

export interface ExerciseSnapshot {
  id: string;
  name: string;
  nameRu?: string;
  aliasRu?: string;
  category: string;
  equipment: string;
  target: string;
  muscleGroup?: string;
  secondaryMuscles: string[];
  searchText?: string;
}

export interface WorkoutExercise {
  id: string;
  workoutId: string;
  exerciseId: string;
  position: number;
  /** Name and classification captured when the exercise was added. */
  exerciseSnapshot?: ExerciseSnapshot;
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

export type FoodUnit = 'g' | 'ml' | 'pcs';

export type MealType = 'breakfast' | 'lunch' | 'dinner' | 'snack';

export interface FoodNutrients {
  /**
   * Optional values for the default unit: calories are kcal and macros are
   * grams per 100 g/ml for g/ml, or per piece for pcs.
   */
  calories?: number;
  protein?: number;
  fat?: number;
  carbs?: number;
}

export interface FoodItem extends FoodNutrients {
  id: string;
  name: string;
  normalizedName: string;
  defaultUnit: FoodUnit;
  /** Common records are read-only replicas; personal records sync both ways. */
  scope?: 'common' | 'personal';
  /** Account that owns a synchronized personal record. */
  syncOwner?: string;
  isActive: boolean;
  createdAt: number;
  updatedAt: number;
}

export interface FoodSnapshot extends FoodNutrients {
  id: string;
  name: string;
  normalizedName: string;
  defaultUnit: FoodUnit;
}

export interface Meal {
  id: string;
  /** Local meal date in YYYY-MM-DD format. */
  date: string;
  /** Optional time in HH:mm format. */
  time?: string;
  mealType: MealType;
  note?: string;
  createdAt: number;
  updatedAt: number;
}

export interface MealItem {
  id: string;
  mealId: string;
  foodItemId: string;
  position: number;
  amount: number;
  unit: FoodUnit;
  /** Food values captured when the item was added, so history stays stable. */
  foodSnapshot?: FoodSnapshot;
  createdAt: number;
  updatedAt: number;
}

export interface MetaRecord {
  key: string;
  value: number;
}

export interface AppSetting {
  key: string;
  value: unknown;
}
