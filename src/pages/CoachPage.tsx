import { useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  BarChart3,
  CheckCircle2,
  Info,
  Moon,
  Plus,
  SlidersHorizontal,
  Sparkles,
  Star,
  Target,
  TrendingUp,
  type LucideIcon,
} from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { PageLoading } from '@/components/ui/PageState';
import { CoachInfoSheet } from '../components/CoachInfoSheet';
import { MuscleGroupCard } from '../components/MuscleGroupCard';
import { ProfileSheet } from '../components/ProfileSheet';
import { MAX_FOCUS_GROUPS, MUSCLE_GROUPS } from '../lib/muscles';
import { toggleFocusGroup } from '../lib/profile';
import { useCoachData, useProfile } from '../lib/queries';
import { createWorkout } from '../lib/repo';
import {
  EXPERIENCE_LABELS,
  MODE_LABELS,
  analyzeTraining,
  type PlanAction,
  type PlanActionKind,
} from '../lib/training';
import type { MuscleGroupId } from '../lib/types';
import { cn } from '../lib/utils';

const ACTION_META: Record<PlanActionKind, { icon: LucideIcon; tone: string }> = {
  focus: { icon: Target, tone: 'bg-brand/10 text-brand' },
  increase: { icon: TrendingUp, tone: 'bg-brand/10 text-brand' },
  volume: { icon: BarChart3, tone: 'bg-warn/10 text-warn' },
  rest: { icon: Moon, tone: 'bg-panel-2 text-quiet' },
  hold: { icon: CheckCircle2, tone: 'bg-brand/10 text-brand' },
};

function ActionCard({ action }: { action: PlanAction }) {
  const meta = ACTION_META[action.kind];
  const Icon = meta.icon;
  const body = (
    <>
      <span className={cn('grid h-9 w-9 shrink-0 place-items-center rounded-xl', meta.tone)}>
        <Icon size={17} />
      </span>
      <div className="min-w-0">
        <p className="text-sm font-semibold leading-snug text-ink">{action.title}</p>
        <p className="mt-1 text-xs leading-relaxed text-quiet">{action.detail}</p>
      </div>
    </>
  );

  if (action.exerciseId) {
    return (
      <Link
        to={`/exercises/${action.exerciseId}`}
        className="flex gap-3 rounded-2xl border border-line bg-panel p-4 transition-colors hover:border-line-strong"
      >
        {body}
      </Link>
    );
  }

  return <div className="flex gap-3 rounded-2xl border border-line bg-panel p-4">{body}</div>;
}

export function CoachPage() {
  const navigate = useNavigate();
  const profile = useProfile();
  const data = useCoachData();
  const [profileOpen, setProfileOpen] = useState(false);
  const [infoOpen, setInfoOpen] = useState(false);
  const [expanded, setExpanded] = useState<MuscleGroupId | null>(null);
  const [focusBusy, setFocusBusy] = useState<MuscleGroupId | null>(null);
  const [creating, setCreating] = useState(false);

  const plan = useMemo(() => {
    if (!profile || !data) return null;
    return analyzeTraining({
      profile,
      exercises: data.exercises,
      workouts: data.workouts,
      sets: data.sets,
    });
  }, [profile, data]);

  if (!profile || !data || !plan) return <PageLoading />;

  const profileParts = [
    MODE_LABELS[profile.mode],
    EXPERIENCE_LABELS[profile.experience],
    `${profile.daysPerWeek}\u00A0дн./нед`,
  ];
  const profileSummary = profile.configured
    ? profileParts.join(' · ')
    : 'Проверь режим, опыт и число тренировок — так рекомендации точнее';
  const focusCount = profile.focusGroups.length;
  const suggestedIds = new Set(plan.suggestedFocus.map((group) => group.id));
  const next = plan.nextSession;
  const heroKicker = {
    start: 'Первый шаг',
    'choose-focus': 'Фокус',
    train: 'Следующая тренировка',
    rest: 'Отдых',
  }[next.kind];

  const startWorkout = async () => {
    if (creating) return;
    setCreating(true);
    try {
      const id = await createWorkout();
      navigate(`/workout/${id}`);
    } finally {
      setCreating(false);
    }
  };

  const handleToggleFocus = async (groupId: MuscleGroupId) => {
    if (focusBusy) return;
    setFocusBusy(groupId);
    try {
      const result = await toggleFocusGroup(groupId);
      if (result === 'limit') {
        toast(`В фокусе можно держать до ${MAX_FOCUS_GROUPS} групп. Сними одну, чтобы выбрать другую.`);
      }
    } catch (reason) {
      toast.error(reason instanceof Error ? reason.message : 'Не удалось сохранить фокус.');
    } finally {
      setFocusBusy(null);
    }
  };

  const scrollToFocus = () => {
    document.getElementById('focus-groups')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
  };

  return (
    <div className="space-y-5">
      <header className="flex items-start justify-between gap-3">
        <div>
          <p className="text-[13px] font-medium text-quiet">Помощник по нагрузке</p>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight">Тренер</h1>
        </div>
        <button
          type="button"
          onClick={() => setProfileOpen(true)}
          aria-label="Мои параметры"
          className="grid h-10 w-10 place-items-center rounded-xl border border-line bg-panel-2 text-quiet transition-colors hover:text-ink"
        >
          <SlidersHorizontal size={17} />
        </button>
      </header>

      <button
        type="button"
        onClick={() => setProfileOpen(true)}
        className="flex w-full items-start justify-between gap-3 rounded-2xl border border-line bg-panel px-4 py-3 text-left transition-colors hover:border-line-strong"
      >
        <div className="min-w-0">
          <p className="text-xs font-semibold text-ink">Мои параметры</p>
          <p className="mt-0.5 text-[11px] leading-relaxed text-quiet">{profileSummary}</p>
        </div>
        <span className="shrink-0 text-xs font-medium text-brand">Изменить</span>
      </button>

      <section className="relative overflow-hidden rounded-3xl bg-brand-block p-5 text-brand-block-ink">
        <div className="pointer-events-none absolute -right-12 -top-16 h-44 w-44 rounded-full bg-white/20 blur-2xl" />
        <div className="relative">
          <p className="text-[10px] font-bold uppercase tracking-[0.16em] opacity-70">
            {heroKicker}
          </p>
          <h2 className="mt-1.5 text-[24px] font-bold leading-[1.15] tracking-tight">
            {next.title}
          </h2>
          <p className="mt-2 text-[13px] leading-relaxed opacity-80">{next.description}</p>

          {next.groups.length ? (
            <div className="mt-3 flex flex-wrap gap-1.5">
              {next.groups.map((group) => (
                <span
                  key={group.id}
                  className="rounded-full bg-brand-block-ink/10 px-2.5 py-1 text-[11px] font-semibold"
                >
                  {group.label}
                </span>
              ))}
            </div>
          ) : null}

          {next.kind === 'start' || next.kind === 'train' ? (
            <Button
              variant="dark"
              className="mt-4 w-full sm:w-auto"
              onClick={startWorkout}
              disabled={creating}
            >
              <Plus size={16} />
              {creating ? 'Создаю…' : 'Создать тренировку'}
            </Button>
          ) : next.kind === 'choose-focus' ? (
            <Button variant="dark" className="mt-4 w-full sm:w-auto" onClick={scrollToFocus}>
              <Target size={16} />
              Выбрать фокус
            </Button>
          ) : null}
        </div>
      </section>

      <section id="focus-groups" className="scroll-mt-20">
        <div className="flex items-end justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold">Фокусные группы</h2>
            <p className="mt-0.5 text-[11px] leading-relaxed text-quiet">
              {profile.mode === 'growth'
                ? `До ${MAX_FOCUS_GROUPS} групп. Фокус — максимум; чем больше фокусов, тем меньше базы остальным.`
                : `До ${MAX_FOCUS_GROUPS} групп. Объём — на поддержание, фокус задаёт приоритет.`}
            </p>
          </div>
          <span className="shrink-0 text-[11px] font-medium text-quiet tnum">
            {focusCount}/{MAX_FOCUS_GROUPS}
          </span>
        </div>

        <div
          role="group"
          aria-label="Фокусные группы"
          className="mt-2.5 flex flex-wrap gap-1.5"
        >
          {MUSCLE_GROUPS.map((group) => {
            const active = profile.focusGroups.includes(group.id);
            const suggested =
              profile.mode === 'growth' && !plan.hasFocus && suggestedIds.has(group.id);
            return (
              <button
                key={group.id}
                type="button"
                aria-pressed={active}
                disabled={focusBusy !== null}
                onClick={() => void handleToggleFocus(group.id)}
                className={cn(
                  'inline-flex h-8 items-center gap-1 rounded-full border px-3 text-xs font-medium transition-colors disabled:opacity-50',
                  active
                    ? 'border-brand bg-brand text-brand-ink'
                    : 'border-line bg-panel-2 text-quiet hover:text-ink',
                )}
              >
                {active ? (
                  <Star size={11} className="fill-current" />
                ) : suggested ? (
                  <Sparkles size={11} className="text-warn" />
                ) : null}
                {group.label}
              </button>
            );
          })}
        </div>

        <p className="mt-2 text-[11px] leading-relaxed text-quiet">
          {focusCount
            ? `${plan.focusGroups.map((group) => group.label).join(', ')} — в приоритете.`
            : profile.mode === 'growth'
              ? 'Пока не выбраны: все группы на базовом объёме. Выбери фокус для максимального роста.'
              : 'Пока не выбраны: все группы на поддержании.'}
        </p>
      </section>

      {!plan.hasData ? (
        <section className="rounded-2xl border border-dashed border-line bg-panel/40 px-5 py-8 text-center">
          <span className="mx-auto grid h-12 w-12 place-items-center rounded-2xl bg-panel-2 text-quiet">
            <Sparkles size={22} />
          </span>
          <p className="mt-3 text-sm font-semibold">Пока нечего анализировать</p>
          <p className="mx-auto mt-1 max-w-xs text-xs leading-relaxed text-quiet">
            Добавь первую тренировку с подходами — или включи демо-историю в настройках, чтобы
            сразу увидеть, как помощник считает уровень.
          </p>
          <div className="mt-4 flex flex-col gap-2 sm:flex-row sm:justify-center">
            <Button onClick={startWorkout} disabled={creating}>
              <Plus size={16} />
              Создать тренировку
            </Button>
            <Button variant="secondary" asChild>
              <Link to="/settings">
                <Sparkles size={15} />
                Демо-история
              </Link>
            </Button>
          </div>
        </section>
      ) : (
        <>
          {plan.actions.length ? (
            <section>
              <div className="mb-2.5 flex items-end justify-between gap-3">
                <h2 className="text-sm font-semibold">Что дальше</h2>
                <span className="text-right text-[10px] leading-tight text-quiet">
                  по последним 28 дням
                </span>
              </div>
              <div className="space-y-2">
                {plan.actions.map((action, index) => (
                  <ActionCard
                    key={`${action.kind}-${action.muscleId ?? action.exerciseId ?? index}`}
                    action={action}
                  />
                ))}
              </div>
            </section>
          ) : null}

          <section>
            <div className="mb-2.5 flex items-center justify-between gap-3">
              <div>
                <h2 className="text-sm font-semibold">Уровень мышц</h2>
                <p className="mt-0.5 text-[11px] text-quiet">
                  Сверху — кому сейчас нужнее нагрузка. Нажми на группу — покажу детали.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setInfoOpen(true)}
                className="inline-flex shrink-0 items-center gap-1 text-[11px] font-medium text-quiet transition-colors hover:text-ink"
              >
                <Info size={13} />
                Как считается
              </button>
            </div>
            <div className="space-y-2">
              {plan.groups.map((group) => (
                <MuscleGroupCard
                  key={group.id}
                  group={group}
                  expanded={expanded === group.id}
                  onToggle={() =>
                    setExpanded((current) => (current === group.id ? null : group.id))
                  }
                />
              ))}
            </div>
          </section>

          <p className="px-2 pb-1 text-center text-[10px] leading-relaxed text-quiet/70">
            Помощник опирается на твой дневник и не заменяет тренера или врача.
          </p>
        </>
      )}

      <ProfileSheet open={profileOpen} onClose={() => setProfileOpen(false)} profile={profile} />
      <CoachInfoSheet open={infoOpen} onClose={() => setInfoOpen(false)} />
    </div>
  );
}
