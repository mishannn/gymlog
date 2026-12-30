# Перенос данных Gymlog: старый Go-backend → Django

Целевая production-БД — **PostgreSQL 17**. Старая база после остановки записи
остаётся **read-only/резервной** до завершения soak-периода и никогда не
используется как рабочая БД для нового Django-сервиса.

Команда ETL находится в `apps/etl/management/commands/import_legacy.py`;
приложение `apps.etl` уже включено в `INSTALLED_APPS`. Команда не требует
собственных миграций моделей.

## 0. Что переносится и что не переносится

Переносятся с сохранением внешних ID:

- пользователи (`user`: id, email, name, emailVerified, image, role, banned,
  banReason/banExpires, createdAt/updatedAt), `user_approval` и пароли
  credential-аккаунтов из `account` (Go Argon2id и Better Auth scrypt через
  `wrap_imported_hash`);
- справочники (`muscle_groups`, `equipment`, `exercise_categories`,
  `exercise_targets`), все `exercises` (dataset и custom), `exercise_aliases`,
  `exercise_secondary_muscle_groups`;
- `workouts`, `workout_exercises`, `sets` (включая soft-deleted),
  `user_profiles`;
- `food_items`, `meals`, `meal_items` (nullable нутриенты, `is_active`
  tombstone, `deleted_at`);
- OAuth: `oauthClient`, `oauthResource`, `oauthClientResource`, `oauthConsent`
  (client_id, identifier, disabled, scopes, redirect URIs, metadata, связи);
- `admin_audit`, `idempotency_keys`, `pending_actions`, `mcp_audit` (JSON
  сохраняется дословно), `rate_limits` → `accounts_rate_limit`. Audit-строки с
  `actor_user_id` уже удалённого пользователя и профиль без пользователя
  сохраняются с предупреждением (`*_orphan_*_preserved`): в новой схеме эти
  поля не являются внешними ключами.

Не переносятся: `session`, `verification`, `jwks`,
`oauthRefreshToken`, `oauthAccessToken`, `oauth_clientAssertion`,
`oauth_authorization_codes`. Пользователи должны войти заново; старые
cookie-сессии и JWT недействительны. Новая RSA-пара для подписи создаётся
Django автоматически при первом использовании OAuth/JWT (`oauth_jwk`).

Важно про пароли: Better Auth scrypt-хеш после `wrap_imported_hash` имеет длину
около 175 символов. Поле `accounts.User.password` уже имеет `max_length=255`
(миграция `accounts.0003_alter_user_password`), поэтому PostgreSQL принимает
такие значения. Миграцию нужно применить до импорта.

## 1. Preflight и остановка записи

1. Выполните preflight-проверки на копии/снимке старой БД или на новой пустой
   БД (dry-run не пишет в целевую БД):
   ```bash
   export SOURCE_DATABASE_URL='postgresql://…'  # не печатать в логи/чат
   uv run python manage.py import_legacy \
     --source "$SOURCE_DATABASE_URL" --dry-run --json \
     --report /tmp/etl-dry-run.json
   ```
   Проверьте `ok: true`, отсутствие ошибок целостности, распределение ролей и
   approval, counts soft-deleted/tombstone, список пропущенных таблиц.
2. Включите режим maintenance для SPA/API (или уберите трафик с Go-сервиса) и
   **остановите старый Go-backend** в Coolify, а также все cron/фоновые задания,
   которые пишут в старую БД. Дождитесь завершения активных запросов и
   подключений. Убедитесь, что новых записей нет.
3. Переведите старую БД в read-only (например, `ALTER DATABASE ... SET
   default_transaction_read_only = on` для сессий приложения или отзовите
   write-права у старого пользователя; администратору для дампа/чтения права
   оставьте). Старая БД остаётся резервной и read-only.

## 2. Резервная копия старой БД

1. Снимите согласованный дамп PostgreSQL 17 (пароль передавайте только через
   переменные окружения/секреты Coolify, не в командную строку и не в логи):
   ```bash
   pg_dump "$OLD_DATABASE_URL" --format=custom --no-owner --no-privileges \
     --file="/backup/gymlog-legacy-$(date +%Y%m%d-%H%M%S).dump"
   sha256sum /backup/gymlog-legacy-*.dump > /backup/gymlog-legacy.sha256
   ```
2. Проверьте восстановление дампа в отдельную временную БД, зафиксируйте
   checksum и срок хранения. Дополнительно сохраните снапшот диска/volume, если
   его делает Coolify/провайдер. Никакие пароли, токены и хеши не должны
   попадать в тикеты/логи.

## 3. Новая БД и миграции Django

1. Создайте новую пустую БД PostgreSQL 17 и отдельного пользователя с правами
   только на неё. Пропишите `DATABASE_URL` в Coolify для нового Django-сервиса
   (секрет, не в логах).
2. Выполните миграции новой схемы:
   ```bash
   uv run python manage.py migrate
   ```
3. **Не запускайте до импорта наполнение каталога/клиентов на эту БД**, иначе
   она перестанет быть пустой и импорт будет отклонён:
   - `seed_training` нужен только для fresh-install без старого снимка (или если
     в старом снимке вообще нет каталога упражнений). При полном снимке каталог,
     справочники, упражнения и алиасы уже переносятся ETL; запуск
     `seed_training` до импорта создаст строки и заблокирует импорт.
   - `provision_clients` идемпотентно создаёт SPA/agent клиентов и ресурсы. Для
     полного снимка старые OAuth-клиенты/ресурсы уже переносятся импортом, поэтому
     до импорта его запускать нельзя (целевая БД должна быть пустой). Если
     старый снимок почему-то не содержит OAuth-клиентов/ресурсов, либо после
     переключения изменился `PUBLIC_BASE_URL`, запустите
     `uv run python manage.py provision_clients --base-url "$PUBLIC_BASE_URL"`
     **после** импорта и первичного `--verify-only`; он обновит `updated_at` и
     redirect URIs, поэтому повторный `--verify-only` после него покажет
     ожидаемые отличия OAuth-клиентов/ресурсов от исходного снимка.
   - При необходимости проверить/засидить только отсутствующие справочники
     используйте `seed_training` осознанно как отдельную операцию fresh-install,
     а не часть штатного переноса данных.

## 4. Импорт

1. Убедитесь, что целевая БД пуста (новые миграции применены, seed/provision не
   запускались) и старая БД больше не принимает записи. ETL открывает источник
   в read-only транзакции `REPEATABLE READ` (PostgreSQL) / read-only SQLite и
   пишет в целевую БД одной `transaction.atomic()`-транзакцией батчами.
2. Запустите импорт:
   ```bash
   uv run python manage.py import_legacy \
     --source "$SOURCE_DATABASE_URL" --batch-size 500 \
     --report /tmp/etl-import.json
   ```
   Команда откажется работать, если в целевых доменных таблицах уже есть строки
   (`target_not_empty`), и откатит всё при любой ошибке, включая ошибку
   post-import проверки. Сохраните JSON-отчёт: в нём counts, checksums, роли,
   approval, tombstone counts и пропущенные таблицы, без email/паролей/секретов.
3. Сразу выполните проверку источник ↔ цель:
   ```bash
   uv run python manage.py import_legacy \
     --source "$SOURCE_DATABASE_URL" --verify-only --json \
     --report /tmp/etl-verify.json
   echo "exit=$?"
   ```
   Требуется exit code `0`, `ok: true`, `checksums_match: true`, совпадение
   counts/checksums по всем перенесённым таблицам. При расхождении команда
   возвращает ненулевой exit code — не переключайте трафик.
4. Не выполняйте до `--verify-only` входы/проверки паролей на новой БД: успешный
   `check_password` для scrypt-пользователя перехеширует пароль и обновит
   `updated_at`, после чего checksum закономерно разойдётся со снимком. Сначала
   verify, потом smoke-проверки.
5. Проверьте, что в целевой БД нет старых сессий/токенов/кодов/JWK: таблицы
   `accounts_session`, `oauth_access_token`, `oauth_refresh_token`,
   `oauth_authorization_codes`, `oauth_jwk` пусты (ключ подписи создастся позже
   при первом OAuth/JWT-запросе).

## 5. Переключение Coolify на новый образ/БД

1. Соберите/задеплойте новый Django-образ, укажите ему `DATABASE_URL` новой
   БД и остальные production-переменные (`BETTER_AUTH_URL`, `BETTER_AUTH_SECRET`,
   `APP_ORIGIN`, `DJANGO_SECRET_KEY`, `ALLOWED_HOSTS` и т.д.). Старый Go-сервис
   оставьте остановленным и не направляйте на него трафик.
2. Запустите новый сервис, дождитесь health-check. Трафик SPA/API/MCP переключите
   на новый образ только после успешного `--verify-only`.
3. Проверки после включения:
   - вход существующего пользователя по email/паролю (Argon2id и, если есть,
     scrypt из старой БД) создаёт новую cookie-сессию; старый cookie-токен и
     старый JWT отклоняются;
   - OAuth discovery/JWKS отдаёт новый ключ; импортированный
     `client_gymlog_spa`/agent и ресурсы не disabled, consent сохранён;
   - `GET /api/sync` с новым access-токеном возвращает импортированные
     тренировки, custom exercises, food items и meals; post-sync не падает;
   - MCP: `tools/list`, идемпотентный повтор ранее выполненного `request_id`,
     pending confirm/undo работают на импортированных данных;
   - админка/аудит доступны, ошибок 5xx в логах нет.
4. После включения следите за логами и метриками; при необходимости
   `--verify-only` на работающей БД покажет ожидаемые отличия от исходного
   снимка после первых пользовательских записей — это нормально.

## 6. Отзыв старых сессий и повторный вход

- Старые cookie-сессии, OAuth access/refresh-токены и authorization codes не
  переносятся и не отзываются поштучно: они просто отсутствуют в новой БД,
  поэтому все пользователи должны **войти заново**.
- Старые JWT недействительны, потому что новая ключевая пара RSA генерируется
  заново; таблица `jwks` старой БД не переносится.
- Старая БД остаётся read-only; дополнительные action по старым сессиям не
  нужны. Убедитесь, что старый Go-сервис остановлен и не имеет доступа на запись
  к старой БД.

## 7. Граница отката (rollback)

- **До первой записи в новую БД** (до первого sign-in/сессии/rate-limit/доменной
  записи в новом Django): остановите новый сервис, верните в Coolify старый
  Go-образ и `DATABASE_URL` старой БД, снимите maintenance. Старая БД всё это
  время оставалась read-only/неизменной, поэтому откат безопасен.
- **После первой записи в новую БД**: возвращать Go на старую БД нельзя — новые
  данные в новой БД были бы потеряны/рассинхронизированы. Допустим только откат
  восстановлением новой БД из резервной копии новой БД и/или forward fix
  (исправление и повторный деплой). Старая БД остаётся read-only справочным
  резервом и не становится снова рабочей.
- Учтите, что smoke-вход создаёт сессию и запись rate limit в новой БД — это уже
  первая запись. Если нужен чистый откат на Go, не выполняйте пишущие smoke-
  действия до окончательного решения о переключении (или заранее планируйте
  восстановление новой БД).

## 8. Soak и удаление старой БД

1. Оставьте старую БД в read-only/резервной копии на soak-период (обычно
   7–14 дней), сохраняя дампы и доступ только для чтения/восстановления.
2. После soak-периода, отсутствия инцидентов и подтверждения, что откат на Go
   не нужен:
   - удалите старый Go-сервис/переменные окружения с доступом к старой БД в
     Coolify, отзовите старые credentials;
   - удалите/уничтожьте старую БД и её снапшоты согласно retention-политике
     (при необходимости оставьте финальный зашифрованный архив дампа);
   - удалите временные отчёты ETL, если они содержат чувствительные метаданные,
     и убедитесь, что в логах нет паролей/секретов/хешей.
