import { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { ResponsiveSheet } from '@/components/ui/responsive-sheet';
import { saveProfile } from '../lib/profile';
import { EXPERIENCE_LABELS, GOAL_LABELS } from '../lib/training';
import type { ExperienceLevel, TrainingGoal, UserProfile } from '../lib/types';
import { cn } from '../lib/utils';

interface ProfileSheetProps {
  open: boolean;
  onClose: () => void;
  profile: UserProfile;
}

const EXPERIENCE_HINTS: Record<ExperienceLevel, string> = {
  beginner: 'до года',
  intermediate: '1–3 года',
  advanced: '3+ года',
};

const GOAL_HINTS: Record<TrainingGoal, string> = {
  gain: 'профицит',
  maintain: 'норма',
  lean: 'дефицит',
};

const DAYS = [2, 3, 4, 5, 6];

export function ProfileSheet({ open, onClose, profile }: ProfileSheetProps) {
  const [weight, setWeight] = useState('');
  const [experience, setExperience] = useState<ExperienceLevel>('intermediate');
  const [goal, setGoal] = useState<TrainingGoal>('maintain');
  const [daysPerWeek, setDaysPerWeek] = useState(4);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!open) return;
    setWeight(profile.bodyWeightKg ? String(profile.bodyWeightKg).replace('.', ',') : '');
    setExperience(profile.experience);
    setGoal(profile.goal);
    setDaysPerWeek(profile.daysPerWeek);
    setError('');
  }, [open, profile]);

  const save = async () => {
    const trimmed = weight.trim();
    const parsed = trimmed ? Number(trimmed.replace(',', '.')) : undefined;
    if (
      parsed !== undefined &&
      (!Number.isFinite(parsed) || parsed < 25 || parsed > 400)
    ) {
      setError('Вес должен быть от 25 до 400 кг.');
      return;
    }

    setSaving(true);
    setError('');
    try {
      await saveProfile({
        ...profile,
        bodyWeightKg: parsed,
        experience,
        goal,
        daysPerWeek,
      });
      toast.success('Параметры сохранены.');
      onClose();
    } catch (reason) {
      toast.error(reason instanceof Error ? reason.message : 'Не удалось сохранить параметры.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <ResponsiveSheet
      open={open}
      onClose={onClose}
      title="Мои параметры"
      subtitle="Помощник подстроит цели по объёму и подсказки по восстановлению."
      footer={
        <Button className="w-full" size="lg" onClick={save} disabled={saving}>
          {saving ? 'Сохраняю…' : 'Сохранить параметры'}
        </Button>
      }
    >
      <div className="space-y-4 p-5">
        <label className="block">
          <span className="text-xs font-semibold text-ink">Вес тела, кг</span>
          <Input
            inputMode="decimal"
            value={weight}
            onChange={(event) => setWeight(event.target.value)}
            placeholder="Например, 80"
            className="mt-1.5 h-11 rounded-xl border-border bg-secondary"
          />
          <span className="mt-1 block text-[11px] leading-relaxed text-quiet">
            Необязательно. Нужен, чтобы показывать силу относительно веса тела.
          </span>
        </label>

        <fieldset>
          <legend className="text-xs font-semibold text-ink">Опыт тренировок</legend>
          <div className="mt-1.5 grid grid-cols-3 gap-1.5 rounded-xl border border-line bg-panel-2 p-1">
            {(Object.keys(EXPERIENCE_LABELS) as ExperienceLevel[]).map((value) => {
              const active = experience === value;
              return (
                <button
                  key={value}
                  type="button"
                  aria-pressed={active}
                  onClick={() => setExperience(value)}
                  className={cn(
                    'rounded-lg px-2 py-2 text-left transition-colors',
                    active ? 'bg-brand text-brand-ink' : 'text-quiet hover:text-ink',
                  )}
                >
                  <span className="block text-xs font-semibold">{EXPERIENCE_LABELS[value]}</span>
                  <span
                    className={cn(
                      'mt-0.5 block text-[10px]',
                      active ? 'text-brand-ink/70' : 'text-quiet',
                    )}
                  >
                    {EXPERIENCE_HINTS[value]}
                  </span>
                </button>
              );
            })}
          </div>
        </fieldset>

        <fieldset>
          <legend className="text-xs font-semibold text-ink">Цель</legend>
          <div className="mt-1.5 grid grid-cols-3 gap-1.5 rounded-xl border border-line bg-panel-2 p-1">
            {(Object.keys(GOAL_LABELS) as TrainingGoal[]).map((value) => {
              const active = goal === value;
              return (
                <button
                  key={value}
                  type="button"
                  aria-pressed={active}
                  onClick={() => setGoal(value)}
                  className={cn(
                    'rounded-lg px-2 py-2 text-left transition-colors',
                    active ? 'bg-brand text-brand-ink' : 'text-quiet hover:text-ink',
                  )}
                >
                  <span className="block text-xs font-semibold">{GOAL_LABELS[value]}</span>
                  <span
                    className={cn(
                      'mt-0.5 block text-[10px]',
                      active ? 'text-brand-ink/70' : 'text-quiet',
                    )}
                  >
                    {GOAL_HINTS[value]}
                  </span>
                </button>
              );
            })}
          </div>
        </fieldset>

        <fieldset>
          <legend className="text-xs font-semibold text-ink">Тренировок в неделю</legend>
          <div className="mt-1.5 grid grid-cols-5 gap-1.5">
            {DAYS.map((value) => {
              const active = daysPerWeek === value;
              return (
                <button
                  key={value}
                  type="button"
                  aria-pressed={active}
                  onClick={() => setDaysPerWeek(value)}
                  className={cn(
                    'h-10 rounded-xl border text-sm font-semibold transition-colors tnum',
                    active
                      ? 'border-brand bg-brand text-brand-ink'
                      : 'border-line bg-panel-2 text-quiet hover:text-ink',
                  )}
                >
                  {value}
                </button>
              );
            })}
          </div>
          <p className="mt-1.5 text-[11px] leading-relaxed text-quiet">
            От этого зависит недельный бюджет подходов и цели для фокусных групп.
          </p>
        </fieldset>

        {error ? (
          <p role="alert" className="text-xs font-medium text-danger">
            {error}
          </p>
        ) : null}
      </div>
    </ResponsiveSheet>
  );
}
