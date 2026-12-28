import { Input } from '@/components/ui/input';
import type { FoodUnit } from '../lib/types';
import { caloriesBasisShort } from '../lib/nutrition';
import { useI18n } from '../lib/i18n';

interface FoodCaloriesFieldProps {
  unit: FoodUnit;
  value: string;
  onChange: (value: string) => void;
  showHint?: boolean;
  autoFocus?: boolean;
}

export function FoodCaloriesField({
  unit,
  value,
  onChange,
  showHint = false,
  autoFocus = false,
}: FoodCaloriesFieldProps) {
  const { t } = useI18n();
  return (
    <label className="block">
      <span className="text-xs font-medium text-quiet">{t('nutrition.calories')}</span>
      <div className="relative mt-1">
        <Input
          value={value}
          onChange={(event) => onChange(event.target.value)}
          inputMode="decimal"
          placeholder={t('foods.caloriesPlaceholder')}
          className="h-11 rounded-xl border-border bg-secondary pr-32 tnum"
          autoFocus={autoFocus}
        />
        <span className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-xs font-medium text-quiet tnum">
          {caloriesBasisShort(unit)}
        </span>
      </div>
      {showHint ? (
        <p className="mt-1.5 text-[11px] leading-relaxed text-quiet">{t('foods.caloriesHint')}</p>
      ) : null}
    </label>
  );
}
