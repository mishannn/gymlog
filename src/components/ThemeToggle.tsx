import { Monitor, Moon, Sun, type LucideIcon } from 'lucide-react';
import { cn } from '../lib/utils';
import { useTheme, type ThemeChoice } from '../lib/theme';

const OPTIONS: Array<{
  value: ThemeChoice;
  label: string;
  hint: string;
  icon: LucideIcon;
}> = [
  { value: 'light', label: 'Светлая', hint: 'Бумажный фон', icon: Sun },
  { value: 'dark', label: 'Тёмная', hint: 'Ночная', icon: Moon },
  { value: 'system', label: 'Как в системе', hint: 'Настройки устройства', icon: Monitor },
];

/**
 * Переключатель темы: светлая, тёмная и «как в системе».
 * compact — только иконки (сайдбарк), иначе — подписи (настройки).
 */
export function ThemeToggle({ compact = false }: { compact?: boolean }) {
  const [theme, setTheme] = useTheme();

  if (compact) {
    return (
      <div
        role="group"
        aria-label="Тема"
        className="grid grid-cols-3 gap-1 rounded-xl border border-line bg-panel-2 p-1"
      >
        {OPTIONS.map(({ value, label, icon: Icon }) => {
          const active = theme === value;
          return (
            <button
              key={value}
              type="button"
              onClick={() => setTheme(value)}
              aria-pressed={active}
              title={`Тема: ${label.toLowerCase()}`}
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
      aria-label="Тема"
      className="grid grid-cols-3 gap-1.5 rounded-xl border border-line bg-panel-2 p-1"
    >
      {OPTIONS.map(({ value, label, hint, icon: Icon }) => {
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
