# accounts — notas

Usuarios, roles, login local y OIDC, tokens, y la implementación del puerto de identidad
(`Actor`) que usan los demás módulos. Antes de tocarlo, lee
[security.md](../../../docs/rules/security.md). Es el único módulo que usa `User` en sus rutas.

## Autenticación y autorización

- **JWT HS256** firmado con `SECRET_KEY` (`python-jose`).
  - Access token: `sub`, `username`, `role`, `type=access`, caduca a los minutos de Configuración › Sesión (15 por defecto).
- **Sesiones (1.9a, B-067)**: el refresh token no es un JWT. Es `<id de sesión>.<secreto>` y la tabla `auth_sessions`
  guarda solo el SHA-256 del secreto vigente.
  - `SessionTokens.open` la crea dentro del login (local y OIDC), que la guarda en el mismo `commit`.
  - `RefreshSession` bloquea la fila (`SELECT … FOR UPDATE`) y cambia el secreto. Un secreto que no es el vigente
    revoca la sesión (`reused`): puede ser un token copiado. Excepción: el recién sustituido
    (`previous_token_hash`) sirve una vez más durante «Margen al renovar» (30 s), para dos pestañas que renuevan a la
    vez (respuesta del usuario, 2026-11-28).
  - Duraciones (`SessionPolicy`, de Configuración › Sesión): sin «Recuérdame», fija desde el login; con él, se alarga
    en cada uso. Nunca pasa del tope desde el login.
  - `Logout` revoca la sesión de un token vigente e ignora lo demás. `ResetPassword` revoca todas las del usuario.
  - La cookie (`refresh_token`, `httpOnly`, `SameSite=Strict`, `Path=/auth`) la ponen y la borran las rutas, según
    «Entrega del refresh token». El access token sigue sin estado: tras un logout vale hasta que caduca.
  - `client` separa la API (refresh rotatorio) del backoffice (1.9c), cuya cookie guarda el token sin rotar y
    `ResolveBackofficeSession` comprueba en cada petición. Un token de un cliente no vale en el otro.
  - El token de acceso lleva `sid` (1.9c), que `get_current_session_id` lee para marcar o conservar la actual.
  - Listar y cerrar (`application/session_management.py`): las propias en `/auth/sessions`; las de otro usuario en
    `/users/{id}/sessions` y en la pantalla «Sesiones», con la regla de rangos de `/users` y auditadas.
  - Se cierran solas (B-136): al cambiar la contraseña (`password_changed`; la propia conserva la sesión actual) y al
    desactivar (`deactivated`).
  - Purga: la orden `accounts.sessions.purge` (tarea diaria a las 03:45) borra las cerradas o caducadas hace más de
    «Conservar sesiones cerradas» (30 días; 0, nunca).
- `get_current_user` / `get_optional_current_user` (`accounts/wiring.py`) decodifican, cargan el usuario y
  rechazan inexistentes o inactivos. Rellenan el contexto de logging y `request.state.authenticated_user`.
- `require_admin` / `require_super_admin` = `require_role_at_least(role)`. Las usa `accounts`.
- **Nombres para otros módulos** (B-104): `UserNames` (`public.py`) da usuario, nombre visible y si hay avatar de varias
  cuentas en una consulta, y la imagen de una. Quien los enseña guarda el id y los pide en cada respuesta, así que un cambio de nombre se ve al momento.
- Identidad para el resto de módulos (paso 0.6):
  - `Actor(id, role)` y `Role` viven en `app/shared/domain/actor.py`. `UserRole` es otro nombre de `Role`.
  - Las rutas de `videos`, `media`, `catalog` e `interactions` usan `get_current_actor`, `get_optional_current_actor`,
    `require_admin_actor` y `require_super_admin_actor` de `app/shared/wiring.py`.
  - `shared` solo declara esas dependencias (el puerto). `accounts` las implementa (`get_current_actor_from_user`, a partir
    de `get_current_user`) y `app.bootstrap` las conecta con `app.dependency_overrides` al crear la app.
  - Los tests que simulan `get_current_user` siguen valiendo, porque la implementación pasa por ahí.
- **Un usuario repetido deshace solo su cambio** (`begin_nested`), al crear y al editar, no el resto de la transacción (B-105).
- Roles con rango: `user`(1) < `admin`(2) < `super_admin`(3).
  - `can_create_user_with_role`: super_admin crea admin/user, admin crea user; nadie crea super_admin.
  - `can_manage_user`: solo se gestiona a rangos estrictamente inferiores (más uno mismo, con límites).
- Login local: solo usuarios con `auth_provider=local`; contraseñas con bcrypt.
- **OIDC (Keycloak)** cuando está activado en Configuración › Inicio de sesión OIDC (`OidcSettings`; los nombres de abajo son sus campos):
  1. `GET /auth/oidc/authorize?return_to=...` → genera `state` (JWT firmado, aud `oidc-login`, 10 min,
     con `frontend_origin` validado contra `allowed_frontend_domains` o, en su defecto, los orígenes de CORS).
  2. El proveedor redirige a `redirect_uri` (`GET /auth/oidc/callback`).
  3. La API canjea el `code`, busca usuario por `oidc_subject` o lo crea (username derivado de email/nombre,
     rol `default_role` (`user` o `admin`), o `admin` si pertenece a `admin_group` **solo al crearse**).
  4. Abre una sesión sin «Recuérdame» que espera canje (`exchange_until`, 1 min) y redirige 303 a
     `<frontend_origin><frontend_callback_path>?code=...&return_to=...`. Ningún token va en la URL (decisión 29, B-003).
     Si falla, la misma redirección lleva `error`: `inactive_user` (cuenta desactivada) u `oidc_login_failed`.
  5. El frontend llama a `POST /auth/oidc/exchange {code}` (`ExchangeCode`): el código, de un solo uso, se cambia por el
     primer refresh token y la sesión queda activa. Mientras espera, la sesión no se renueva. El hash del código
     queda en `exchange_code_hash`: si vuelve, la sesión se revoca (`code_reused`).
  - Existe también `POST /auth/oidc/callback` para que un cliente canjee el `code` por JSON.
  - Una cuenta local y una OIDC se unen con la fusión de cuentas (B-082, abajo).

## Fusión de cuentas (B-082, decisión 40)

Plan [2026-11-30-fusion-cuentas.md](../../../docs/plans/archive/2026-11-30-fusion-cuentas.md).

- Solo una cuenta local con una SSO, las dos activas, y solo la hace un super admin (`domain/merge.py`, `plan_merge`).
  Cada campo de `MERGE_FIELDS` (usuario, nombre, bio, avatar, rol) toma el valor de la cuenta elegida, y si no se elige,
  el de la que se queda. La fusión se rechaza si la instancia se queda sin ningún super admin.
- `MergeUsers` hace en una transacción:
  - bloquea la cuenta eliminada y la renombra a `merged-<id>`: libera su usuario y la marca para el último paso;
  - la que se queda conserva su UUID; si era la local, recibe la identidad SSO (`move_oidc_identity`) y pierde la
    contraseña (`OIDC_PASSWORD_HASH`);
  - cierra las sesiones de las dos (`merged`);
  - audita `user.merge`;
  - escribe `accounts.users.merged` en el outbox.
- El flujo `accounts.users.merge` del orquestador termina con `jobs.accounts.user.delete_merged`
  (`DeleteRemovedAccount`). La cuenta no se borra antes porque la base borraría en cascada sus clips, favoritos y
  comentarios. Solo se borra si sigue bloqueada con el nombre `merged-<id>`.
- Antes de borrarla, `videos`, `interactions`, `access` y `clippers` pasan lo suyo a la que se queda (ver el
  `AGENTS.md` de cada uno). Todos los pasos se pueden repetir.
- La auditoría, el historial de ajustes y el autor de las reglas de acceso no se reasignan: son historia (respuesta del
  usuario, 2026-11-30).
- Se hace desde la pantalla «Fusionar cuentas» (`MergeAccounts`, ruta `users-merge`); no hay endpoint de API.

## Diagramas

El login local con su refresh y su logout, y el login OIDC, están en [flows.md](flows.md).

## Pendiente

- Sesiones con estado, rotación y cookie (B-067, paso 1.9) y código OIDC de un solo uso en vez de
  tokens en la URL (B-003; decisiones 25 y 29).
