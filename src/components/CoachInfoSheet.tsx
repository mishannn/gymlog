import type { ReactNode } from 'react';
import { ResponsiveSheet } from '@/components/ui/responsive-sheet';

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
  return (
    <ResponsiveSheet
      open={open}
      onClose={onClose}
      title="Как считается уровень"
      subtitle="Прозрачно: только твой дневник и твои параметры."
    >
      <div className="space-y-4 p-5">
        <Section title="Окно анализа">
          Последние 28 дней. Уровень и советы пересчитываются после каждой тренировки.
        </Section>
        <Section title="Что такое подход">
          Рабочий подход даёт 1 балл целевой мышце. Вторичные мышцы получают 0,35 балла —
          поэтому тяга или жим тоже понемногу засчитываются в руки и плечи.
        </Section>
        <Section title="Цель по объёму">
          Для роста ориентир зависит от опыта и группы: например, у среднего атлета грудь — около
          14 подходов в неделю, бицепс — 10, предплечья — 6. Фокусные группы получают больше
          объёма, остальные — поддержку.
        </Section>
        <Section title="Недельный бюджет">
          Число тренировок умножается на 14–18 рабочих подходов. Помощник делит этот бюджет между
          группами: фокусным даёт больше, остальным — необходимый минимум на поддержку.
        </Section>
        <Section title="Оценка 0–100">
          55% — недельный объём относительно цели роста, 20% — частота тренировок группы, 25% —
          прогресс весов и повторений. Это не абсолютная сила, а уровень тренировочного стимула.
          Шкала: Старт &lt; 35, База 35–54, Рабочий 55–69, Хороший 70–84, Сильный 85+.
        </Section>
        <Section title="Когда повышать вес">
          Когда верхняя граница повторений закрыта две тренировки подряд на одном весе. Шаг:
          2,5 кг для верха, 5 кг для ног, 2 кг для гантелей.
        </Section>
        <Section title="Когда отдыхать">
          После 3+ эффективных подходов на группу — минимум 48 часов до следующей тяжёлой
          тренировки этой группы.
        </Section>
        <p className="rounded-xl border border-line bg-panel-2/60 px-3 py-2.5 text-[11px] leading-relaxed text-quiet">
          Помощник — не тренер и не врач. Он опирается на записи в дневнике; при боли, травме или
          сомнениях лучше обратиться к специалисту.
        </p>
      </div>
    </ResponsiveSheet>
  );
}
