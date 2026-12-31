import { useMemo, useState, type FormEvent } from 'react';
import { Pencil, Plus, Search, Trash2, Utensils } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { ResponsiveSheet } from '@/components/ui/responsive-sheet';
import { Input } from '@/components/ui/input';
import { EmptyState } from '@/components/ui/EmptyState';
import { FoodNutrientFields } from './FoodNutrientField';
import { FoodUnitSelect } from './FoodUnitSelect';
import { useFoodItems, useFoodUsageCounts } from '../lib/queries';
import {
  createFoodItem,
  deleteFoodItem,
  FoodItemConflictError,
  updateFoodItem,
} from '../lib/repo';
import {
  foodNutrientInputValue,
  foodNutritionMeta,
  normalizeFoodName,
  parseFoodNutrientInputs,
  MAX_FOOD_NAME_LENGTH,
  type FoodNutrientKey,
} from '../lib/nutrition';
import type { FoodItem, FoodUnit } from '../lib/types';
import { useI18n } from '../lib/i18n';
import { cn } from '../lib/utils';
import { PageLoading } from '@/components/ui/PageState';

export function FoodCatalogView() {
  const { t } = useI18n();
  const items = useFoodItems();
  const usage = useFoodUsageCounts();
  const [query, setQuery] = useState('');
  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<FoodItem | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<FoodItem | null>(null);

  const normalizedQuery = normalizeFoodName(query);

  const filtered = useMemo(() => {
    return (items ?? []).filter(
      (item) => !normalizedQuery || item.normalizedName.includes(normalizedQuery),
    );
  }, [items, normalizedQuery]);

  const openCreate = () => {
    setEditing(null);
    setFormOpen(true);
  };

  const openEdit = (item: FoodItem) => {
    setEditing(item);
    setFormOpen(true);
  };

  const handleDelete = async () => {
    if (!deleteTarget) return;
    const target = deleteTarget;
    setDeleteTarget(null);
    try {
      await deleteFoodItem(target.id);
      toast.success(t('foods.deletedToast'));
    } catch {
      toast.error(t('foods.saveError'));
    }
  };

  if (items === undefined) return <PageLoading />;

  return (
    <div className="space-y-4">
      <div className="flex gap-2">
        <div className="relative min-w-0 flex-1">
          <Search
            size={17}
            className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-quiet"
          />
          <Input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder={t('foods.searchPlaceholder')}
            className="h-11 rounded-xl border-border bg-card pl-9"
          />
        </div>
        <Button onClick={openCreate} className="h-11 shrink-0">
          <Plus size={16} />
          {t('foods.new')}
        </Button>
      </div>

      {filtered.length ? (
        <div className="divide-y divide-line/60">
          {filtered.map((item) => {
            const isCommon = item.scope === 'common';
            const badge = isCommon
              ? t('foods.commonBadge')
              : !item.syncOwner
                ? t('foods.localBadge')
                : null;
            return (
              <div key={item.id} className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={isCommon ? undefined : () => openEdit(item)}
                  className={cn(
                    'flex min-w-0 flex-1 items-center gap-3 rounded-xl px-1 py-1.5 text-left transition-colors',
                    !isCommon && 'hover:bg-ink/[0.03] active:bg-ink/5',
                  )}
                >
                  <span className="grid h-14 w-14 shrink-0 place-items-center overflow-hidden rounded-xl border border-line bg-panel-2 text-quiet">
                    <Utensils size={20} />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="flex items-center gap-2">
                      <span className="truncate text-[15px] font-semibold text-ink">
                        {item.name}
                      </span>
                      {badge ? (
                        <span className="shrink-0 rounded-full border border-line bg-panel-2 px-1.5 py-0.5 text-[10px] font-medium text-quiet">
                          {badge}
                        </span>
                      ) : null}
                    </span>
                    <span className="mt-0.5 block truncate text-xs text-quiet tnum">
                      {foodNutritionMeta(item)} · {t('foods.uses', { count: usage?.get(item.id) ?? 0 })}
                    </span>
                  </span>
                </button>
                {!isCommon ? (
                  <div className="flex shrink-0 items-center gap-0.5">
                    <button
                      type="button"
                      onClick={() => openEdit(item)}
                      aria-label={t('foods.editAria', { name: item.name })}
                      className="grid h-8 w-8 place-items-center rounded-lg text-quiet transition-colors hover:bg-ink/5 hover:text-ink"
                    >
                      <Pencil size={14} />
                    </button>
                    <button
                      type="button"
                      onClick={() => setDeleteTarget(item)}
                      aria-label={t('foods.deleteAria', { name: item.name })}
                      className="grid h-8 w-8 place-items-center rounded-lg text-quiet transition-colors hover:bg-danger/10 hover:text-danger"
                    >
                      <Trash2 size={14} />
                    </button>
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>
      ) : normalizedQuery ? (
        <p className="px-2 py-12 text-center text-sm text-quiet">{t('foods.nothingFound')}</p>
      ) : (
        <EmptyState
          icon={Utensils}
          title={t('foods.emptyActive')}
          action={
            <Button onClick={openCreate}>
              <Plus size={16} />
              {t('foods.new')}
            </Button>
          }
        />
      )}

      <ResponsiveSheet
        open={formOpen}
        onClose={() => setFormOpen(false)}
        title={editing ? t('foods.editTitle') : t('foods.newTitle')}
      >
        <FoodForm
          key={editing?.id ?? 'new'}
          initial={editing ?? undefined}
          onSaved={(message) => {
            setFormOpen(false);
            toast.success(message);
          }}
        />
      </ResponsiveSheet>

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        onClose={() => setDeleteTarget(null)}
        title={t('foods.deleteTitle')}
        description={
          deleteTarget
            ? t('foods.deleteDescription', { name: deleteTarget.name })
            : undefined
        }
        confirmLabel={t('common.delete')}
        confirmVariant="danger"
        onConfirm={handleDelete}
      />
    </div>
  );
}

function FoodForm({
  initial,
  onSaved,
}: {
  initial?: FoodItem;
  onSaved: (message: string) => void;
}) {
  const { t } = useI18n();
  const [name, setName] = useState(initial?.name ?? '');
  const [unit, setUnit] = useState<FoodUnit>(initial?.defaultUnit ?? 'g');
  const [nutrients, setNutrients] = useState<Record<FoodNutrientKey, string>>(() => ({
    calories: foodNutrientInputValue(initial?.calories),
    protein: foodNutrientInputValue(initial?.protein),
    fat: foodNutrientInputValue(initial?.fat),
    carbs: foodNutrientInputValue(initial?.carbs),
  }));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!name.trim()) {
      setError(t('foods.nameRequired'));
      return;
    }
    const parsed = parseFoodNutrientInputs(nutrients);
    if (!parsed.ok) {
      setError(t('foods.nutritionInvalid'));
      return;
    }
    setSaving(true);
    setError('');
    try {
      const input = { name, defaultUnit: unit, ...parsed.values };
      if (initial) {
        await updateFoodItem(initial.id, input);
        onSaved(t('foods.savedEdit'));
      } else {
        await createFoodItem(input);
        onSaved(t('foods.savedNew'));
      }
    } catch (reason) {
      if (reason instanceof FoodItemConflictError) setError(t('foods.nameExists'));
      else setError(t('foods.saveError'));
    } finally {
      setSaving(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4 p-4 pb-6">
      <label className="block">
        <span className="text-xs font-medium text-quiet">{t('foods.name')}</span>
        <Input
          value={name}
          onChange={(event) => setName(event.target.value)}
          maxLength={MAX_FOOD_NAME_LENGTH}
          placeholder={t('foods.namePlaceholder')}
          className="mt-1 h-11 rounded-xl border-border bg-secondary"
          autoFocus
        />
      </label>
      <div>
        <span className="mb-1 block text-xs font-medium text-quiet">
          {t('foods.defaultUnit')}
        </span>
        <FoodUnitSelect value={unit} onChange={setUnit} />
        <p className="mt-1.5 text-[11px] leading-relaxed text-quiet">
          {t('foods.defaultUnitHint')}
        </p>
      </div>
      <FoodNutrientFields
        unit={unit}
        values={nutrients}
        onChange={(key, value) => setNutrients((prev) => ({ ...prev, [key]: value }))}
        showHint
      />
      {error ? <p className="text-xs font-medium text-danger">{error}</p> : null}
      <Button type="submit" size="lg" className="w-full" disabled={saving}>
        {t('common.save')}
      </Button>
    </form>
  );
}
