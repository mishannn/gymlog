import { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { AlertTriangle, Check, Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { SYNC_CONFIGURED } from '../lib/sync/config';
import { completeLogin } from '../lib/sync/oauth';
import { startSyncEngine, syncNow } from '../lib/sync/engine';

let exchangeStarted = false;

export function OAuthCallbackPage() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const [phase, setPhase] = useState<'working' | 'done' | 'error'>('working');
  const [error, setError] = useState('');

  useEffect(() => {
    if (exchangeStarted) return;
    exchangeStarted = true;

    if (!SYNC_CONFIGURED) {
      setPhase('error');
      setError('Синхронизация не настроена: не задан адрес сервера.');
      return;
    }

    const oauthError = searchParams.get('error');
    if (oauthError) {
      setPhase('error');
      setError(
        searchParams.get('error_description') || 'Сервер отклонил авторизацию. Попробуйте снова.',
      );
      return;
    }

    const code = searchParams.get('code');
    const state = searchParams.get('state') ?? '';
    if (!code) {
      setPhase('error');
      setError('В ссылке нет кода авторизации. Начните вход заново.');
      return;
    }

    void (async () => {
      try {
        const result = await completeLogin(code, state);
        startSyncEngine();
        await syncNow();
        setPhase('done');
        window.setTimeout(() => navigate(result.returnTo, { replace: true }), 700);
      } catch (reason) {
        setPhase('error');
        setError(reason instanceof Error ? reason.message : 'Не удалось завершить вход.');
      }
    })();
  }, [navigate, searchParams]);

  return (
    <div className="grid min-h-dvh place-items-center bg-canvas px-6">
      <div className="w-full max-w-sm text-center">
        {phase === 'working' && (
          <>
            <span className="mx-auto grid h-12 w-12 place-items-center rounded-2xl bg-brand/10 text-brand">
              <Loader2 size={22} className="animate-spin" />
            </span>
            <h1 className="mt-4 text-lg font-semibold">Завершаем вход…</h1>
            <p className="mt-1.5 text-sm leading-relaxed text-quiet">
              Обмениваем код на токен и синхронизируем тренировки.
            </p>
          </>
        )}

        {phase === 'done' && (
          <>
            <span className="mx-auto grid h-12 w-12 place-items-center rounded-2xl bg-brand/10 text-brand">
              <Check size={22} />
            </span>
            <h1 className="mt-4 text-lg font-semibold">Готово</h1>
            <p className="mt-1.5 text-sm leading-relaxed text-quiet">
              Возвращаемся в приложение.
            </p>
          </>
        )}

        {phase === 'error' && (
          <>
            <span className="mx-auto grid h-12 w-12 place-items-center rounded-2xl bg-danger/10 text-danger">
              <AlertTriangle size={22} />
            </span>
            <h1 className="mt-4 text-lg font-semibold">Вход не завершён</h1>
            <p className="mt-1.5 text-sm leading-relaxed text-quiet">{error}</p>
            <Button className="mt-5" asChild>
              <Link to="/settings">Вернуться в настройки</Link>
            </Button>
          </>
        )}
      </div>
    </div>
  );
}
