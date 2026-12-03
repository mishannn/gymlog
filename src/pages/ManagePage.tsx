import { useMemo, useState, type FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ChevronLeft, Eye, EyeOff, Pencil, Plus, Search, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { PageLoading } from '../components/ui/PageState';
import { Button } from '@/components/ui/button';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { ResponsiveSheet } from '@/components/ui/responsive-sheet';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { ExerciseListItem } from '../components/ExerciseListItem';
import { useAllExercisesIncludingHidden } from '../lib/queries';
import {
  createCustomExercise,
  deleteExerciseIfUnused,
  toggleExerciseActive,
  updateCustomExercise,
} from '../lib/repo';
import {
  CATEGORY_ORDER,
  EQUIPMENT_ORDER,
  TARGET_ORDER,
  categoryLabel,
  equipmentLabel,
  exerciseDisplayName,
  exerciseSteps,
  targetLabel,
} from '../lib/labels';
import type { Exercise } from '../lib/types';
import { cn } from '../lib/utils';
import { useI18n } from '../lib/i18n';

export function ManagePage() {
  const { t, locale } = useI18n();
  const exercises = useAllExercisesIncludingHidden();
  const navigate = useNavigate();
  const [query, setQuery] = useState('');
  const [tab, setTab] = useState<'all' | 'custom'>('all');
  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<Exercise | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<Exercise | null>(null);
  const tag = locale === 'ru' ? 'ru-RU' : 'en-US';

  const customCount = exercises?.filter((exercise) => exercise.source === 'custom').length ?? 0;
  const datasetCount = (exercises?.length ?? 0) - customCount;

  const filtered = useMemo(() => {
    const normalized = query.trim().toLowerCase().replace(/ё/g, 'е');
    return (exercises ?? []).filter((exercise) => {
      if (tab === 'custom' && exercise.source !== 'custom') return false;
      if (normalized && !exercise.searchText.includes(normalized)) return false;
      return true;
    });
  }, [exercises, query, tab]);

  const openCreate = () => {
    setEditing(null);
    setFormOpen(true);
  };

  const openEdit = (exercise: Exercise) => {
    setEditing(exercise);
    setFormOpen(true);
  };

  const handleRequestDelete = (exercise: Exercise) => {
    setFormOpen(false);
    setDeleteTarget(exercise);
  };

  const handleDelete = async () => {
    if (!deleteTarget) return;
    const result = await deleteExerciseIfUnused(deleteTarget.id);
    setDeleteTarget(null);
    if (result.deleted) toast.success(t('manage.deleted'));
    else toast.info(t('manage.hiddenToast'));
  };

  const handleToggle = async (exercise: Exercise) => {
    await toggleExerciseActive(exercise.id);
  };

  if (exercises === undefined) return <PageLoading />;

  return (
    <div className="space-y-4">
      <Link
        to="/settings"
        className="inline-flex items-center gap-1 text-sm font-medium text-quiet transition-colors hover:text-ink"
      >
        <ChevronLeft size={17} />
        {t('manage.toSettings')}
      </Link>

      <header className="flex items-start justify-between gap-3">
        <div>
          <p className="text-[13px] font-medium text-quiet tnum">
            {t('manage.counts', { custom: customCount, dataset: datasetCount.toLocaleString(tag) })}
          </p>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight">{t('manage.title')}</h1>
        </div>
        <Button size="sm" variant="default" onClick={openCreate} className="shrink-0">
          <Plus size={16} />
          {t('manage.custom')}
        </Button>
      </header>

      <div className="relative">
        <Search
          size={17}
          className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-quiet"
        />
        <Input
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder={t('manage.searchPlaceholder')}
          className="h-11 rounded-xl border-border bg-card pl-9"
        />
      </div>

      <Tabs value={tab} onValueChange={(value) => setTab(value as 'all' | 'custom')}>
        <TabsList className="h-auto w-full rounded-xl border border-border bg-card p-1">
          <TabsTrigger
            value="all"
            className="h-8 rounded-lg text-xs font-semibold data-[state=active]:bg-secondary data-[state=active]:text-foreground"
          >
            {t('manage.tabAll')}
          </TabsTrigger>
          <TabsTrigger
            value="custom"
            className="h-8 rounded-lg text-xs font-semibold data-[state=active]:bg-secondary data-[state=active]:text-foreground"
          >
            {t('manage.tabCustom')}
          </TabsTrigger>
        </TabsList>
      </Tabs>

      {filtered.length ? (
        <>
          <div className="divide-y divide-line/60">
            {filtered.slice(0, 100).map((exercise) => {
            const isCustom = exercise.source === 'custom';
            return (
              <div key={exercise.id} className={cn(!exercise.isActive && 'opacity-60')}>
                <ExerciseListItem
                  exercise={exercise}
                  onClick={() =>
                    isCustom ? openEdit(exercise) : navigate(`/exercises/${exercise.id}`)
                  }
                  trailing={
                    <div className="flex items-center gap-0.5">
                      {!exercise.isActive ? (
                        <span className="mr-1 rounded-full border border-line bg-panel-2 px-2 py-0.5 text-[10px] font-medium text-quiet">
                          {t('manage.hidden')}
                        </span>
                      ) : null}
                      {isCustom ? (
                        <button
                          type="button"
                          onClick={() => openEdit(exercise)}
                          aria-label={t('manage.edit')}
                          className="grid h-8 w-8 place-items-center rounded-lg text-quiet transition-colors hover:bg-ink/5 hover:text-ink"
                        >
                          <Pencil size={14} />
                        </button>
                      ) : null}
                      <button
                        type="button"
                        onClick={() => handleToggle(exercise)}
                        aria-label={exercise.isActive ? t('manage.hide') : t('manage.show')}
                        className="grid h-8 w-8 place-items-center rounded-lg text-quiet transition-colors hover:bg-ink/5 hover:text-ink"
                      >
                        {exercise.isActive ? <EyeOff size={15} /> : <Eye size={15} />}
                      </button>
                      {isCustom ? (
                        <button
                          type="button"
                          onClick={() => setDeleteTarget(exercise)}
                          aria-label={t('manage.delete')}
                          className="grid h-8 w-8 place-items-center rounded-lg text-quiet transition-colors hover:bg-danger/10 hover:text-danger"
                        >
                          <Trash2 size={14} />
                        </button>
                      ) : null}
                    </div>
                  }
                />
              </div>
            );
          })}
          </div>
          {filtered.length > 100 ? (
            <p className="px-2 pt-3 text-center text-[11px] text-quiet">
              {t('manage.limit', { total: filtered.length.toLocaleString(tag) })}
            </p>
          ) : null}
        </>
      ) : (
        <p className="px-2 py-12 text-center text-sm text-quiet">
          {tab === 'custom' ? t('manage.emptyCustom') : t('manage.empty')}
        </p>
      )}

      <ResponsiveSheet
        open={formOpen}
        onClose={() => setFormOpen(false)}
        title={editing ? t('manage.editTitle') : t('manage.newTitle')}
      >
        <ExerciseForm
          key={editing?.id ?? 'new'}
          initial={editing ?? undefined}
          onSaved={(message) => {
            setFormOpen(false);
            toast.success(message);
          }}
          onRequestDelete={editing?.source === 'custom' ? handleRequestDelete : undefined}
        />
      </ResponsiveSheet>

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        onClose={() => setDeleteTarget(null)}
        title={t('manage.deleteTitle')}
        description={
          deleteTarget
            ? t('manage.deleteDescription', { name: exerciseDisplayName(deleteTarget) })
            : undefined
        }
        confirmLabel={t('common.delete')}
        confirmVariant="danger"
        onConfirm={handleDelete}
      />
    </div>
  );
}

interface ExerciseFormProps {
  initial?: Exercise;
  onSaved: (message: string) => void;
  onRequestDelete?: (exercise: Exercise) => void;
}

function ExerciseForm({ initial, onSaved, onRequestDelete }: ExerciseFormProps) {
  const { t } = useI18n();
  const [name, setName] = useState(initial?.name ?? '');
  const [aliasRu, setAliasRu] = useState(initial?.aliasRu ?? '');
  const [category, setCategory] = useState(initial?.category ?? 'chest');
  const [equipment, setEquipment] = useState(initial?.equipment ?? 'barbell');
  const [target, setTarget] = useState(initial?.target ?? 'pectorals');
  const [steps, setSteps] = useState((initial ? exerciseSteps(initial) : []).join('\n'));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!name.trim()) {
      setError(t('manage.nameRequired'));
      return;
    }
    setError(null);
    setSaving(true);
    try {
      const payload = {
        name,
        aliasRu,
        category,
        equipment,
        target,
        steps: steps.split('\n'),
      };
      if (initial) await updateCustomExercise(initial.id, payload);
      else await createCustomExercise(payload);
      onSaved(initial ? t('manage.savedEdit') : t('manage.savedNew'));
    } catch {
      setError(t('manage.saveError'));
    } finally {
      setSaving(false);
    }
  };

  const fieldClass =
    'mt-1 h-11 w-full rounded-xl border border-border bg-secondary px-3 text-sm text-foreground outline-none focus:border-line-strong';

  return (
    <form onSubmit={handleSubmit} className="space-y-4 p-4 pb-6">
      <label className="block">
        <span className="text-xs font-medium text-quiet">{t('manage.name')}</span>
        <Input
          value={name}
          onChange={(event) => setName(event.target.value)}
          placeholder={t('manage.namePlaceholder')}
          className="mt-1 h-11 rounded-xl border-border bg-secondary"
          autoFocus
        />
      </label>

      <label className="block">
        <span className="text-xs font-medium text-quiet">{t('manage.russianName')}</span>
        <Input
          value={aliasRu}
          onChange={(event) => setAliasRu(event.target.value)}
          placeholder={t('manage.russianNamePlaceholder')}
          className="mt-1 h-11 rounded-xl border-border bg-secondary"
        />
      </label>

      <div className="grid grid-cols-2 gap-3">
        <label className="block">
          <span className="text-xs font-medium text-quiet">{t('manage.category')}</span>
          <select
            value={category}
            onChange={(event) => setCategory(event.target.value)}
            className={fieldClass}
          >
            {CATEGORY_ORDER.map((value) => (
              <option key={value} value={value}>
                {categoryLabel(value)}
              </option>
            ))}
          </select>
        </label>
        <label className="block">
          <span className="text-xs font-medium text-quiet">{t('manage.equipment')}</span>
          <select
            value={equipment}
            onChange={(event) => setEquipment(event.target.value)}
            className={fieldClass}
          >
            {EQUIPMENT_ORDER.map((value) => (
              <option key={value} value={value}>
                {equipmentLabel(value)}
              </option>
            ))}
          </select>
        </label>
      </div>

      <label className="block">
        <span className="text-xs font-medium text-quiet">{t('manage.target')}</span>
        <select
          value={target}
          onChange={(event) => setTarget(event.target.value)}
          className={fieldClass}
        >
          {TARGET_ORDER.map((value) => (
            <option key={value} value={value}>
              {targetLabel(value)}
            </option>
          ))}
        </select>
      </label>

      <label className="block">
        <span className="text-xs font-medium text-quiet">{t('manage.technique')}</span>
        <Textarea
          value={steps}
          onChange={(event) => setSteps(event.target.value)}
          rows={5}
          placeholder={t('manage.techniquePlaceholder')}
          className="mt-1 min-h-28 resize-none rounded-xl border-border bg-secondary px-3 py-2.5 text-sm leading-relaxed"
        />
      </label>

      {error ? <p className="text-xs font-medium text-danger">{error}</p> : null}

      <Button type="submit" size="lg" className="w-full" disabled={saving}>
        {t('manage.save')}
      </Button>

      {initial && onRequestDelete ? (
        <Button
          type="button"
          variant="destructive"
          className="w-full"
          onClick={() => onRequestDelete(initial)}
        >
          <Trash2 size={15} />
          {t('manage.deleteExercise')}
        </Button>
      ) : null}
    </form>
  );
}
