import { useSearchParams } from 'react-router-dom';
import { Dumbbell, Utensils } from 'lucide-react';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { ExerciseCatalogView } from '../components/ExerciseCatalogView';
import { FoodCatalogView } from '../components/FoodCatalogView';
import { useAllExercises, useFoodItems } from '../lib/queries';
import { useI18n } from '../lib/i18n';

type CatalogTab = 'exercises' | 'food';

export function CatalogPage() {
  const { t } = useI18n();
  const [searchParams, setSearchParams] = useSearchParams();
  const tab: CatalogTab = searchParams.get('tab') === 'food' ? 'food' : 'exercises';
  const exercises = useAllExercises();
  const foodItems = useFoodItems(true);

  const selectTab = (next: CatalogTab) => {
    const params = new URLSearchParams();
    if (next === 'food') params.set('tab', 'food');
    setSearchParams(params, { replace: true });
  };

  let kicker = t('common.dash');
  if (tab === 'exercises' && exercises) {
    kicker = t('common.exercises', { count: exercises.length });
  } else if (tab === 'food' && foodItems) {
    kicker = t('foods.counts', {
      active: foodItems.filter((item) => item.isActive).length,
      archived: foodItems.filter((item) => !item.isActive).length,
    });
  }

  return (
    <div className="space-y-4">
      <header>
        <p className="text-[13px] font-medium text-quiet tnum">{kicker}</p>
        <h1 className="mt-1 text-2xl font-semibold tracking-tight">{t('catalog.title')}</h1>
      </header>

      <SegmentedControl
        value={tab}
        onChange={selectTab}
        size="md"
        ariaLabel={t('catalog.title')}
        options={[
          { value: 'exercises', label: t('catalog.tabExercises'), icon: Dumbbell },
          { value: 'food', label: t('catalog.tabFood'), icon: Utensils },
        ]}
      />

      {tab === 'exercises' ? <ExerciseCatalogView /> : <FoodCatalogView />}
    </div>
  );
}
