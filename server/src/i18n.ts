export type Locale = "en" | "ru";

export const LOCALE_COOKIE = "gymlog_locale";

const en = {
  "home.description": "Workout diary server.",
  "hero.kicker": "Workout diary",
  "hero.line1": "Train.",
  "hero.line2": "Track.",
  "hero.line3": "Progress.",
  "hero.description":
    "Log every set, follow your records and keep the same diary on every device.",
  "hero.sync": "Gymlog sync & MCP",
  "footer.tagline": "Gymlog · workout diary",
  "common.home": "Home",
  "common.openApp": "Open Gymlog",
  "common.back": "Back",
  "common.signOut": "Sign out",
  "common.search": "Search",
  "common.filter": "Filter",
  "common.all": "All",
  "common.reset": "Reset",
  "common.view": "View",
  "common.previous": "Previous",
  "common.next": "Next",
  "common.page": "Page {page} of {pages}",
  "common.actions": "Actions",
  "common.status": "Status",
  "common.email": "Email",
  "common.name": "Name",
  "common.role": "Role",
  "common.created": "Created",
  "common.date": "Date",
  "common.none": "None",
  "common.notAvailable": "Not available",
  "language.label": "Language",
  "language.en": "English",
  "language.ru": "Russian",
  "signIn.title": "Sign in",
  "signIn.heading": "Welcome back",
  "signIn.description": "Sign in to sync your diary, or create an account. New accounts are activated after administrator approval.",
  "signIn.email": "Email",
  "signIn.password": "Password",
  "signIn.submit": "Sign in",
  "signIn.createAccount": "Create an account",
  "signIn.mcpHint":
    "If you opened this page from an MCP client, return to the client after signing in.",
  "signIn.formExpired": "The form session expired. Try again.",
  "signIn.invalidCredentials": "Invalid email or password.",
  "signIn.pendingNotice": "New registrations require approval by an administrator.",
  "signIn.deleted":
    "Your account and its server data have been deleted. If this device still has a local copy, clear it in the app under Settings → Reset.",
  "account.title": "Account",
  "account.nav.account": "My account",
  "account.heading": "Account & security",
  "account.subtitle": "Profile, password and permanent account deletion.",
  "account.profile": "Profile",
  "account.profile.description": "Details of the account signed in on this device.",
  "account.role.admin": "Administrator",
  "account.role.user": "User",
  "account.approval": "Approval",
  "account.approval.pending": "Pending",
  "account.approval.approved": "Approved",
  "account.approval.rejected": "Rejected",
  "account.approval.banned": "Banned",
  "account.security": "Password",
  "account.security.description": "Change the password used to sign in on the web and in OAuth clients.",
  "account.currentPassword": "Current password",
  "account.newPassword": "New password",
  "account.confirmPassword": "Repeat new password",
  "account.changePassword": "Change password",
  "account.security.fineprint":
    "Other sessions are signed out. The app and MCP clients must sign in again.",
  "account.passwordChanged":
    "Password changed. Other sessions were signed out; the app and MCP clients need to sign in again.",
  "account.passwordError":
    "Could not change the password. Check the current password and try again.",
  "account.danger.title": "Delete account",
  "account.danger.description":
    "Permanently deletes the account, workouts and all server data.",
  "account.delete.emailLabel": "Type your email to confirm",
  "account.delete.emailHint": "Enter {email} exactly.",
  "account.delete.lastAdminWarning":
    "You are the last active administrator. After deletion nobody will be able to approve new registrations.",
  "account.delete.lastAdminCheckbox":
    "I understand that no active administrator will remain.",
  "account.delete.submit": "Delete account permanently",
  "account.delete.error":
    "Could not delete the account. Check the password and email and try again.",
  "account.delete.lastAdminRequired":
    "Confirm that you understand the last-administrator warning.",
  "account.delete.localCopy":
    "The server cannot delete the local copy on this device. After deletion, clear it in the app under Settings → Reset.",
  "register.title": "Create account",
  "register.heading": "Create your account",
  "register.description":
    "Register with your email. An administrator reviews new accounts before the first sign-in.",
  "register.name": "Name",
  "register.email": "Email",
  "register.password": "Password",
  "register.passwordConfirm": "Repeat password",
  "register.submit": "Create account",
  "register.haveAccount": "Already have an account? Sign in",
  "register.formExpired": "The form session expired. Try again.",
  "register.invalidInput": "Check the form and try again.",
  "register.passwordMismatch": "The passwords do not match.",
  "register.passwordTooShort": "The password must be at least 8 characters.",
  "register.passwordTooLong": "The password must be at most 200 characters.",
  "register.nameRequired": "Enter your name.",
  "register.invalidEmail": "Enter a valid email address.",
  "register.rateLimited": "Too many registration attempts. Try again later.",
  "register.unavailable": "Registration is temporarily unavailable. Try again later.",
  "register.successTitle": "Registration submitted",
  "register.successMessage":
    "If this email can be registered, an account has been created. An administrator must approve it before you can sign in. If the address already had an account, nothing changed.",
  "register.successSignIn": "Go to sign in",
  "register.approvalNote": "You will be able to sign in after approval.",
  "consent.title": "Consent",
  "consent.heading": "Allow access?",
  "consent.request": "{client} is requesting access to your workout diary.",
  "consent.user": "User: {email}",
  "consent.clientId": "Client ID: {id}",
  "consent.allow": "Allow",
  "consent.deny": "Deny",
  "consent.invalidLinkTitle": "Invalid link",
  "consent.invalidLinkMessage": "The consent link expired. Start sign-in again.",
  "consent.errorTitle": "Error",
  "consent.missingClientId": "client_id is missing.",
  "consent.expiredTitle": "Session expired",
  "consent.csrfFailed": "CSRF check failed. Open the consent page again.",
  "consent.failedTitle": "Could not process consent",
  "consent.failedMessage": "Try starting sign-in again.",
  "scope.gymlog:read": "Read workouts and exercises",
  "scope.gymlog:write": "Write workouts and exercises",
  "scope.openid": "Basic profile (OpenID)",
  "scope.profile": "Profile",
  "scope.email": "Email",
  "scope.offline_access": "Access without signing in again (refresh token)",
  "message.home": "Back to home",
  "security.rateLimited":
    "Too many attempts. Try again in {seconds} seconds.",
  "security.forbiddenTitle": "Request rejected",
  "security.forbiddenMessage": "The request did not come from this application.",
  "admin.title": "Administration",
  "admin.noAccessTitle": "Administrator access required",
  "admin.noAccessMessage": "This page is available only to administrators.",
  "admin.nav.dashboard": "Dashboard",
  "admin.nav.users": "Users",
  "admin.nav.workouts": "Workouts",
  "admin.nav.audit": "Audit",
  "admin.nav.account": "My account",
  "admin.dashboard.heading": "Dashboard",
  "admin.dashboard.subtitle": "Accounts, approval requests and diary health.",
  "admin.dashboard.users": "Users",
  "admin.dashboard.pending": "Awaiting approval",
  "admin.dashboard.active": "Active users",
  "admin.dashboard.banned": "Banned",
  "admin.dashboard.admins": "Administrators",
  "admin.dashboard.workouts": "Workouts",
  "admin.dashboard.deletedWorkouts": "Deleted workouts",
  "admin.dashboard.queue": "Registration queue",
  "admin.dashboard.noPending": "No registrations are waiting for approval.",
  "admin.dashboard.recentAudit": "Recent administrator activity",
  "admin.dashboard.openUsers": "Open users",
  "admin.dashboard.noAudit": "No administrator actions yet.",
  "admin.users.heading": "Users",
  "admin.users.subtitle": "Search accounts, review registrations and manage access.",
  "admin.users.searchPlaceholder": "Email or name",
  "admin.users.statusFilter": "Account status",
  "admin.users.empty": "No users match this filter.",
  "admin.users.user": "User",
  "admin.users.actions": "Actions",
  "admin.users.manage": "Manage",
  "admin.users.access": "Role and access",
  "admin.users.approve": "Approve",
  "admin.users.reject": "Reject",
  "admin.users.ban": "Ban",
  "admin.users.unban": "Unban",
  "admin.users.makeAdmin": "Make admin",
  "admin.users.makeUser": "Make user",
  "admin.users.banReason": "Ban reason (optional)",
  "admin.users.banReasonPlaceholder": "Shown only to administrators",
  "admin.users.self": "This is your account.",
  "admin.users.lastAdmin": "The last active administrator cannot be demoted or banned.",
  "admin.users.deletePermanently": "Delete permanently",
  "admin.users.deleteHint":
    "Permanently deletes the account, workouts and OAuth grants. The local copy stays on the user's device until they clear it in the app under Settings → Reset.",
  "admin.users.deleteConfirmLabel": "Type {email} to confirm",
  "admin.users.deleteSubmit": "Delete user",
  "admin.users.deleteSelf": "Delete your own account from My account.",
  "admin.users.deleteLastAdmin": "The last active administrator cannot be deleted.",
  "admin.users.actionFailed": "The action could not be completed.",
  "admin.users.notFound": "User not found.",
  "admin.users.cannotUnban": "This registration must be approved first.",
  "admin.users.status.pending": "Pending",
  "admin.users.status.approved": "Active",
  "admin.users.status.rejected": "Rejected",
  "admin.users.status.banned": "Banned",
  "admin.users.status.admin": "Admin",
  "admin.workouts.heading": "Workouts",
  "admin.workouts.subtitle": "Inspect user diaries, soft-delete and restore entries.",
  "admin.workouts.emailFilter": "User email",
  "admin.workouts.dateFilter": "Date",
  "admin.workouts.idFilter": "Workout ID",
  "admin.workouts.statusFilter": "Entry status",
  "admin.workouts.empty": "No workouts match this filter.",
  "admin.workouts.workout": "Workout",
  "admin.workouts.user": "User",
  "admin.workouts.note": "Note",
  "admin.workouts.open": "Details",
  "admin.workouts.delete": "Soft-delete",
  "admin.workouts.restore": "Restore",
  "admin.workouts.active": "Active",
  "admin.workouts.deleted": "Deleted",
  "admin.workout.heading": "Workout details",
  "admin.workout.back": "Back to workouts",
  "admin.workout.owner": "Owner",
  "admin.workout.deletedAt": "Deleted at",
  "admin.workout.exercises": "Exercises",
  "admin.workout.exercise": "Exercise",
  "admin.workout.sets": "Sets",
  "admin.workout.weight": "Weight, kg",
  "admin.workout.reps": "Reps",
  "admin.workout.setDeleted": "Deleted",
  "admin.workout.noExercises": "This workout has no exercises.",
  "admin.workout.noSets": "No sets.",
  "admin.workout.audit": "Audit for this workout",
  "admin.workout.noAudit": "No administrator actions for this workout.",
  "admin.workout.deleteHint": "Soft-delete keeps the rows and hides the workout from sync and MCP.",
  "admin.workout.restoreHint": "Restoring makes the workout visible to the owner again.",
  "admin.audit.heading": "Audit log",
  "admin.audit.subtitle": "Registrations and administrator actions. Passwords and tokens are never recorded.",
  "admin.audit.actor": "Actor",
  "admin.audit.action": "Action",
  "admin.audit.target": "Target",
  "admin.audit.when": "When",
  "admin.audit.empty": "No audit entries yet.",
  "admin.audit.system": "System",
  "admin.notice.approved": "Registration approved.",
  "admin.notice.rejected": "Registration rejected.",
  "admin.notice.banned": "User banned.",
  "admin.notice.unbanned": "User unbanned.",
  "admin.notice.roleUpdated": "Role updated.",
  "admin.notice.workoutDeleted": "Workout soft-deleted.",
  "admin.notice.workoutRestored": "Workout restored.",
  "admin.notice.userDeleted": "User and all server data deleted.",
  "admin.notice.deleteConfirm": "The email did not match. Nothing was deleted.",
  "admin.notice.actionFailed": "The action could not be completed.",
  "admin.robots": "noindex, nofollow",
} as const;

type MessageKey = keyof typeof en;

const ru: Record<MessageKey, string> = {
  "home.description": "Сервер дневника тренировок.",
  "hero.kicker": "Дневник тренировок",
  "hero.line1": "Тренируйся.",
  "hero.line2": "Записывай.",
  "hero.line3": "Прогрессируй.",
  "hero.description":
    "Записывайте каждый подход, следите за рекордами и держите один дневник на всех устройствах.",
  "hero.sync": "Синхронизация и MCP",
  "footer.tagline": "Gymlog · дневник тренировок",
  "common.home": "Главная",
  "common.openApp": "Открыть Gymlog",
  "common.back": "Назад",
  "common.signOut": "Выйти",
  "common.search": "Найти",
  "common.filter": "Фильтр",
  "common.all": "Все",
  "common.reset": "Сбросить",
  "common.view": "Открыть",
  "common.previous": "Назад",
  "common.next": "Вперёд",
  "common.page": "Страница {page} из {pages}",
  "common.actions": "Действия",
  "common.status": "Статус",
  "common.email": "Email",
  "common.name": "Имя",
  "common.role": "Роль",
  "common.created": "Создан",
  "common.date": "Дата",
  "common.none": "Нет",
  "common.notAvailable": "Недоступно",
  "language.label": "Язык",
  "language.en": "Английский",
  "language.ru": "Русский",
  "signIn.title": "Вход",
  "signIn.heading": "С возвращением",
  "signIn.description": "Войдите, чтобы синхронизировать дневник, или создайте аккаунт. Новые аккаунты активируются после одобрения администратором.",
  "signIn.email": "Email",
  "signIn.password": "Пароль",
  "signIn.submit": "Войти",
  "signIn.createAccount": "Создать аккаунт",
  "signIn.mcpHint":
    "Если вы открыли эту страницу из MCP-клиента, после входа вернитесь в клиент.",
  "signIn.formExpired": "Сессия формы истекла. Попробуйте снова.",
  "signIn.invalidCredentials": "Неверный email или пароль.",
  "signIn.pendingNotice": "Новые регистрации требуют одобрения администратора.",
  "signIn.deleted":
    "Аккаунт и его данные на сервере удалены. Если на этом устройстве осталась локальная копия, очистите её в приложении: Настройки → Сброс.",
  "account.title": "Аккаунт",
  "account.nav.account": "Мой аккаунт",
  "account.heading": "Аккаунт и безопасность",
  "account.subtitle": "Профиль, пароль и полное удаление аккаунта.",
  "account.profile": "Профиль",
  "account.profile.description": "Данные аккаунта, под которым выполнен вход на этом устройстве.",
  "account.role.admin": "Администратор",
  "account.role.user": "Пользователь",
  "account.approval": "Одобрение",
  "account.approval.pending": "Ожидает",
  "account.approval.approved": "Одобрен",
  "account.approval.rejected": "Отклонён",
  "account.approval.banned": "Забанен",
  "account.security": "Пароль",
  "account.security.description": "Смена пароля для входа на сайте и в OAuth-клиентах.",
  "account.currentPassword": "Текущий пароль",
  "account.newPassword": "Новый пароль",
  "account.confirmPassword": "Повторите новый пароль",
  "account.changePassword": "Сменить пароль",
  "account.security.fineprint":
    "Остальные сессии будут завершены. Приложению и MCP-клиентам придётся войти заново.",
  "account.passwordChanged":
    "Пароль изменён. Остальные сессии завершены; приложению и MCP-клиентам нужно войти заново.",
  "account.passwordError":
    "Не удалось сменить пароль. Проверьте текущий пароль и попробуйте снова.",
  "account.danger.title": "Удаление аккаунта",
  "account.danger.description":
    "Безвозвратно удаляет аккаунт, тренировки и все данные на сервере.",
  "account.delete.emailLabel": "Введите свой email для подтверждения",
  "account.delete.emailHint": "Введите {email} без ошибок.",
  "account.delete.lastAdminWarning":
    "Вы последний активный администратор. После удаления одобрять новые регистрации будет некому.",
  "account.delete.lastAdminCheckbox":
    "Я понимаю, что активных администраторов не останется.",
  "account.delete.submit": "Удалить аккаунт навсегда",
  "account.delete.error":
    "Не удалось удалить аккаунт. Проверьте пароль и email и попробуйте снова.",
  "account.delete.lastAdminRequired":
    "Подтвердите, что вы понимаете предупреждение о последнем администраторе.",
  "account.delete.localCopy":
    "Сервер не может удалить локальную копию на этом устройстве. После удаления очистите её в приложении: Настройки → Сброс.",
  "register.title": "Создание аккаунта",
  "register.heading": "Создайте аккаунт",
  "register.description":
    "Зарегистрируйтесь по email. Новые аккаунты проверяет администратор до первого входа.",
  "register.name": "Имя",
  "register.email": "Email",
  "register.password": "Пароль",
  "register.passwordConfirm": "Повторите пароль",
  "register.submit": "Создать аккаунт",
  "register.haveAccount": "Уже есть аккаунт? Войти",
  "register.formExpired": "Сессия формы истекла. Попробуйте снова.",
  "register.invalidInput": "Проверьте форму и попробуйте снова.",
  "register.passwordMismatch": "Пароли не совпадают.",
  "register.passwordTooShort": "Пароль должен содержать не менее 8 символов.",
  "register.passwordTooLong": "Пароль должен содержать не более 200 символов.",
  "register.nameRequired": "Введите имя.",
  "register.invalidEmail": "Введите корректный email.",
  "register.rateLimited": "Слишком много попыток регистрации. Попробуйте позже.",
  "register.unavailable": "Регистрация временно недоступна. Попробуйте позже.",
  "register.successTitle": "Заявка отправлена",
  "register.successMessage":
    "Если этот email можно зарегистрировать, аккаунт создан. Администратор должен одобрить его до входа. Если аккаунт с таким адресом уже был, ничего не изменилось.",
  "register.successSignIn": "Перейти ко входу",
  "register.approvalNote": "Войти можно будет после одобрения.",
  "consent.title": "Согласие",
  "consent.heading": "Разрешить доступ?",
  "consent.request": "{client} запрашивает доступ к вашему дневнику тренировок.",
  "consent.user": "Пользователь: {email}",
  "consent.clientId": "Client ID: {id}",
  "consent.allow": "Разрешить",
  "consent.deny": "Запретить",
  "consent.invalidLinkTitle": "Ссылка недействительна",
  "consent.invalidLinkMessage": "Ссылка согласия истекла. Начните вход заново.",
  "consent.errorTitle": "Ошибка",
  "consent.missingClientId": "client_id отсутствует.",
  "consent.expiredTitle": "Сессия истекла",
  "consent.csrfFailed": "CSRF-проверка не пройдена. Откройте страницу согласия заново.",
  "consent.failedTitle": "Не удалось обработать согласие",
  "consent.failedMessage": "Попробуйте начать вход заново.",
  "scope.gymlog:read": "Чтение тренировок и упражнений",
  "scope.gymlog:write": "Запись тренировок и упражнений",
  "scope.openid": "Базовый профиль (OpenID)",
  "scope.profile": "Профиль",
  "scope.email": "Email",
  "scope.offline_access": "Доступ без повторного входа (refresh token)",
  "message.home": "На главную",
  "security.rateLimited": "Слишком много попыток. Повторите через {seconds} с.",
  "security.forbiddenTitle": "Запрос отклонён",
  "security.forbiddenMessage": "Запрос пришёл не из этого приложения.",
  "admin.title": "Администрирование",
  "admin.noAccessTitle": "Нужны права администратора",
  "admin.noAccessMessage": "Эта страница доступна только администраторам.",
  "admin.nav.dashboard": "Обзор",
  "admin.nav.users": "Пользователи",
  "admin.nav.workouts": "Тренировки",
  "admin.nav.audit": "Аудит",
  "admin.nav.account": "Мой аккаунт",
  "admin.dashboard.heading": "Обзор",
  "admin.dashboard.subtitle": "Аккаунты, заявки на регистрацию и состояние дневников.",
  "admin.dashboard.users": "Пользователи",
  "admin.dashboard.pending": "Ждут одобрения",
  "admin.dashboard.active": "Активные",
  "admin.dashboard.banned": "Забанены",
  "admin.dashboard.admins": "Администраторы",
  "admin.dashboard.workouts": "Тренировки",
  "admin.dashboard.deletedWorkouts": "Удалённые тренировки",
  "admin.dashboard.queue": "Очередь регистраций",
  "admin.dashboard.noPending": "Нет регистраций, ожидающих одобрения.",
  "admin.dashboard.recentAudit": "Последние действия администраторов",
  "admin.dashboard.openUsers": "Открыть пользователей",
  "admin.dashboard.noAudit": "Действий администраторов пока нет.",
  "admin.users.heading": "Пользователи",
  "admin.users.subtitle": "Поиск аккаунтов, проверка регистраций и управление доступом.",
  "admin.users.searchPlaceholder": "Email или имя",
  "admin.users.statusFilter": "Статус аккаунта",
  "admin.users.empty": "По этому фильтру пользователей нет.",
  "admin.users.user": "Пользователь",
  "admin.users.actions": "Действия",
  "admin.users.manage": "Управление",
  "admin.users.access": "Роль и доступ",
  "admin.users.approve": "Одобрить",
  "admin.users.reject": "Отклонить",
  "admin.users.ban": "Забанить",
  "admin.users.unban": "Разбанить",
  "admin.users.makeAdmin": "Сделать админом",
  "admin.users.makeUser": "Сделать пользователем",
  "admin.users.banReason": "Причина бана (необязательно)",
  "admin.users.banReasonPlaceholder": "Видна только администраторам",
  "admin.users.self": "Это ваш аккаунт.",
  "admin.users.lastAdmin": "Последнего активного администратора нельзя понизить или забанить.",
  "admin.users.deletePermanently": "Удалить навсегда",
  "admin.users.deleteHint":
    "Безвозвратно удаляет аккаунт, тренировки и OAuth-доступы. Локальная копия останется на устройстве пользователя, пока он не очистит её в приложении: Настройки → Сброс.",
  "admin.users.deleteConfirmLabel": "Введите {email} для подтверждения",
  "admin.users.deleteSubmit": "Удалить пользователя",
  "admin.users.deleteSelf": "Свой аккаунт удаляйте в разделе «Мой аккаунт».",
  "admin.users.deleteLastAdmin": "Последнего активного администратора нельзя удалить.",
  "admin.users.actionFailed": "Не удалось выполнить действие.",
  "admin.users.notFound": "Пользователь не найден.",
  "admin.users.cannotUnban": "Сначала нужно одобрить эту регистрацию.",
  "admin.users.status.pending": "Ожидает",
  "admin.users.status.approved": "Активен",
  "admin.users.status.rejected": "Отклонён",
  "admin.users.status.banned": "Забанен",
  "admin.users.status.admin": "Админ",
  "admin.workouts.heading": "Тренировки",
  "admin.workouts.subtitle": "Просмотр дневников, мягкое удаление и восстановление записей.",
  "admin.workouts.emailFilter": "Email пользователя",
  "admin.workouts.dateFilter": "Дата",
  "admin.workouts.idFilter": "ID тренировки",
  "admin.workouts.statusFilter": "Статус записи",
  "admin.workouts.empty": "По этому фильтру тренировок нет.",
  "admin.workouts.workout": "Тренировка",
  "admin.workouts.user": "Пользователь",
  "admin.workouts.note": "Заметка",
  "admin.workouts.open": "Детали",
  "admin.workouts.delete": "Удалить",
  "admin.workouts.restore": "Восстановить",
  "admin.workouts.active": "Активна",
  "admin.workouts.deleted": "Удалена",
  "admin.workout.heading": "Детали тренировки",
  "admin.workout.back": "К тренировкам",
  "admin.workout.owner": "Владелец",
  "admin.workout.deletedAt": "Удалена",
  "admin.workout.exercises": "Упражнения",
  "admin.workout.exercise": "Упражнение",
  "admin.workout.sets": "Подходы",
  "admin.workout.weight": "Вес, кг",
  "admin.workout.reps": "Повторы",
  "admin.workout.setDeleted": "Удалён",
  "admin.workout.noExercises": "В тренировке нет упражнений.",
  "admin.workout.noSets": "Подходов нет.",
  "admin.workout.audit": "Аудит этой тренировки",
  "admin.workout.noAudit": "Действий администраторов с этой тренировкой нет.",
  "admin.workout.deleteHint": "Мягкое удаление сохраняет строки, но скрывает тренировку из sync и MCP.",
  "admin.workout.restoreHint": "После восстановления тренировка снова видна владельцу.",
  "admin.audit.heading": "Журнал аудита",
  "admin.audit.subtitle": "Регистрации и действия администраторов. Пароли и токены не записываются.",
  "admin.audit.actor": "Кто",
  "admin.audit.action": "Действие",
  "admin.audit.target": "Объект",
  "admin.audit.when": "Когда",
  "admin.audit.empty": "Записей аудита пока нет.",
  "admin.audit.system": "Система",
  "admin.notice.approved": "Регистрация одобрена.",
  "admin.notice.rejected": "Регистрация отклонена.",
  "admin.notice.banned": "Пользователь забанен.",
  "admin.notice.unbanned": "Пользователь разбанен.",
  "admin.notice.roleUpdated": "Роль обновлена.",
  "admin.notice.workoutDeleted": "Тренировка мягко удалена.",
  "admin.notice.workoutRestored": "Тренировка восстановлена.",
  "admin.notice.userDeleted": "Пользователь и все данные на сервере удалены.",
  "admin.notice.deleteConfirm": "Email не совпал. Ничего не удалено.",
  "admin.notice.actionFailed": "Не удалось выполнить действие.",
  "admin.robots": "noindex, nofollow",
};

const dictionaries = { en, ru } as const;

export function normalizeLocale(value?: string | null): Locale | null {
  if (!value) return null;
  const base = value.trim().toLowerCase().split(/[-_]/)[0];
  if (base === "ru") return "ru";
  if (base === "en") return "en";
  return null;
}

function acceptLanguageEntries(header: string) {
  return header
    .split(",")
    .map((part, index) => {
      const [tag = "", ...params] = part.trim().split(";");
      let quality = 1;
      for (const param of params) {
        const [name, value] = param.trim().split("=");
        if (name?.toLowerCase() === "q") {
          const parsed = Number(value);
          quality = Number.isFinite(parsed) ? parsed : 0;
        }
      }
      return { tag, quality, index };
    })
    .filter((item) => item.tag && item.quality > 0)
    .sort((a, b) => b.quality - a.quality || a.index - b.index);
}

/**
 * Picks the best supported language from Accept-Language by quality, and
 * falls back to English. A single Russian tag therefore wins, while
 * `en-US,en;q=0.9,ru;q=0.8` keeps English.
 */
export function detectLocale(header?: string | null): Locale {
  if (!header) return "en";
  for (const entry of acceptLanguageEntries(header)) {
    const locale = normalizeLocale(entry.tag);
    if (locale) return locale;
  }
  return "en";
}

/**
 * Explicit `lang` (query or form) wins over the saved cookie, which wins over
 * the browser. Invalid explicit values are ignored rather than trusted.
 */
export function resolveLocale(input: {
  explicit?: string | null;
  cookie?: string | null;
  acceptLanguage?: string | null;
}): Locale {
  return (
    normalizeLocale(input.explicit) ??
    normalizeLocale(input.cookie) ??
    detectLocale(input.acceptLanguage)
  );
}

export function t(
  locale: Locale,
  key: MessageKey,
  params?: Record<string, string | number>,
) {
  const template = dictionaries[locale][key] ?? en[key];
  if (!params) return template;
  return template.replace(/\{(\w+)\}/g, (match, name: string) => {
    const value = params[name];
    return value === undefined ? match : String(value);
  });
}

export function scopeLabel(locale: Locale, scope: string) {
  const key = `scope.${scope}` as MessageKey;
  return key in en ? t(locale, key) : scope;
}
