import { Languages } from 'lucide-react';
import { cn } from '../lib/utils';
import { useI18n, type LanguagePreference } from '../lib/i18n';

export function LanguageToggle() {
  const { t, preference, systemLanguage, setLanguagePreference } = useI18n();

  const options: Array<{ value: LanguagePreference; label: string; hint: string }> = [
    {
      value: 'system',
      label: t('language.system'),
      hint: t('language.systemHint', {
        language: t(systemLanguage === 'ru' ? 'language.names.ru' : 'language.names.en'),
      }),
    },
    { value: 'en', label: t('language.english'), hint: t('language.native.en') },
    { value: 'ru', label: t('language.russian'), hint: t('language.native.ru') },
  ];

  return (
    <div
      role="group"
      aria-label={t('language.aria')}
      className="grid grid-cols-3 gap-1.5 rounded-xl border border-line bg-panel-2 p-1"
    >
      {options.map(({ value, label, hint }) => {
        const active = preference === value;
        return (
          <button
            key={value}
            type="button"
            onClick={() => setLanguagePreference(value)}
            aria-pressed={active}
            className={cn(
              'flex min-w-0 flex-col items-start gap-1 rounded-lg px-2.5 py-2 text-left transition-colors',
              active ? 'bg-brand text-brand-ink' : 'text-quiet hover:text-ink',
            )}
          >
            <span className="flex w-full items-center justify-between gap-1">
              <span className="truncate text-xs font-semibold">{label}</span>
              {value === 'system' ? <Languages size={12} className="shrink-0" /> : null}
            </span>
            <span
              className={cn(
                'truncate text-[10px] leading-tight',
                active ? 'text-brand-ink/70' : 'text-quiet',
              )}
            >
              {hint}
            </span>
          </button>
        );
      })}
    </div>
  );
}
