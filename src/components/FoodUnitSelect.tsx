import type { FoodUnit } from '../lib/types';
import { FOOD_UNITS, foodUnitLabel } from '../lib/nutrition';
import { cn } from '../lib/utils';

interface FoodUnitSelectProps {
  value: FoodUnit;
  onChange: (value: FoodUnit) => void;
  className?: string;
}

export function FoodUnitSelect({ value, onChange, className }: FoodUnitSelectProps) {
  return (
    <div
      className={cn(
        'grid grid-cols-3 gap-1 rounded-xl border border-border bg-secondary p-1',
        className,
      )}
    >
      {FOOD_UNITS.map((unit) => (
        <button
          key={unit}
          type="button"
          onClick={() => onChange(unit)}
          aria-pressed={value === unit}
          className={cn(
            'h-9 rounded-lg px-2 text-xs font-semibold transition-colors',
            value === unit
              ? 'bg-panel text-ink shadow-sm'
              : 'text-quiet hover:text-ink',
          )}
        >
          {foodUnitLabel(unit)}
        </button>
      ))}
    </div>
  );
}
