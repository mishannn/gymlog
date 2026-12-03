import { Monitor, Moon, Sun, type LucideIcon } from 'lucide-react';
import { cn } from '../lib/utils';
import { useTheme, type ThemeChoice } from '../lib/theme';
import { useI18n } from '../lib/i18n';

export function ThemeToggle({ compact = false }: { compact?: boolean }) {
  const [theme, setTheme] = useTheme();
  const { t } = useI18n();

  const options: Array<{
    value: ThemeChoice;
    label: string;
    hint: string;
    icon: LucideIcon;
  }> = [
    { value: 'light', label: t('theme.light'), hint: t('theme.lightHint'), icon: Sun },
    { value: 'dark', label: t('theme.dark'), hint: t('theme.darkHint'), icon: Moon },
    { value: 'system', label: t('theme.system'), hint: t('theme.systemHint'), icon: Monitor },
  ];

  if (compact) {
    return (
      <div
        role="group"
        aria-label={t('theme.aria')}
        className="grid grid-cols-3 gap-1 rounded-xl border border-line bg-panel-2 p-1"
      >
        {options.map(({ value, label, icon: Icon }) => {
          const active = theme === value;
          return (
            <button
              key={value}
              type="button"
              onClick={() => setTheme(value)}
              aria-pressed={active}
              title={t('theme.title', { label: label.toLowerCase() })}
              className={cn(
                'grid h-7 place-items-center rounded-lg transition-colors',
                active ? 'bg-brand text-brand-ink' : 'text-quiet hover:text-ink',
              )}
            >
              <Icon size={14} />
            </button>
          );
        })}
      </div>
    );
  }

  return (
    <div
      role="group"
      aria-label={t('theme.aria')}
      className="grid grid-cols-3 gap-1.5 rounded-xl border border-line bg-panel-2 p-1"
    >
      {options.map(({ value, label, hint, icon: Icon }) => {
        const active = theme === value;
        return (
          <button
            key={value}
            type="button"
            onClick={() => setTheme(value)}
            aria-pressed={active}
            className={cn(
              'flex flex-col items-start gap-1 rounded-lg px-2.5 py-2 text-left transition-colors',
              active ? 'bg-brand text-brand-ink' : 'text-quiet hover:text-ink',
            )}
          >
            <span className="flex w-full items-center justify-between gap-1">
              <span className="text-xs font-semibold">{label}</span>
              <Icon size={13} />
            </span>
            <span
              className={cn(
                'text-[10px] leading-tight',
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
