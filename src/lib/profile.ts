import { db } from './db';
import { MAX_FOCUS_GROUPS, isMuscleGroupId } from './muscles';
import type { ExperienceLevel, MuscleGroupId, TrainingMode, UserProfile } from './types';

export const PROFILE_KEY = 'profile';

export const DEFAULT_PROFILE: UserProfile = {
  experience: 'intermediate',
  mode: 'growth',
  daysPerWeek: 4,
  focusGroups: [],
  configured: false,
  updatedAt: 0,
};

const EXPERIENCE_LEVELS: ExperienceLevel[] = ['beginner', 'intermediate', 'advanced'];
const TRAINING_MODES: TrainingMode[] = ['growth', 'maintain'];

function clampDays(value: unknown) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return DEFAULT_PROFILE.daysPerWeek;
  return Math.min(6, Math.max(2, Math.round(value)));
}

export function normalizeProfile(value: unknown): UserProfile {
  if (!value || typeof value !== 'object') return { ...DEFAULT_PROFILE, focusGroups: [] };
  const record = value as Partial<UserProfile>;
  const focusGroups = Array.isArray(record.focusGroups)
    ? [
        ...new Set(
          record.focusGroups.filter(
            (id): id is MuscleGroupId => typeof id === 'string' && isMuscleGroupId(id),
          ),
        ),
      ].slice(0, MAX_FOCUS_GROUPS)
    : [];

  return {
    experience: EXPERIENCE_LEVELS.includes(record.experience as ExperienceLevel)
      ? (record.experience as ExperienceLevel)
      : DEFAULT_PROFILE.experience,
    mode: TRAINING_MODES.includes(record.mode as TrainingMode)
      ? (record.mode as TrainingMode)
      : DEFAULT_PROFILE.mode,
    daysPerWeek: clampDays(record.daysPerWeek),
    focusGroups,
    configured: record.configured === true,
    updatedAt:
      typeof record.updatedAt === 'number' && Number.isFinite(record.updatedAt)
        ? record.updatedAt
        : 0,
  };
}

export async function saveProfile(profile: UserProfile) {
  const next = normalizeProfile({ ...profile, configured: true, updatedAt: Date.now() });
  await db.settings.put({ key: PROFILE_KEY, value: next });
  return next;
}

export type FocusToggleResult = 'added' | 'removed' | 'limit';

export async function toggleFocusGroup(groupId: MuscleGroupId) {
  return db.transaction('rw', db.settings, async (): Promise<FocusToggleResult> => {
    const record = await db.settings.get(PROFILE_KEY);
    const current = normalizeProfile(record?.value);
    const active = current.focusGroups.includes(groupId);
    if (!active && current.focusGroups.length >= MAX_FOCUS_GROUPS) return 'limit';
    const focusGroups = active
      ? current.focusGroups.filter((id) => id !== groupId)
      : [...current.focusGroups, groupId];
    await db.settings.put({
      key: PROFILE_KEY,
      value: { ...current, focusGroups, updatedAt: Date.now() },
    });
    return active ? 'removed' : 'added';
  });
}
