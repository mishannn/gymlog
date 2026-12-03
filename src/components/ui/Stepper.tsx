import { useEffect, useState } from 'react';
import { Minus, Plus } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { cn } from '@/lib/utils';
import { getLocale, useI18n } from '@/lib/i18n';

interface StepperProps {
  value: number;
  onChange: (value: number) => void;
  step?: number;
  min?: number;
  max?: number;
  suffix?: string;
  ariaLabel: string;
  className?: string;
}

function formatValue(value: number) {
  if (Number.isInteger(value)) return String(value);
  const text = String(value);
  return getLocale() === 'ru' ? text.replace('.', ',') : text;
}

export function Stepper({
  value,
  onChange,
  step = 1,
  min = 0,
  max = 9999,
  suffix,
  ariaLabel,
  className,
}: StepperProps) {
  const { t, locale } = useI18n();
  const [draft, setDraft] = useState(() => formatValue(value));

  useEffect(() => {
    setDraft(formatValue(value));
  }, [value, locale]);

  const clamp = (next: number) => Math.min(max, Math.max(min, next));

  const commit = () => {
    const parsed = Number(draft.replace(',', '.'));
    const next = Number.isFinite(parsed) ? clamp(parsed) : value;
    onChange(next);
    setDraft(formatValue(next));
  };

  const adjust = (delta: number) => {
    onChange(clamp(value + delta));
  };

  return (
    <div
      className={cn(
        'flex items-center rounded-xl border border-border bg-secondary focus-within:border-line-strong',
        className,
      )}
    >
      <Button
        type="button"
        variant="ghost"
        size="icon-sm"
        onClick={() => adjust(-step)}
        aria-label={t('stepper.decrease', { label: ariaLabel })}
        className="my-1 ml-1 h-10 w-9 rounded-lg text-quiet hover:text-foreground"
      >
        <Minus size={15} />
      </Button>
      <div className="flex min-w-0 flex-1 items-baseline justify-center gap-1">
        <Input
          aria-label={ariaLabel}
          inputMode="decimal"
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          onBlur={commit}
          onKeyDown={(event) => {
            if (event.key === 'Enter') event.currentTarget.blur();
          }}
          className="h-10 w-12 min-w-0 border-0 bg-transparent px-0 text-center text-base font-semibold shadow-none tnum focus-visible:ring-0"
        />
        {suffix ? <span className="shrink-0 text-[11px] font-medium text-quiet">{suffix}</span> : null}
      </div>
      <Button
        type="button"
        variant="ghost"
        size="icon-sm"
        onClick={() => adjust(step)}
        aria-label={t('stepper.increase', { label: ariaLabel })}
        className="my-1 mr-1 h-10 w-9 rounded-lg text-quiet hover:text-foreground"
      >
        <Plus size={15} />
      </Button>
    </div>
  );
}
