import { useMemo, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { ChevronLeft, Eye, EyeOff, Pencil, Plus, Search } from 'lucide-react';
import { toast } from 'sonner';
import { PageLoading } from '../components/ui/PageState';
import { Button } from '@/components/ui/button';
import { ResponsiveSheet } from '@/components/ui/responsive-sheet';
import { Input } from '@/components/ui/input';
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { FoodUnitSelect } from '../components/FoodUnitSelect';
import { useFoodItems, useFoodUsageCounts } from '../lib/queries';
import {
  createFoodItem,
  FoodItemConflictError,
  setFoodItemActive,
  updateFoodItem,
} from '../lib/repo';
import {
  foodUnitLabel,
  normalizeFoodName,
  MAX_FOOD_NAME_LENGTH,
} from '../lib/nutrition';
import type { FoodItem, FoodUnit } from '../lib/types';
import { cn } from '../lib/utils';
import { useI18n } from '../lib/i18n';

export function FoodsPage() {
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

  const activeCount = items?.filter((item) => item.isActive).length ?? 0;
  const archivedCount = items?.filter((item) => !item.isActive).length ?? 0;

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
      <Link
        to="/settings"
        className="inline-flex items-center gap-1 text-sm font-medium text-quiet transition-colors hover:text-ink"
      >
        <ChevronLeft size={17} />
        {t('foods.toSettings')}
      </Link>

      <header className="flex items-start justify-between gap-3">
        <div>
          <p className="text-[13px] font-medium text-quiet tnum">
            {t('foods.counts', { active: activeCount, archived: archivedCount })}
          </p>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight">{t('foods.title')}</h1>
        </div>
        <Button size="sm" onClick={openCreate} className="shrink-0">
          <Plus size={16} />
          {t('foods.new')}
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
          placeholder={t('foods.searchPlaceholder')}
          className="h-11 rounded-xl border-border bg-card pl-9"
        />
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
              className={cn(
                'flex items-center gap-3 px-2 py-3',
                !item.isActive && 'opacity-70',
              )}
            >
              <button
                type="button"
                onClick={() => openEdit(item)}
                className="min-w-0 flex-1 text-left"
              >
                <span className="block truncate text-sm font-semibold">{item.name}</span>
                <span className="mt-0.5 block text-[11px] text-quiet">
                  {foodUnitLabel(item.defaultUnit)} ·{' '}
                  {t('foods.uses', { count: usage?.get(item.id) ?? 0 })}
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
      ) : (
        <div className="px-4 py-12 text-center">
          <p className="text-sm text-quiet">
            {normalizedQuery
              ? t('foods.nothingFound')
              : tab === 'active'
                ? t('foods.emptyActive')
                : t('foods.emptyArchived')}
          </p>
          {!normalizedQuery && tab === 'active' ? (
            <Button className="mt-4" onClick={openCreate}>
              <Plus size={16} />
              {t('foods.new')}
            </Button>
          ) : null}
        </div>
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
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!name.trim()) {
      setError(t('foods.nameRequired'));
      return;
    }
    setSaving(true);
    setError('');
    try {
      if (initial) {
        await updateFoodItem(initial.id, { name, defaultUnit: unit });
        onSaved(t('foods.savedEdit'));
      } else {
        try {
          await createFoodItem({ name, defaultUnit: unit });
        } catch (reason) {
          if (reason instanceof FoodItemConflictError && !reason.existing.isActive) {
            await updateFoodItem(reason.existing.id, { name, defaultUnit: unit });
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
