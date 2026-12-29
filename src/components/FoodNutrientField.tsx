import { Input } from '@/components/ui/input';
import type { FoodUnit } from '../lib/types';
import {
  FOOD_NUTRIENT_KEYS,
  nutrientBasisShort,
  nutrientLabel,
  type FoodNutrientKey,
} from '../lib/nutrition';
import { useI18n } from '../lib/i18n';

interface FoodNutrientFieldProps {
  nutrient: FoodNutrientKey;
  unit: FoodUnit;
  value: string;
  onChange: (value: string) => void;
}

export function FoodNutrientField({
  nutrient,
  unit,
  value,
  onChange,
}: FoodNutrientFieldProps) {
  const { t } = useI18n();
  return (
    <label className="block">
      <span className="text-xs font-medium text-quiet">{nutrientLabel(nutrient)}</span>
      <div className="relative mt-1">
        <Input
          value={value}
          onChange={(event) => onChange(event.target.value)}
          inputMode="decimal"
          placeholder={t('foods.nutritionPlaceholder')}
          className="h-11 rounded-xl border-border bg-secondary pr-24 tnum"
        />
        <span className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-[10px] font-medium text-quiet tnum">
          {nutrientBasisShort(nutrient, unit)}
        </span>
      </div>
    </label>
  );
}

interface FoodNutrientFieldsProps {
  unit: FoodUnit;
  values: Record<FoodNutrientKey, string>;
  onChange: (nutrient: FoodNutrientKey, value: string) => void;
  showHint?: boolean;
}

export function FoodNutrientFields({
  unit,
  values,
  onChange,
  showHint = false,
}: FoodNutrientFieldsProps) {
  const { t } = useI18n();
  return (
    <div>
      <div className="grid grid-cols-2 gap-2">
        {FOOD_NUTRIENT_KEYS.map((nutrient) => (
          <FoodNutrientField
            key={nutrient}
            nutrient={nutrient}
            unit={unit}
            value={values[nutrient]}
            onChange={(value) => onChange(nutrient, value)}
          />
        ))}
      </div>
      {showHint ? (
        <p className="mt-1.5 text-[11px] leading-relaxed text-quiet">
          {t('foods.nutritionHint')}
        </p>
      ) : null}
    </div>
  );
}
