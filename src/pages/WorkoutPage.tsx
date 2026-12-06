import { useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { Check, ChevronLeft, Clock, Pencil, Plus, Trash2, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Stepper } from '../components/ui/Stepper';
import { ExercisePicker } from '../components/ExercisePicker';
import { PageLoading, PageNotFound } from '../components/ui/PageState';
import {
  useLastSetForExercise,
  useWorkoutBundle,
  type WorkoutBundleItem,
} from '../lib/queries';
import {
  addExerciseToWorkout,
  deleteSet,
  deleteWorkout,
  logSet,
  removeExerciseFromWorkout,
  updateSet,
  updateWorkoutNote,
  updateWorkoutSchedule,
} from '../lib/repo';
import type { Exercise, WorkoutSet } from '../lib/types';
import { exerciseDisplayName, exerciseMeta } from '../lib/labels';
import {
  dateKeyToTs,
  formatDuration,
  formatRelativeDay,
  formatVolume,
  formatWeight,
  workoutDurationMs,
} from '../lib/utils';
import { t, useI18n } from '../lib/i18n';

export function WorkoutPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const { t } = useI18n();
  const bundle = useWorkoutBundle(id);

  const [pickerOpen, setPickerOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [removeTarget, setRemoveTarget] = useState<WorkoutBundleItem | null>(null);
  const [note, setNote] = useState('');
  const [dateDraft, setDateDraft] = useState('');
  const [startDraft, setStartDraft] = useState('');
  const [endDraft, setEndDraft] = useState('');
  const [timeOpen, setTimeOpen] = useState(false);
  const [scheduleBusy, setScheduleBusy] = useState(false);

  const workoutId = bundle?.workout.id;
  useEffect(() => {
    if (!bundle) return;
    setNote(bundle.workout.note ?? '');
    setDateDraft(bundle.workout.date);
    setStartDraft(bundle.workout.startTime ?? '');
    setEndDraft(bundle.workout.endTime ?? '');
    setTimeOpen(Boolean(bundle.workout.startTime || bundle.workout.endTime));
    // Sync drafts only when another workout opens, so an intermediate save
    // does not overwrite what the user is still typing.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workoutId]);

  if (bundle === undefined) return <PageLoading />;
  if (bundle === null) return <PageNotFound message={t('workout.notFound')} />;

  const { workout, items } = bundle;
  const totalSets = items.reduce((sum, item) => sum + item.sets.length, 0);
  const volume = items.reduce(
    (sum, item) => sum + item.sets.reduce((inner, set) => inner + set.weight * set.reps, 0),
    0,
  );
  const duration = workoutDurationMs(workout);
  const invalidTime = Boolean(startDraft && endDraft && endDraft <= startDraft);

  const handlePick = async (exercise: Exercise) => {
    setPickerOpen(false);
    await addExerciseToWorkout(workout.id, exercise.id);
    window.setTimeout(() => {
      document
        .getElementById(`exercise-card-${exercise.id}`)
        ?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }, 120);
  };

  const saveSchedule = async (next?: { startTime?: string; endTime?: string; date?: string }) => {
    const date = next?.date ?? dateDraft;
    const startTime = next?.startTime !== undefined ? next.startTime : startDraft;
    const endTime = next?.endTime !== undefined ? next.endTime : endDraft;
    if (!date) return;
    if (startTime && endTime && endTime <= startTime) return;
    setScheduleBusy(true);
    try {
      await updateWorkoutSchedule(workout.id, {
        date,
        startTime: startTime || undefined,
        endTime: endTime || undefined,
      });
    } finally {
      setScheduleBusy(false);
    }
  };

  const handleDateChange = async (value: string) => {
    setDateDraft(value);
    if (value) await saveSchedule({ date: value });
  };

  const handleTimeToggle = async () => {
    if (timeOpen) {
      setStartDraft('');
      setEndDraft('');
      setTimeOpen(false);
      await saveSchedule({ startTime: '', endTime: '' });
    } else {
      setTimeOpen(true);
    }
  };

  const handleCancel = async () => {
    await deleteWorkout(workout.id);
    setDeleteOpen(false);
    navigate('/history');
  };

  const handleRemoveExercise = async () => {
    if (!removeTarget) return;
    await removeExerciseFromWorkout(workout.id, removeTarget.exercise.id);
    setRemoveTarget(null);
  };

  const saveNote = async () => {
    if (note === (workout.note ?? '')) return;
    await updateWorkoutNote(workout.id, note);
  };

  return (
    <div className="space-y-4">
      <div className="flex items-start justify-between gap-3">
        <div className="flex min-w-0 items-center gap-2">
          <Link
            to="/history"
            aria-label={t('workout.back')}
            className="grid h-10 w-10 shrink-0 place-items-center rounded-xl text-quiet transition-colors hover:bg-ink/5 hover:text-ink"
          >
            <ChevronLeft size={20} />
          </Link>
          <div className="min-w-0">
            <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-quiet">
              {t('workout.kicker')}
            </p>
            <h1 className="truncate text-lg font-semibold tracking-tight">
              {formatRelativeDay(dateKeyToTs(workout.date))}
            </h1>
          </div>
        </div>
        <Button size="sm" variant="secondary" className="shrink-0" onClick={() => navigate('/history')}>
          <Check size={15} />
          {t('workout.done')}
        </Button>
      </div>

      <section className="rounded-2xl border border-line bg-panel p-4">
        <div className="flex items-center justify-between gap-3">
          <p className="text-[11px] font-semibold uppercase tracking-wider text-quiet">
            {t('workout.dateTime')}
          </p>
          {duration ? (
            <span className="text-[11px] font-medium text-quiet tnum">
              {formatDuration(duration)}
            </span>
          ) : null}
        </div>
        <Input
          type="date"
          value={dateDraft}
          onChange={(event) => void handleDateChange(event.target.value)}
          onBlur={() => {
            if (!dateDraft) setDateDraft(workout.date);
          }}
          aria-label={t('home.dateLabel')}
          className="mt-2 h-11 rounded-xl border-border bg-secondary font-medium"
        />
        {timeOpen ? (
          <div className="mt-2 grid grid-cols-2 gap-2">
            <label className="block">
              <span className="text-[11px] font-medium text-quiet">{t('workout.start')}</span>
              <Input
                type="time"
                value={startDraft}
                onChange={(event) => setStartDraft(event.target.value)}
                onBlur={() => void saveSchedule()}
                aria-label={t('workout.startTime')}
                className="mt-1 h-11 rounded-xl border-border bg-secondary"
              />
            </label>
            <label className="block">
              <span className="text-[11px] font-medium text-quiet">{t('workout.end')}</span>
              <Input
                type="time"
                value={endDraft}
                onChange={(event) => setEndDraft(event.target.value)}
                onBlur={() => void saveSchedule()}
                aria-label={t('workout.endTime')}
                className="mt-1 h-11 rounded-xl border-border bg-secondary"
              />
            </label>
            {invalidTime ? (
              <p className="col-span-2 text-[11px] font-medium text-danger">
                {t('workout.endAfterStart')}
              </p>
            ) : null}
            <button
              type="button"
              onClick={() => void handleTimeToggle()}
              disabled={scheduleBusy}
              className="col-span-2 text-left text-[11px] font-medium text-quiet underline-offset-4 hover:text-ink hover:underline"
            >
              {t('workout.removeTime')}
            </button>
          </div>
        ) : (
          <button
            type="button"
            onClick={() => void handleTimeToggle()}
            className="mt-2 inline-flex items-center gap-1.5 text-xs font-medium text-quiet transition-colors hover:text-ink"
          >
            <Clock size={14} />
            {t('workout.addTime')}
          </button>
        )}
      </section>

      <section className="rounded-2xl border border-line bg-panel p-4">
        <div className="grid grid-cols-3 divide-x divide-line/60">
          <div className="pr-3">
            <p className="text-lg font-semibold leading-none tracking-tight tnum">{items.length}</p>
            <p className="mt-1 text-[10px] text-quiet">{t('workout.exerciseLabel', { count: items.length })}</p>
          </div>
          <div className="px-3">
            <p className="text-lg font-semibold leading-none tracking-tight tnum">{totalSets}</p>
            <p className="mt-1 text-[10px] text-quiet">{t('workout.setLabel', { count: totalSets })}</p>
          </div>
          <div className="pl-3">
            <p className="text-lg font-semibold leading-none tracking-tight tnum">
              {formatVolume(volume)}
            </p>
            <p className="mt-1 text-[10px] text-quiet">{t('workout.volumeLabel')}</p>
          </div>
        </div>
      </section>

      {items.length === 0 ? (
        <button
          type="button"
          onClick={() => setPickerOpen(true)}
          className="flex w-full flex-col items-center gap-2 rounded-2xl border border-dashed border-line bg-panel/40 px-6 py-10 text-center transition-colors hover:border-line-strong"
        >
          <span className="grid h-12 w-12 place-items-center rounded-2xl bg-brand/10 text-brand">
            <Plus size={22} />
          </span>
          <span className="text-sm font-semibold">{t('workout.addFirstExercise')}</span>
        </button>
      ) : (
        <div className="space-y-3">
          {items.map((item) => (
            <WorkoutExerciseCard
              key={item.entry.id}
              workoutId={workout.id}
              item={item}
              onRemove={() => setRemoveTarget(item)}
            />
          ))}
        </div>
      )}

      {items.length > 0 ? (
        <Button
          variant="secondary"
          size="lg"
          className="w-full border-dashed"
          onClick={() => setPickerOpen(true)}
        >
          <Plus size={18} />
          {t('workout.addExercise')}
        </Button>
      ) : null}

      <label className="block pt-1">
        <span className="mb-1.5 block text-[11px] font-semibold uppercase tracking-wider text-quiet">
          {t('workout.note')}
        </span>
        <Textarea
          value={note}
          onChange={(event) => setNote(event.target.value)}
          onBlur={saveNote}
          rows={3}
          className="min-h-24 resize-none rounded-xl border-border bg-card px-3.5 py-3 text-sm placeholder:text-quiet/60"
        />
      </label>

      <div className="pt-1">
        <Button
          type="button"
          variant="destructive"
          size="lg"
          className="w-full"
          onClick={() => setDeleteOpen(true)}
        >
          <Trash2 size={17} />
          {t('workout.delete')}
        </Button>
      </div>

      <ExercisePicker open={pickerOpen} onClose={() => setPickerOpen(false)} onPick={handlePick} />

      <ConfirmDialog
        open={deleteOpen}
        onClose={() => setDeleteOpen(false)}
        title={t('workout.deleteTitle')}
        description={t('workout.deleteDescription')}
        confirmLabel={t('common.delete')}
        confirmVariant="danger"
        onConfirm={handleCancel}
      />

      <ConfirmDialog
        open={Boolean(removeTarget)}
        onClose={() => setRemoveTarget(null)}
        title={t('workout.removeExerciseTitle')}
        description={
          removeTarget
            ? t('workout.removeExerciseDescription', {
                name: exerciseDisplayName(removeTarget.exercise),
              })
            : undefined
        }
        confirmLabel={t('workout.remove')}
        confirmVariant="danger"
        onConfirm={handleRemoveExercise}
      />
    </div>
  );
}

function formatSet(set: WorkoutSet) {
  return set.weight > 0
    ? t('workout.setWeightReps', { weight: formatWeight(set.weight), reps: set.reps })
    : t('workout.setBodyweightReps', { reps: set.reps });
}

interface WorkoutExerciseCardProps {
  workoutId: string;
  item: WorkoutBundleItem;
  onRemove: () => void;
}

function WorkoutExerciseCard({ workoutId, item, onRemove }: WorkoutExerciseCardProps) {
  const { t } = useI18n();
  const lastHistorical = useLastSetForExercise(item.exercise.id);
  const lastInWorkout = item.sets.length ? item.sets[item.sets.length - 1] : null;
  const prefill = lastInWorkout ?? lastHistorical;

  const [weightOverride, setWeightOverride] = useState<number | null>(null);
  const [repsOverride, setRepsOverride] = useState<number | null>(null);
  const [editingSetId, setEditingSetId] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const weight = weightOverride ?? prefill?.weight ?? 20;
  const reps = repsOverride ?? prefill?.reps ?? 10;

  const handleLog = async () => {
    if (reps < 1 || saving) return;
    setSaving(true);
    try {
      await logSet(workoutId, item.exercise.id, weight, reps);
    } finally {
      setSaving(false);
    }
  };

  return (
    <section
      id={`exercise-card-${item.exercise.id}`}
      className="overflow-hidden rounded-2xl border border-line bg-panel"
    >
      <header className="flex items-start justify-between gap-2 px-4 pb-2 pt-4">
        <Link to={`/exercises/${item.exercise.id}`} className="group min-w-0">
          <p className="truncate text-[15px] font-semibold text-ink transition-colors group-hover:text-brand">
            {exerciseDisplayName(item.exercise)}
          </p>
          <p className="mt-0.5 truncate text-[11px] text-quiet">{exerciseMeta(item.exercise)}</p>
        </Link>
        <button
          type="button"
          onClick={onRemove}
          aria-label={t('workout.removeExerciseAria')}
          className="grid h-8 w-8 shrink-0 place-items-center rounded-lg text-quiet/70 transition-colors hover:bg-danger/10 hover:text-danger"
        >
          <X size={15} />
        </button>
      </header>

      <div className="space-y-1.5 px-3 pb-3">
        {item.sets.map((set, index) =>
          editingSetId === set.id ? (
            <SetEditor key={set.id} set={set} onDone={() => setEditingSetId(null)} />
          ) : (
            <button
              key={set.id}
              type="button"
              onClick={() => setEditingSetId(set.id)}
              className="flex w-full items-center gap-3 rounded-xl bg-panel-2/60 px-3 py-2.5 text-left transition-colors hover:bg-panel-2"
            >
              <span className="grid h-6 w-6 shrink-0 place-items-center rounded-md bg-ink/5 text-[11px] font-semibold text-quiet">
                {index + 1}
              </span>
              <span className="flex-1 text-sm font-semibold tnum">{formatSet(set)}</span>
              <Pencil size={13} className="text-quiet/60" />
            </button>
          ),
        )}

        <div className="space-y-2 pt-1.5">
          <div className="flex gap-2">
            <Stepper
              className="flex-1"
              value={weight}
              onChange={setWeightOverride}
              step={2.5}
              suffix={t('units.kg')}
              ariaLabel={t('workout.weight')}
            />
            <Stepper
              className="flex-1"
              value={reps}
              onChange={setRepsOverride}
              step={1}
              min={1}
              max={100}
              suffix={t('units.repsSuffix')}
              ariaLabel={t('workout.reps')}
            />
          </div>
          <Button className="w-full" onClick={handleLog} disabled={saving}>
            <Check size={16} />
            {t('workout.logSet')}
          </Button>
        </div>
      </div>
    </section>
  );
}

function SetEditor({ set, onDone }: { set: WorkoutSet; onDone: () => void }) {
  const { t } = useI18n();
  const [weight, setWeight] = useState(set.weight);
  const [reps, setReps] = useState(set.reps);
  const [busy, setBusy] = useState(false);

  const save = async () => {
    setBusy(true);
    try {
      await updateSet(set.id, weight, reps);
      onDone();
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    setBusy(true);
    try {
      await deleteSet(set.id);
      onDone();
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-2 rounded-xl border border-line bg-panel-2/60 p-2.5">
      <div className="flex gap-2">
        <Stepper
          className="flex-1"
          value={weight}
          onChange={setWeight}
          step={2.5}
          suffix={t('units.kg')}
          ariaLabel={t('workout.weight')}
        />
        <Stepper
          className="flex-1"
          value={reps}
          onChange={setReps}
          step={1}
          min={1}
          max={100}
          suffix={t('units.repsSuffix')}
          ariaLabel={t('workout.reps')}
        />
      </div>
      <div className="flex gap-2">
        <Button size="sm" className="flex-1" onClick={save} disabled={busy}>
          <Check size={15} />
          {t('workout.save')}
        </Button>
        <Button
          size="sm"
          variant="destructive"
          onClick={remove}
          disabled={busy}
          aria-label={t('workout.deleteSet')}
        >
          <Trash2 size={15} />
        </Button>
        <Button size="sm" variant="ghost" onClick={onDone} disabled={busy} aria-label={t('workout.cancel')}>
          <X size={15} />
        </Button>
      </div>
    </div>
  );
}
