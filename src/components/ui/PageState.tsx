import { Link } from 'react-router-dom';
import { Loader2, SearchX } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { useI18n } from '@/lib/i18n';

export function PageLoading() {
  const { t } = useI18n();
  return (
    <div className="flex flex-col items-center justify-center py-24 text-quiet">
      <Loader2 size={24} className="animate-spin" />
      <p className="mt-3 text-sm">{t('common.loading')}</p>
    </div>
  );
}

export function PageNotFound({ message }: { message?: string }) {
  const { t } = useI18n();
  return (
    <div className="flex flex-col items-center justify-center py-24 text-center">
      <span className="grid h-12 w-12 place-items-center rounded-2xl bg-panel-2 text-quiet">
        <SearchX size={22} />
      </span>
      <p className="mt-3 text-sm font-semibold">{message ?? t('common.recordNotFound')}</p>
      <Link to="/" className="mt-4">
        <Button size="sm">{t('common.home')}</Button>
      </Link>
    </div>
  );
}
