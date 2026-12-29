import { useEffect, useMemo, useState } from 'react';
import { Check, ChevronLeft, Plus, Search, Utensils } from 'lucide-react';
import { ResponsiveSheet } from '@/components/ui/responsive-sheet';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Stepper } from '@/components/ui/Stepper';
import { useFoodItems, useRecentFoodItems } from '../lib/queries';
import {
  addMealItem,
  createFoodItemAndAddToMeal,
  getLastMealItemForFood,
} from '../lib/repo';
import {
  foodNutritionMeta,
  formatFoodQuantity,
  formatMealItemNutrition,
  foodUnitLabel,
  isFoodUnit,
  normalizeFoodName,
  parseFoodNutrientInputs,
  MAX_FOOD_AMOUNT,
  MAX_FOOD_NAME_LENGTH,
  type FoodNutrientKey,
} from '../lib/nutrition';
import type { FoodItem, FoodUnit } from '../lib/types';
import { FoodUnitSelect } from './FoodUnitSelect';
import { FoodNutrientFields } from './FoodNutrientField';
import { useI18n } from '../lib/i18n';

function defaultAmount(unit: FoodUnit) {
  return unit === 'pcs' ? 1 : 100;
}

function amountStep(unit: FoodUnit) {
  return unit === 'pcs' ? 1 : 10;
}

function emptyNutrientInputs(): Record<FoodNutrientKey, string> {
  return { calories: '', protein: '', fat: '', carbs: '' };
}

interface FoodItemPickerProps {
  open: boolean;
  onClose: () => void;
  mealId: string;
  existingIds?: Set<string>;
}

export function FoodItemPicker({ open, onClose, mealId, existingIds }: FoodItemPickerProps) {
  const { t, locale } = useI18n();
  const foodItems = useFoodItems();
  const recent = useRecentFoodItems(5);
  const [query, setQuery] = useState('');
  const [selected, setSelected] = useState<FoodItem | null>(null);
  const [amount, setAmount] = useState(100);
  const [unit, setUnit] = useState<FoodUnit>('g');
  const [createMode, setCreateMode] = useState(false);
  const [createName, setCreateName] = useState('');
  const [createUnit, setCreateUnit] = useState<FoodUnit>('g');
  const [createNutrients, setCreateNutrients] = useState<Record<FoodNutrientKey, string>>(
    emptyNutrientInputs,
  );
  const [createAmount, setCreateAmount] = useState(100);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!open) return;
    setQuery('');
    setSelected(null);
    setCreateMode(false);
    setError('');
    setSaving(false);
  }, [open]);

  const normalizedQuery = normalizeFoodName(query);

  const filtered = useMemo(() => {
    const items = foodItems ?? [];
    if (!normalizedQuery) return items;
    return items
      .filter((item) => item.normalizedName.includes(normalizedQuery))
      .sort((a, b) => {
        const aExact = a.normalizedName === normalizedQuery ? 0 : 1;
        const bExact = b.normalizedName === normalizedQuery ? 0 : 1;
        const aStarts = a.normalizedName.startsWith(normalizedQuery) ? 0 : 1;
        const bStarts = b.normalizedName.startsWith(normalizedQuery) ? 0 : 1;
        return (
          aExact - bExact ||
          aStarts - bStarts ||
          a.name.localeCompare(b.name, locale === 'ru' ? 'ru' : 'en')
        );
      });
  }, [foodItems, normalizedQuery, locale]);

  const pick = async (item: FoodItem) => {
    setError('');
    setSelected(item);
    const last = await getLastMealItemForFood(item.id);
    const nextUnit = last && isFoodUnit(last.unit) ? last.unit : item.defaultUnit;
    setUnit(nextUnit);
    setAmount(last?.amount ?? defaultAmount(nextUnit));
  };

  const openCreate = () => {
    const initialUnit: FoodUnit = 'g';
    setCreateName(query.trim().slice(0, MAX_FOOD_NAME_LENGTH));
    setCreateUnit(initialUnit);
    setCreateNutrients(emptyNutrientInputs());
    setCreateAmount(defaultAmount(initialUnit));
    setError('');
    setCreateMode(true);
  };

  const changeCreateUnit = (next: FoodUnit) => {
    setCreateUnit(next);
    setCreateAmount(defaultAmount(next));
  };

  const submitExisting = async () => {
    if (!selected || saving) return;
    setSaving(true);
    setError('');
    try {
      await addMealItem(mealId, selected.id, amount, unit);
      onClose();
    } catch (reason) {
      setError(reason instanceof Error ? t('meal.invalidAmount') : t('meal.saveError'));
    } finally {
      setSaving(false);
    }
  };

  const submitCreate = async () => {
    if (saving) return;
    if (!createName.trim()) {
      setError(t('picker.nameRequired'));
      return;
    }
    const parsed = parseFoodNutrientInputs(createNutrients);
    if (!parsed.ok) {
      setError(t('foods.nutritionInvalid'));
      return;
    }
    setSaving(true);
    setError('');
    try {
      await createFoodItemAndAddToMeal(mealId, {
        name: createName,
        defaultUnit: createUnit,
        ...parsed.values,
        amount: createAmount,
      });
      onClose();
    } catch {
      setError(t('meal.saveError'));
    } finally {
      setSaving(false);
    }
  };

  const title = selected
    ? selected.name
    : createMode
      ? t('picker.createTitle')
      : t('picker.title');

  return (
    <ResponsiveSheet
      open={open}
      onClose={onClose}
      title={title}
      subtitle={
        selected
          ? t('picker.amountSubtitle')
          : createMode
            ? t('picker.createSubtitle')
            : t('picker.subtitle')
      }
    >
      {selected ? (
        <div className="space-y-5 p-4 pb-6">
          <button
            type="button"
            onClick={() => {
              setSelected(null);
              setError('');
            }}
            className="inline-flex items-center gap-1 text-xs font-medium text-quiet hover:text-ink"
          >
            <ChevronLeft size={15} />
            {t('picker.chooseAnother')}
          </button>
          <div className="grid grid-cols-[minmax(0,1fr)_8.5rem] gap-2">
            <Stepper
              value={amount}
              onChange={setAmount}
              step={amountStep(unit)}
              min={0.1}
              max={MAX_FOOD_AMOUNT}
              suffix={foodUnitLabel(unit)}
              ariaLabel={t('picker.amount')}
            />
            <FoodUnitSelect value={unit} onChange={setUnit} />
          </div>
          <p className="text-center text-xs text-quiet tnum">
            {formatFoodQuantity(amount, unit)} · {formatMealItemNutrition(selected, amount, unit)}
          </p>
          {error ? <p className="text-xs font-medium text-danger">{error}</p> : null}
          <Button size="lg" className="w-full" onClick={submitExisting} disabled={saving}>
            <Check size={17} />
            {existingIds?.has(selected.id) ? t('picker.updateInMeal') : t('picker.addToMeal')}
          </Button>
        </div>
      ) : createMode ? (
        <div className="space-y-4 p-4 pb-6">
          <button
            type="button"
            onClick={() => {
              setCreateMode(false);
              setError('');
            }}
            className="inline-flex items-center gap-1 text-xs font-medium text-quiet hover:text-ink"
          >
            <ChevronLeft size={15} />
            {t('picker.backToSearch')}
          </button>
          <label className="block">
            <span className="text-xs font-medium text-quiet">{t('foods.name')}</span>
            <Input
              value={createName}
              onChange={(event) => setCreateName(event.target.value)}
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
            <FoodUnitSelect value={createUnit} onChange={changeCreateUnit} />
          </div>
          <FoodNutrientFields
            unit={createUnit}
            values={createNutrients}
            onChange={(key, value) =>
              setCreateNutrients((prev) => ({ ...prev, [key]: value }))
            }
          />
          <div>
            <span className="mb-1 block text-xs font-medium text-quiet">
              {t('picker.amount')}
            </span>
            <Stepper
              value={createAmount}
              onChange={setCreateAmount}
              step={amountStep(createUnit)}
              min={0.1}
              max={MAX_FOOD_AMOUNT}
              suffix={foodUnitLabel(createUnit)}
              ariaLabel={t('picker.amount')}
            />
          </div>
          {error ? <p className="text-xs font-medium text-danger">{error}</p> : null}
          <Button size="lg" className="w-full" onClick={submitCreate} disabled={saving}>
            <Plus size={17} />
            {t('picker.createAndAdd')}
          </Button>
        </div>
      ) : (
        <>
          <div className="sticky top-0 z-10 space-y-2 border-b border-line bg-card px-4 py-3">
            <div className="relative">
              <Search
                size={17}
                className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-quiet"
              />
              <Input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder={t('picker.searchPlaceholder')}
                className="h-11 rounded-xl border-border bg-secondary pl-9"
                autoFocus
              />
            </div>
            {query.trim() ? (
              <Button
                variant="secondary"
                className="w-full justify-start border-dashed"
                onClick={openCreate}
              >
                <Plus size={16} />
                {t('picker.createAction', { name: query.trim() })}
              </Button>
            ) : (
              <Button
                variant="secondary"
                className="w-full justify-start border-dashed"
                onClick={openCreate}
              >
                <Plus size={16} />
                {t('picker.createNew')}
              </Button>
            )}
          </div>

          <div className="px-4 py-3">
            {!normalizedQuery && recent && recent.length > 0 ? (
              <section className="mb-4">
                <h3 className="mb-1 px-1 text-[11px] font-semibold uppercase tracking-wider text-quiet">
                  {t('picker.recent')}
                </h3>
                <div className="divide-y divide-line/60">
                  {recent.map((item) => (
                    <FoodRow
                      key={item.id}
                      item={item}
                      inMeal={existingIds?.has(item.id)}
                      onClick={() => void pick(item)}
                    />
                  ))}
                </div>
              </section>
            ) : null}
            {!normalizedQuery ? (
              <h3 className="mb-1 px-1 text-[11px] font-semibold uppercase tracking-wider text-quiet">
                {t('picker.allItems')}
              </h3>
            ) : null}
            {filtered.length ? (
              <div className="divide-y divide-line/60">
                {filtered.map((item) => (
                  <FoodRow
                    key={item.id}
                    item={item}
                    inMeal={existingIds?.has(item.id)}
                    onClick={() => void pick(item)}
                  />
                ))}
              </div>
            ) : (
              <div className="px-4 py-10 text-center">
                <span className="mx-auto grid h-12 w-12 place-items-center rounded-2xl bg-brand/10 text-brand">
                  <Utensils size={20} />
                </span>
                <p className="mt-3 text-sm text-quiet">
                  {query.trim() ? t('picker.nothingFound') : t('picker.emptyCatalog')}
                </p>
              </div>
            )}
          </div>
        </>
      )}
    </ResponsiveSheet>
  );
}

function FoodRow({
  item,
  inMeal,
  onClick,
}: {
  item: FoodItem;
  inMeal?: boolean;
  onClick: () => void;
}) {
  const { t } = useI18n();
  return (
    <button
      type="button"
      onClick={onClick}
      className="flex w-full items-center justify-between gap-3 rounded-xl px-1 py-1.5 text-left transition-colors hover:bg-ink/[0.03] active:bg-ink/5"
    >
      <span className="flex min-w-0 flex-1 items-center gap-3">
        <span className="grid h-14 w-14 shrink-0 place-items-center overflow-hidden rounded-xl border border-line bg-panel-2 text-quiet">
          <Utensils size={20} />
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-[15px] font-semibold text-ink">{item.name}</span>
          <span className="mt-0.5 block truncate text-xs text-quiet tnum">
            {foodNutritionMeta(item)}
          </span>
        </span>
      </span>
      {inMeal ? (
        <span className="shrink-0 rounded-full border border-line bg-panel-2 px-2 py-0.5 text-[10px] font-medium text-quiet">
          {t('picker.inMeal')}
        </span>
      ) : null}
    </button>
  );
}
