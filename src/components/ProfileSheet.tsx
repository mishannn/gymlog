import { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { ResponsiveSheet } from '@/components/ui/responsive-sheet';
import { saveProfile } from '../lib/profile';
import { EXPERIENCE_LABELS, MODE_LABELS } from '../lib/training';
import type { ExperienceLevel, TrainingMode, UserProfile } from '../lib/types';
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

const MODE_HINTS: Record<TrainingMode, string> = {
  growth: 'фокус — максимум, остальным — база',
  maintain: 'всем — сохранить мышцы',
};

const DAYS = [2, 3, 4, 5, 6];

export function ProfileSheet({ open, onClose, profile }: ProfileSheetProps) {
  const [experience, setExperience] = useState<ExperienceLevel>('intermediate');
  const [mode, setMode] = useState<TrainingMode>('growth');
  const [daysPerWeek, setDaysPerWeek] = useState(4);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!open) return;
    setExperience(profile.experience);
    setMode(profile.mode);
    setDaysPerWeek(profile.daysPerWeek);
  }, [open, profile]);

  const save = async () => {
    setSaving(true);
    try {
      await saveProfile({
        ...profile,
        experience,
        mode,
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
      subtitle="Только твой дневник и настройки: объём, восстановление и динамика — без внешних нормативов."
      footer={
        <Button className="w-full" size="lg" onClick={save} disabled={saving}>
          {saving ? 'Сохраняю…' : 'Сохранить параметры'}
        </Button>
      }
    >
      <div className="space-y-4 p-5">
        <div className="rounded-xl border border-line bg-panel-2/60 px-3 py-2.5 text-[11px] leading-relaxed text-quiet">
          Помощник не сравнивает тебя с таблицами силы. Он смотрит на подходы, повторения,
          прогресс и время восстановления.
        </div>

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
          <legend className="text-xs font-semibold text-ink">Режим</legend>
          <div className="mt-1.5 grid grid-cols-2 gap-1.5 rounded-xl border border-line bg-panel-2 p-1">
            {(Object.keys(MODE_LABELS) as TrainingMode[]).map((value) => {
              const active = mode === value;
              return (
                <button
                  key={value}
                  type="button"
                  aria-pressed={active}
                  onClick={() => setMode(value)}
                  className={cn(
                    'rounded-lg px-2.5 py-2 text-left transition-colors',
                    active ? 'bg-brand text-brand-ink' : 'text-quiet hover:text-ink',
                  )}
                >
                  <span className="block text-xs font-semibold">{MODE_LABELS[value]}</span>
                  <span
                    className={cn(
                      'mt-0.5 block text-[10px]',
                      active ? 'text-brand-ink/70' : 'text-quiet',
                    )}
                  >
                    {MODE_HINTS[value]}
                  </span>
                </button>
              );
            })}
          </div>
          <p className="mt-1.5 text-[11px] leading-relaxed text-quiet">
            Жиросжигание не нужно выбирать отдельно: для сохранения мышц подходит поддержание.
          </p>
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
      </div>
    </ResponsiveSheet>
  );
}
