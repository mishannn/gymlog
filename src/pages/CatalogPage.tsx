import { useSearchParams } from 'react-router-dom';
import { Dumbbell, Utensils } from 'lucide-react';
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs';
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

      <Tabs value={tab} onValueChange={(value) => selectTab(value as CatalogTab)}>
        <TabsList className="grid h-auto w-full grid-cols-2 rounded-xl border border-border bg-card p-1">
          <TabsTrigger
            value="exercises"
            className="h-9 gap-1.5 rounded-lg text-sm font-semibold data-[state=active]:bg-secondary data-[state=active]:text-foreground"
          >
            <Dumbbell size={15} />
            {t('catalog.tabExercises')}
          </TabsTrigger>
          <TabsTrigger
            value="food"
            className="h-9 gap-1.5 rounded-lg text-sm font-semibold data-[state=active]:bg-secondary data-[state=active]:text-foreground"
          >
            <Utensils size={15} />
            {t('catalog.tabFood')}
          </TabsTrigger>
        </TabsList>
      </Tabs>

      {tab === 'exercises' ? <ExerciseCatalogView /> : <FoodCatalogView />}
    </div>
  );
}
