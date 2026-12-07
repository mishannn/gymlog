import type { UserState } from "../../lib/approval";

export interface AdminStats {
  users: number;
  pending: number;
  active: number;
  banned: number;
  admins: number;
  workouts: number;
  deletedWorkouts: number;
}

export interface AdminUserView {
  id: string;
  email: string;
  name: string;
  role: string | null;
  banned: boolean | null;
  banReason: string | null;
  state: UserState;
  createdAt: number | Date | null;
  requestedAt?: number | null;
  reviewedAt?: number | null;
}

export interface AdminAuditView {
  id: string;
  actorEmail: string | null;
  action: string;
  targetType: string;
  targetId: string | null;
  createdAt: number | Date;
  detail: string | null;
}

export interface AdminWorkoutView {
  id: string;
  date: string;
  note: string | null;
  source: string;
  createdAt: number;
  updatedAt: number;
  deletedAt: number | null;
  userEmail: string;
  userName: string;
}

export interface AdminSetView {
  id: string;
  position: number;
  weight: number;
  reps: number;
  deletedAt: number | Date | null;
}

export interface AdminExerciseView {
  entryId: string;
  exerciseId: string;
  name: string;
  nameRu: string;
  position: number;
  sets: AdminSetView[];
}
