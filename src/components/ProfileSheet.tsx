import { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { ResponsiveSheet } from '@/components/ui/responsive-sheet';
import { saveProfile } from '../lib/profile';
import { experienceLabel, modeLabel } from '../lib/training';
import type { ExperienceLevel, TrainingMode, UserProfile } from '../lib/types';
import { cn } from '../lib/utils';
import { useI18n } from '../lib/i18n';

interface ProfileSheetProps {
  open: boolean;
  onClose: () => void;
  profile: UserProfile;
}

const DAYS = [2, 3, 4, 5, 6];

export function ProfileSheet({ open, onClose, profile }: ProfileSheetProps) {
  const { t } = useI18n();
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
      toast.success(t('profile.saved'));
      onClose();
    } catch (reason) {
      toast.error(reason instanceof Error ? reason.message : t('profile.saveError'));
    } finally {
      setSaving(false);
    }
  };

  return (
    <ResponsiveSheet
      open={open}
      onClose={onClose}
      title={t('profile.title')}
      subtitle={t('profile.subtitle')}
      footer={
        <Button className="w-full" size="lg" onClick={save} disabled={saving}>
          {saving ? t('profile.saving') : t('profile.save')}
        </Button>
      }
    >
      <div className="space-y-4 p-5">
        <div className="rounded-xl border border-line bg-panel-2/60 px-3 py-2.5 text-[11px] leading-relaxed text-quiet">
          {t('profile.intro')}
        </div>

        <fieldset>
          <legend className="text-xs font-semibold text-ink">{t('profile.experience')}</legend>
          <div className="mt-1.5 grid grid-cols-3 gap-1.5 rounded-xl border border-line bg-panel-2 p-1">
            {(['beginner', 'intermediate', 'advanced'] as ExperienceLevel[]).map((value) => {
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
                  <span className="block text-xs font-semibold">{experienceLabel(value)}</span>
                  <span
                    className={cn(
                      'mt-0.5 block text-[10px]',
                      active ? 'text-brand-ink/70' : 'text-quiet',
                    )}
                  >
                    {t(`profile.experience.${value}Hint` as const)}
                  </span>
                </button>
              );
            })}
          </div>
        </fieldset>

        <fieldset>
          <legend className="text-xs font-semibold text-ink">{t('profile.mode')}</legend>
          <div className="mt-1.5 grid grid-cols-2 gap-1.5 rounded-xl border border-line bg-panel-2 p-1">
            {(['growth', 'maintain'] as TrainingMode[]).map((value) => {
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
                  <span className="block text-xs font-semibold">{modeLabel(value)}</span>
                  <span
                    className={cn(
                      'mt-0.5 block text-[10px]',
                      active ? 'text-brand-ink/70' : 'text-quiet',
                    )}
                  >
                    {t(`profile.mode.${value}Hint` as const)}
                  </span>
                </button>
              );
            })}
          </div>
          <p className="mt-1.5 text-[11px] leading-relaxed text-quiet">
            {t('profile.modeHint')}
          </p>
        </fieldset>

        <fieldset>
          <legend className="text-xs font-semibold text-ink">{t('profile.days')}</legend>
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
            {t('profile.daysHint')}
          </p>
        </fieldset>
      </div>
    </ResponsiveSheet>
  );
}
