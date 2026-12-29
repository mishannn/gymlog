import { useEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom';
import {
  Check,
  ChevronLeft,
  Clock,
  Pencil,
  Plus,
  Trash2,
  Utensils,
  X,
} from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Stepper } from '@/components/ui/Stepper';
import { PageLoading, PageNotFound } from '@/components/ui/PageState';
import { FoodItemPicker } from '../components/FoodItemPicker';
import { FoodUnitSelect } from '../components/FoodUnitSelect';
import { useMealBundle, type MealBundleItem } from '../lib/queries';
import {
  deleteMeal,
  deleteMealItem,
  updateMealFields,
  updateMealItem,
} from '../lib/repo';
import {
  currentTimeValue,
  FOOD_MACRO_KEYS,
  formatCalories,
  formatFoodQuantity,
  formatMacros,
  formatMealItemNutrition,
  formatNutrient,
  foodUnitLabel,
  mealItemNutrition,
  mealTypeLabel,
  nutrientLabel,
  summarizeMealNutrition,
  MEAL_TYPES,
  MAX_FOOD_AMOUNT,
  MAX_MEAL_NOTE_LENGTH,
} from '../lib/nutrition';
import type { FoodUnit, MealType } from '../lib/types';
import {
  dateKeyToTs,
  formatRelativeDay,
  cn,
} from '../lib/utils';
import { useI18n } from '../lib/i18n';

export function MealPage() {
  const { id } = useParams<{ id: string }>();
  const location = useLocation();
  const navigate = useNavigate();
  const { t } = useI18n();
  const bundle = useMealBundle(id);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [note, setNote] = useState('');
  const [dateDraft, setDateDraft] = useState('');
  const [timeDraft, setTimeDraft] = useState('');
  const [editingItemId, setEditingItemId] = useState<string | null>(null);
  const [openedAsNew, setOpenedAsNew] = useState(false);
  const autoOpenedRef = useRef(false);
  const isNewDraft = Boolean((location.state as { new?: boolean } | null)?.new);

  const mealId = bundle?.meal.id;
  useEffect(() => {
    if (!bundle) return;
    setNote(bundle.meal.note ?? '');
    setDateDraft(bundle.meal.date);
    setTimeDraft(bundle.meal.time ?? '');
    setOpenedAsNew(isNewDraft);
    if (isNewDraft && bundle.items.length === 0 && !autoOpenedRef.current) {
      autoOpenedRef.current = true;
      setPickerOpen(true);
    }
    // Sync drafts only when another meal opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mealId]);

  useEffect(() => {
    if (!openedAsNew || !bundle || bundle.items.length > 0) return;
    const handleBeforeUnload = () => {
      void deleteMeal(bundle.meal.id);
    };
    window.addEventListener('pagehide', handleBeforeUnload);
    return () => window.removeEventListener('pagehide', handleBeforeUnload);
  }, [openedAsNew, bundle]);

  if (bundle === undefined) return <PageLoading />;
  if (bundle === null) return <PageNotFound message={t('meal.notFound')} />;

  const { meal, items } = bundle;
  const invalidTime = Boolean(timeDraft && !/^([01]\d|2[0-3]):[0-5]\d$/.test(timeDraft));
  const nutrition = summarizeMealNutrition(
    items.map((entry) => entry.item),
    new Map(items.map((entry) => [entry.foodItem.id, entry.foodItem])),
  );
  const calories = nutrition.calories;
  const caloriesText =
    calories.total === null
      ? t('common.dash')
      : formatCalories(calories.total, calories.incomplete);

  const saveFields = async (
    patch: Partial<Pick<typeof meal, 'date' | 'time' | 'mealType' | 'note'>>,
  ) => {
    try {
      await updateMealFields(meal.id, patch);
    } catch {
      toast.error(t('meal.saveError'));
    }
  };

  const handleBack = async () => {
    if (openedAsNew && items.length === 0) {
      await deleteMeal(meal.id);
    }
    navigate('/history');
  };

  const handleDelete = async () => {
    await deleteMeal(meal.id);
    setDeleteOpen(false);
    navigate('/history');
  };

  const toggleTime = async () => {
    if (timeDraft) {
      setTimeDraft('');
      await saveFields({ time: '' });
    } else {
      const next = currentTimeValue();
      setTimeDraft(next);
      await saveFields({ time: next });
    }
  };

  const existingIds = new Set(items.map((item) => item.item.foodItemId));

  return (
    <div className="space-y-4">
      <div className="flex items-start justify-between gap-3">
        <div className="flex min-w-0 items-center gap-2">
          <button
            type="button"
            onClick={() => void handleBack()}
            aria-label={t('meal.back')}
            className="grid h-10 w-10 shrink-0 place-items-center rounded-xl text-quiet transition-colors hover:bg-ink/5 hover:text-ink"
          >
            <ChevronLeft size={20} />
          </button>
          <div className="min-w-0">
            <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-quiet">
              {t('meal.kicker')}
            </p>
            <h1 className="truncate text-lg font-semibold tracking-tight">
              {formatRelativeDay(dateKeyToTs(meal.date))}
            </h1>
          </div>
        </div>
        <Button size="sm" variant="secondary" className="shrink-0" onClick={() => void handleBack()}>
          <Check size={15} />
          {t('meal.done')}
        </Button>
      </div>

      <section className="rounded-2xl border border-line bg-panel p-4">
        <p className="text-[11px] font-semibold uppercase tracking-wider text-quiet">
          {t('meal.type')}
        </p>
        <div className="mt-2 grid grid-cols-2 gap-1.5 sm:grid-cols-4">
          {MEAL_TYPES.map((type) => (
            <button
              key={type}
              type="button"
              onClick={() => void saveFields({ mealType: type as MealType })}
              aria-pressed={meal.mealType === type}
              className={cn(
                'h-10 rounded-xl border px-2 text-xs font-semibold transition-colors',
                meal.mealType === type
                  ? 'border-brand bg-brand text-brand-ink'
                  : 'border-line bg-panel-2 text-quiet hover:text-ink',
              )}
            >
              {mealTypeLabel(type)}
            </button>
          ))}
        </div>
      </section>

      <section className="rounded-2xl border border-line bg-panel p-4">
        <p className="text-[11px] font-semibold uppercase tracking-wider text-quiet">
          {t('meal.dateTime')}
        </p>
        <div className={cn('mt-2 grid gap-2', timeDraft ? 'sm:grid-cols-[1.4fr_1fr]' : '')}>
          <Input
            type="date"
            value={dateDraft}
            onChange={(event) => {
              const value = event.target.value;
              setDateDraft(value);
              if (value) void saveFields({ date: value });
            }}
            onBlur={() => {
              if (!dateDraft) setDateDraft(meal.date);
            }}
            aria-label={t('home.dateLabel')}
            className="h-11 rounded-xl border-border bg-secondary font-medium"
          />
          {timeDraft ? (
            <div className="flex items-center gap-2">
              <Input
                type="time"
                value={timeDraft}
                onChange={(event) => setTimeDraft(event.target.value)}
                onBlur={() => {
                  if (timeDraft && !invalidTime) void saveFields({ time: timeDraft });
                  else if (!timeDraft) void saveFields({ time: '' });
                }}
                aria-label={t('meal.time')}
                className="h-11 min-w-0 flex-1 rounded-xl border-border bg-secondary"
              />
              <button
                type="button"
                onClick={() => void toggleTime()}
                aria-label={t('meal.removeTime')}
                className="grid h-10 w-10 shrink-0 place-items-center rounded-xl text-quiet transition-colors hover:bg-danger/10 hover:text-danger"
              >
                <X size={16} />
              </button>
            </div>
          ) : null}
        </div>
        {invalidTime ? (
          <p className="mt-1.5 text-[11px] font-medium text-danger">{t('meal.invalidTime')}</p>
        ) : null}
        {!timeDraft ? (
          <button
            type="button"
            onClick={() => void toggleTime()}
            className="mt-2 inline-flex items-center gap-1.5 text-xs font-medium text-quiet transition-colors hover:text-ink"
          >
            <Clock size={14} />
            {t('meal.addTime')}
          </button>
        ) : null}
      </section>

      <section className="rounded-2xl border border-line bg-panel p-4">
        <div className="grid grid-cols-2 divide-x divide-line/60">
          <div className="pr-3">
            <p className="text-lg font-semibold leading-none tracking-tight tnum">{items.length}</p>
            <p className="mt-1 text-[10px] text-quiet">
              {t('meal.itemsLabel', { count: items.length })}
            </p>
          </div>
          <div className="pl-3">
            <p className="text-lg font-semibold leading-none tracking-tight tnum">{caloriesText}</p>
            <p className="mt-1 text-[10px] text-quiet">{t('meal.caloriesLabel')}</p>
          </div>
        </div>
        <div className="mt-3 grid grid-cols-3 gap-2 border-t border-line/60 pt-3">
          {FOOD_MACRO_KEYS.map((key) => {
            const summary = nutrition[key];
            return (
              <div key={key} className="min-w-0">
                <p className="text-sm font-semibold leading-none tracking-tight tnum">
                  {summary.total === null
                    ? t('common.dash')
                    : formatNutrient(key, summary.total, summary.incomplete)}
                </p>
                <p className="mt-1 truncate text-[10px] text-quiet">{nutrientLabel(key)}</p>
              </div>
            );
          })}
        </div>
      </section>

      <section className="rounded-2xl border border-line bg-panel p-4">
        <div className="flex items-center justify-between gap-3">
          <p className="text-sm font-semibold">{t('meal.items')}</p>
          <Link
            to="/catalog?tab=food"
            className="inline-flex items-center gap-1.5 text-xs font-medium text-quiet transition-colors hover:text-ink"
          >
            <Utensils size={14} />
            {t('meal.catalog')}
          </Link>
        </div>

        {items.length === 0 ? (
          <button
            type="button"
            onClick={() => setPickerOpen(true)}
            className="mt-3 flex w-full flex-col items-center gap-2 rounded-2xl border border-dashed border-line bg-panel-2/40 px-6 py-8 text-center transition-colors hover:border-line-strong"
          >
            <span className="grid h-11 w-11 place-items-center rounded-2xl bg-brand/10 text-brand">
              <Utensils size={20} />
            </span>
            <span className="text-sm font-semibold">{t('meal.addFirstItem')}</span>
          </button>
        ) : (
          <div className="mt-3 space-y-1.5">
            {items.map((entry, index) => {
              const itemNutrition = mealItemNutrition(
                entry.foodItem,
                entry.item.amount,
                entry.item.unit,
              );
              const itemCalories = itemNutrition.calories;
              const itemMacros = formatMacros(itemNutrition);
              return editingItemId === entry.item.id ? (
                <MealItemEditor
                  key={entry.item.id}
                  entry={entry}
                  onDone={() => setEditingItemId(null)}
                />
              ) : (
                <button
                  key={entry.item.id}
                  type="button"
                  onClick={() => setEditingItemId(entry.item.id)}
                  className="flex w-full items-center gap-3 rounded-xl bg-panel-2/60 px-3 py-2.5 text-left transition-colors hover:bg-panel-2"
                >
                  <span className="grid h-6 w-6 shrink-0 place-items-center rounded-md bg-ink/5 text-[11px] font-semibold text-quiet">
                    {index + 1}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-semibold">
                      {entry.foodItem.name}
                    </span>
                    <span className="mt-0.5 block text-[11px] text-quiet tnum">
                      {formatFoodQuantity(entry.item.amount, entry.item.unit)}
                      {itemMacros ? ` · ${itemMacros}` : ''}
                    </span>
                  </span>
                  {itemCalories !== null ? (
                    <span className="shrink-0 text-xs font-medium text-quiet tnum">
                      {formatCalories(itemCalories)}
                    </span>
                  ) : null}
                  <Pencil size={13} className="text-quiet/60" />
                </button>
              );
            })}
          </div>
        )}

        {items.length > 0 ? (
          <Button
            variant="secondary"
            className="mt-3 w-full border-dashed"
            onClick={() => setPickerOpen(true)}
          >
            <Plus size={16} />
            {t('meal.addItem')}
          </Button>
        ) : null}
      </section>

      <label className="block pt-1">
        <span className="mb-1.5 block text-[11px] font-semibold uppercase tracking-wider text-quiet">
          {t('meal.note')}
        </span>
        <Textarea
          value={note}
          onChange={(event) => setNote(event.target.value)}
          onBlur={() => {
            if (note.trim() !== (meal.note ?? '')) void saveFields({ note });
          }}
          maxLength={MAX_MEAL_NOTE_LENGTH}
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
          {t('meal.delete')}
        </Button>
      </div>

      <FoodItemPicker
        open={pickerOpen}
        onClose={() => setPickerOpen(false)}
        mealId={meal.id}
        existingIds={existingIds}
      />

      <ConfirmDialog
        open={deleteOpen}
        onClose={() => setDeleteOpen(false)}
        title={t('meal.deleteTitle')}
        description={t('meal.deleteDescription')}
        confirmLabel={t('common.delete')}
        confirmVariant="danger"
        onConfirm={handleDelete}
      />
    </div>
  );
}

function MealItemEditor({
  entry,
  onDone,
}: {
  entry: MealBundleItem;
  onDone: () => void;
}) {
  const { t } = useI18n();
  const [amount, setAmount] = useState(entry.item.amount);
  const [unit, setUnit] = useState<FoodUnit>(entry.item.unit);
  const [busy, setBusy] = useState(false);

  const save = async () => {
    setBusy(true);
    try {
      await updateMealItem(entry.item.id, amount, unit);
      onDone();
    } catch {
      toast.error(t('meal.invalidAmount'));
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    setBusy(true);
    try {
      await deleteMealItem(entry.item.id);
      onDone();
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-2 rounded-xl border border-line bg-panel-2/60 p-2.5">
      <p className="px-0.5 text-xs font-semibold">{entry.foodItem.name}</p>
      <div className="grid grid-cols-[minmax(0,1fr)_8.5rem] gap-2">
        <Stepper
          value={amount}
          onChange={setAmount}
          step={unit === 'pcs' ? 1 : 10}
          min={0.1}
          max={MAX_FOOD_AMOUNT}
          suffix={foodUnitLabel(unit)}
          ariaLabel={t('picker.amount')}
        />
        <FoodUnitSelect value={unit} onChange={setUnit} />
      </div>
      <p className="px-0.5 text-[11px] text-quiet tnum">
        {formatMealItemNutrition(entry.foodItem, amount, unit)}
      </p>
      <div className="flex gap-2">
        <Button size="sm" className="flex-1" onClick={save} disabled={busy}>
          <Check size={15} />
          {t('meal.save')}
        </Button>
        <Button
          size="sm"
          variant="destructive"
          onClick={remove}
          disabled={busy}
          aria-label={t('meal.deleteItem')}
        >
          <Trash2 size={15} />
        </Button>
        <Button
          size="sm"
          variant="ghost"
          onClick={onDone}
          disabled={busy}
          aria-label={t('meal.cancel')}
        >
          <X size={15} />
        </Button>
      </div>
    </div>
  );
}
