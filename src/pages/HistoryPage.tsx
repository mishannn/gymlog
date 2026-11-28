import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { CalendarDays, Plus } from 'lucide-react';
import { useWorkoutSummaries, type WorkoutSummary } from '../lib/queries';
import { createWorkout } from '../lib/repo';
import { WorkoutSummaryCard } from '../components/WorkoutSummaryCard';
import { EmptyState } from '../components/ui/EmptyState';
import { Button } from '@/components/ui/button';
import { PageLoading } from '../components/ui/PageState';
import { dateKeyToTs, formatMonthYear, plural } from '../lib/utils';

export function HistoryPage() {
  const summaries = useWorkoutSummaries();
  const navigate = useNavigate();
  const [creating, setCreating] = useState(false);

  const handleCreate = async () => {
    setCreating(true);
    try {
      const id = await createWorkout();
      navigate(`/workout/${id}`);
    } finally {
      setCreating(false);
    }
  };

  if (summaries === undefined) return <PageLoading />;

  const groups: Array<{ label: string; items: WorkoutSummary[] }> = [];
  for (const summary of summaries) {
    const label = formatMonthYear(dateKeyToTs(summary.workout.date));
    const lastGroup = groups[groups.length - 1];
    if (lastGroup && lastGroup.label === label) lastGroup.items.push(summary);
    else groups.push({ label, items: [summary] });
  }

  return (
    <div className="space-y-5">
      <header className="flex items-start justify-between gap-3">
        <div>
          <p className="text-[13px] font-medium text-quiet">
            {summaries.length
              ? `${summaries.length} ${plural(summaries.length, ['тренировка', 'тренировки', 'тренировок'])}`
              : 'Пока пусто'}
          </p>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight">История</h1>
        </div>
        <Button size="sm" variant="secondary" onClick={handleCreate} disabled={creating}>
          <Plus size={15} />
          Новая
        </Button>
      </header>

      {summaries.length === 0 ? (
        <EmptyState
          icon={CalendarDays}
          title="Пока нет тренировок"
          action={
            <Button onClick={handleCreate} disabled={creating}>
              <Plus size={16} />
              Создать тренировку
            </Button>
          }
        />
      ) : (
        <div className="space-y-6">
          {groups.map((group) => (
            <section key={group.label}>
              <h2 className="mb-2.5 text-[11px] font-semibold uppercase tracking-wider text-quiet">
                {group.label}
              </h2>
              <div className="space-y-2.5">
                {group.items.map((summary) => (
                  <WorkoutSummaryCard key={summary.workout.id} summary={summary} />
                ))}
              </div>
            </section>
          ))}
        </div>
      )}
    </div>
  );
}
