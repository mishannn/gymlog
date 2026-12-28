import { useMemo, useState, type FormEvent } from 'react';
import { Eye, EyeOff, Pencil, Plus, Search, Utensils } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { ResponsiveSheet } from '@/components/ui/responsive-sheet';
import { Input } from '@/components/ui/input';
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { EmptyState } from '@/components/ui/EmptyState';
import { FoodCaloriesField } from './FoodCaloriesField';
import { FoodUnitSelect } from './FoodUnitSelect';
import { useFoodItems, useFoodUsageCounts } from '../lib/queries';
import {
  createFoodItem,
  FoodItemConflictError,
  setFoodItemActive,
  updateFoodItem,
} from '../lib/repo';
import {
  foodCaloriesInputValue,
  foodCaloriesMeta,
  normalizeFoodName,
  parseFoodCaloriesInput,
  MAX_FOOD_NAME_LENGTH,
} from '../lib/nutrition';
import type { FoodItem, FoodUnit } from '../lib/types';
import { cn } from '../lib/utils';
import { useI18n } from '../lib/i18n';
import { PageLoading } from '@/components/ui/PageState';

export function FoodCatalogView() {
  const { t } = useI18n();
  const items = useFoodItems(true);
  const usage = useFoodUsageCounts();
  const [query, setQuery] = useState('');
  const [tab, setTab] = useState<'active' | 'archived'>('active');
  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<FoodItem | null>(null);

  const normalizedQuery = normalizeFoodName(query);

  const filtered = useMemo(() => {
    return (items ?? []).filter((item) => {
      if (tab === 'active' ? !item.isActive : item.isActive) return false;
      if (normalizedQuery && !item.normalizedName.includes(normalizedQuery)) return false;
      return true;
    });
  }, [items, tab, normalizedQuery]);

  const openCreate = () => {
    setEditing(null);
    setFormOpen(true);
  };

  const openEdit = (item: FoodItem) => {
    setEditing(item);
    setFormOpen(true);
  };

  const toggleActive = async (item: FoodItem) => {
    try {
      await setFoodItemActive(item.id, !item.isActive);
      toast.success(item.isActive ? t('foods.archivedToast') : t('foods.restoredToast'));
    } catch (reason) {
      if (reason instanceof FoodItemConflictError) toast.error(t('foods.nameExists'));
      else toast.error(t('foods.saveError'));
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

      <Tabs value={tab} onValueChange={(value) => setTab(value as 'active' | 'archived')}>
        <TabsList className="h-auto w-full rounded-xl border border-border bg-card p-1">
          <TabsTrigger
            value="active"
            className="h-8 rounded-lg text-xs font-semibold data-[state=active]:bg-secondary data-[state=active]:text-foreground"
          >
            {t('foods.tabActive')}
          </TabsTrigger>
          <TabsTrigger
            value="archived"
            className="h-8 rounded-lg text-xs font-semibold data-[state=active]:bg-secondary data-[state=active]:text-foreground"
          >
            {t('foods.tabArchived')}
          </TabsTrigger>
        </TabsList>
      </Tabs>

      {filtered.length ? (
        <div className="divide-y divide-line/60">
          {filtered.map((item) => (
            <div
              key={item.id}
              className={cn('flex items-center gap-2', !item.isActive && 'opacity-60')}
            >
              <button
                type="button"
                onClick={() => openEdit(item)}
                className="flex min-w-0 flex-1 items-center gap-3 rounded-xl px-1 py-1.5 text-left transition-colors hover:bg-ink/[0.03] active:bg-ink/5"
              >
                <span className="grid h-14 w-14 shrink-0 place-items-center overflow-hidden rounded-xl border border-line bg-panel-2 text-quiet">
                  <Utensils size={20} />
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-[15px] font-semibold text-ink">
                    {item.name}
                  </span>
                  <span className="mt-0.5 block truncate text-xs text-quiet tnum">
                    {foodCaloriesMeta(item)} · {t('foods.uses', { count: usage?.get(item.id) ?? 0 })}
                  </span>
                </span>
              </button>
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
                  onClick={() => void toggleActive(item)}
                  aria-label={
                    item.isActive
                      ? t('foods.archiveAria', { name: item.name })
                      : t('foods.restoreAria', { name: item.name })
                  }
                  className="grid h-8 w-8 place-items-center rounded-lg text-quiet transition-colors hover:bg-ink/5 hover:text-ink"
                >
                  {item.isActive ? <EyeOff size={15} /> : <Eye size={15} />}
                </button>
              </div>
            </div>
          ))}
        </div>
      ) : normalizedQuery ? (
        <p className="px-2 py-12 text-center text-sm text-quiet">{t('foods.nothingFound')}</p>
      ) : tab === 'active' ? (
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
      ) : (
        <p className="px-2 py-12 text-center text-sm text-quiet">{t('foods.emptyArchived')}</p>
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
  const [calories, setCalories] = useState(foodCaloriesInputValue(initial?.calories));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!name.trim()) {
      setError(t('foods.nameRequired'));
      return;
    }
    const parsedCalories = parseFoodCaloriesInput(calories);
    if (!parsedCalories.ok) {
      setError(t('foods.caloriesInvalid'));
      return;
    }
    setSaving(true);
    setError('');
    try {
      const input = { name, defaultUnit: unit, calories: parsedCalories.value };
      if (initial) {
        await updateFoodItem(initial.id, input);
        onSaved(t('foods.savedEdit'));
      } else {
        try {
          await createFoodItem(input);
        } catch (reason) {
          if (reason instanceof FoodItemConflictError && !reason.existing.isActive) {
            await updateFoodItem(reason.existing.id, input);
            await setFoodItemActive(reason.existing.id, true);
          } else {
            throw reason;
          }
        }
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
      <FoodCaloriesField unit={unit} value={calories} onChange={setCalories} showHint />
      {initial && initial.isActive ? (
        <p className="rounded-xl border border-line bg-panel-2 px-3 py-2 text-[11px] leading-relaxed text-quiet">
          {t('foods.archiveHint')}
        </p>
      ) : null}
      {error ? <p className="text-xs font-medium text-danger">{error}</p> : null}
      <Button type="submit" size="lg" className="w-full" disabled={saving}>
        {t('common.save')}
      </Button>
    </form>
  );
}
