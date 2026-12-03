import type { ReactNode } from 'react';
import { ResponsiveSheet } from '@/components/ui/responsive-sheet';
import { useI18n } from '@/lib/i18n';

interface CoachInfoSheetProps {
  open: boolean;
  onClose: () => void;
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h3 className="text-xs font-semibold text-ink">{title}</h3>
      <div className="mt-1 text-[12px] leading-relaxed text-quiet">{children}</div>
    </section>
  );
}

export function CoachInfoSheet({ open, onClose }: CoachInfoSheetProps) {
  const { t } = useI18n();
  return (
    <ResponsiveSheet
      open={open}
      onClose={onClose}
      title={t('coach.info.title')}
      subtitle={t('coach.info.subtitle')}
    >
      <div className="space-y-4 p-5">
        <Section title={t('coach.info.window.title')}>{t('coach.info.window.body')}</Section>
        <Section title={t('coach.info.external.title')}>{t('coach.info.external.body')}</Section>
        <Section title={t('coach.info.modes.title')}>{t('coach.info.modes.body')}</Section>
        <Section title={t('coach.info.order.title')}>{t('coach.info.order.body')}</Section>
        <Section title={t('coach.info.set.title')}>{t('coach.info.set.body')}</Section>
        <Section title={t('coach.info.compound.title')}>{t('coach.info.compound.body')}</Section>
        <Section title={t('coach.info.volume.title')}>{t('coach.info.volume.body')}</Section>
        <Section title={t('coach.info.reps.title')}>{t('coach.info.reps.body')}</Section>
        <Section title={t('coach.info.budget.title')}>{t('coach.info.budget.body')}</Section>
        <Section title={t('coach.info.score.title')}>{t('coach.info.score.body')}</Section>
        <Section title={t('coach.info.increase.title')}>{t('coach.info.increase.body')}</Section>
        <Section title={t('coach.info.rest.title')}>{t('coach.info.rest.body')}</Section>
        <Section title={t('coach.info.overtraining.title')}>
          {t('coach.info.overtraining.body')}
        </Section>
        <p className="rounded-xl border border-line bg-panel-2/60 px-3 py-2.5 text-[11px] leading-relaxed text-quiet">
          {t('coach.info.disclaimer')}
        </p>
      </div>
    </ResponsiveSheet>
  );
}
