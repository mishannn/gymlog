import { NavLink, Outlet, useLocation } from 'react-router-dom';
import { CalendarDays, Dumbbell, House, Settings, Target } from 'lucide-react';
import { formatDate } from '../lib/utils';
import { cn } from '../lib/utils';
import { SyncStatus } from './SyncStatus';
import { ThemeToggle } from './ThemeToggle';
import { useI18n } from '../lib/i18n';

function Brand() {
  return (
    <NavLink to="/" className="flex items-center gap-2.5 transition-opacity hover:opacity-80">
      <span className="grid h-9 w-9 place-items-center rounded-xl bg-brand text-brand-ink">
        <Dumbbell size={19} strokeWidth={2.4} />
      </span>
      <span className="text-[19px] font-bold tracking-tight">
        gymlog<span className="text-brand">.</span>
      </span>
    </NavLink>
  );
}

export function AppShell() {
  const location = useLocation();
  const { t } = useI18n();
  const catalogChild =
    location.pathname.startsWith('/catalog') ||
    location.pathname.startsWith('/exercises') ||
    location.pathname.startsWith('/manage') ||
    location.pathname.startsWith('/foods');
  const settingsChild = location.pathname.startsWith('/import');

  const isNavActive = (itemTo: string, isActive: boolean) =>
    itemTo === '/catalog' ? catalogChild : itemTo === '/settings' ? isActive || settingsChild : isActive;

  const navItems = [
    { to: '/', label: t('nav.today'), icon: House },
    { to: '/history', label: t('nav.history'), icon: CalendarDays },
    { to: '/coach', label: t('nav.coach'), icon: Target },
    { to: '/catalog', label: t('nav.catalog'), icon: Dumbbell },
    { to: '/settings', label: t('nav.settings'), icon: Settings },
  ];

  return (
    <div className="min-h-dvh">
      <aside className="fixed inset-y-0 left-0 z-40 hidden w-60 flex-col border-r border-line bg-panel/50 px-4 py-6 md:flex">
        <Brand />
        <nav className="mt-8 space-y-1">
          {navItems.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.to === '/'}
              className={({ isActive }) =>
                cn(
                  'flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition-colors',
                  isNavActive(item.to, isActive)
                    ? 'bg-brand/10 text-brand'
                    : 'text-quiet hover:bg-ink/5 hover:text-ink',
                )
              }
            >
              <item.icon size={18} />
              {item.label}
            </NavLink>
          ))}
        </nav>
        <div className="mt-auto space-y-3 pt-6">
          <ThemeToggle compact />
          <SyncStatus />
        </div>
      </aside>

      <header className="sticky top-0 z-30 flex h-14 items-center justify-between border-b border-line bg-canvas/85 px-4 backdrop-blur md:hidden">
        <Brand />
        <div className="flex items-center gap-2">
          <span className="text-xs font-medium capitalize text-quiet">
            {formatDate(Date.now(), 'short')}
          </span>
          <SyncStatus compact />
        </div>
      </header>

      <div className="md:pl-60">
        <main className="mx-auto w-full max-w-2xl px-4 pb-28 pt-5 md:px-8 md:pb-16 md:pt-10">
          <Outlet />
        </main>
      </div>

      <nav className="safe-bottom fixed inset-x-0 bottom-0 z-40 border-t border-line bg-canvas/90 backdrop-blur md:hidden">
        <div className="mx-auto grid max-w-md grid-cols-5">
          {navItems.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.to === '/'}
              className={({ isActive }) =>
                cn(
                  'relative flex flex-col items-center gap-1 pb-2.5 pt-2 text-[10px] font-medium transition-colors',
                  isNavActive(item.to, isActive) ? 'text-brand' : 'text-quiet',
                )
              }
            >
              <item.icon size={20} />
              {item.label}
            </NavLink>
          ))}
        </div>
      </nav>
    </div>
  );
}
