# accounts — notas

Usuarios, roles, login local y OIDC, tokens, y la implementación del puerto de identidad
(`Actor`) que usan los demás módulos. Antes de tocarlo, lee
[security.md](../../../docs/rules/security.md). Es junto con `admin` el único módulo que usa `User`
en sus rutas.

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
- `require_admin` / `require_super_admin` = `require_role_at_least(role)`. Las usan `accounts` y `admin`.
- Identidad para el resto de módulos (paso 0.6):
  - `Actor(id, role)` y `Role` viven en `app/shared/domain/actor.py`. `UserRole` es otro nombre de `Role`.
  - Las rutas de `videos`, `media`, `catalog` e `interactions` usan `get_current_actor`, `get_optional_current_actor`,
    `require_admin_actor` y `require_super_admin_actor` de `app/shared/wiring.py`.
  - `shared` solo declara esas dependencias (el puerto). `accounts` las implementa (`get_current_actor_from_user`, a partir
    de `get_current_user`) y `app.bootstrap` las conecta con `app.dependency_overrides` al crear la app.
  - Los tests que simulan `get_current_user` siguen valiendo, porque la implementación pasa por ahí.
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
  5. El frontend llama a `POST /auth/oidc/exchange {code}` (`ExchangeCode`): el código, de un solo uso, se cambia por el
     primer refresh token y la sesión queda activa. Mientras espera, la sesión no se renueva. El hash del código
     queda en `exchange_code_hash`: si vuelve, la sesión se revoca (`code_reused`).
  - Existe también `POST /auth/oidc/callback` para que un cliente canjee el `code` por JSON.
  - No hay enlace entre cuenta local y OIDC (backlog B-019).

## Diagrama: login local, refresh y logout

```mermaid
sequenceDiagram
    autonumber
    participant C as Cliente
    participant API as /auth
    participant LU as LoginUser
    participant ST as SessionTokens
    participant RS as RefreshSession
    participant DB as users y auth_sessions

    C->>API: POST /auth/login (JSON o form, remember_me)
    API->>LU: execute(username, password, remember)
    LU->>DB: get_by_username
    alt no existe, no es local, contraseña incorrecta
        LU-->>API: InvalidCredentialsError
        API-->>C: 401
    else inactivo
        LU-->>API: InactiveUserError
        API-->>C: 403
    else correcto
        LU->>DB: update(last_login_at)
        LU->>ST: open(user, remember)
        ST->>DB: add(sesión con hash del secreto)
        LU->>LU: UnitOfWork.commit()
        API-->>C: 200 {access_token, refresh_token: null} + cookie refresh_token
    end

    Note over C,API: Más tarde, el access token caduca
    C->>API: POST /auth/refresh (cookie o cuerpo)
    API->>RS: execute(token)
    RS->>DB: get(id de sesión) FOR UPDATE
    alt sin sesión, caducada o revocada
        API-->>C: 401 y borra la cookie
    else el secreto no es el vigente
        RS->>DB: revocar (reused) y commit
        API-->>C: 401 y borra la cookie
    else vigente y usuario activo
        RS->>DB: secreto nuevo, último uso y caducidad; commit
        API-->>C: 200 con access token nuevo + cookie nueva
    end

    C->>API: POST /auth/logout (cookie o cuerpo)
    API->>DB: revocar (logout) si el token es el vigente
    API-->>C: 204 y borra la cookie
```

## Diagrama: login OIDC

```mermaid
sequenceDiagram
    autonumber
    participant B as Navegador (frontend o backoffice)
    participant API as API /auth/oidc
    participant KC as Proveedor OIDC
    participant OL as OidcLogin
    participant UR as UserRepository

    B->>API: GET /auth/oidc/authorize?return_to=...
    API->>API: valida el dominio de return_to (allowed_frontend_domains o CORS)
    API->>API: state = JWT firmado (aud oidc-login, 10 min, frontend_origin, return_to)
    API-->>B: {authorization_url, state}
    B->>KC: redirección a authorization_url
    KC-->>B: login del usuario
    KC->>API: GET /auth/oidc/callback?code&state (redirect_uri)
    API->>API: valida state
    API->>OL: execute(code)
    OL->>KC: canje code → tokens y verificación con JWKS
    OL->>UR: get_by_oidc_subject
    alt no existe
        OL->>UR: create (username único, rol por defecto, o admin si está en admin_group)
    else existe
        OL->>UR: update claims (nombre, email, grupos)
    end
    OL->>OL: UnitOfWork.commit()
    OL->>UR: update(last_login_at)
    OL->>OL: UnitOfWork.commit()
    OL-->>API: código de un solo uso (sesión esperando canje)
    API-->>B: 303 a frontend_origin + frontend_callback_path?code&return_to
    B->>API: POST /auth/oidc/exchange {code} (antes de 1 min)
    API-->>B: 200 {access_token, user} + refresh token en cookie o cuerpo
    Note over B: Alternativa: POST /auth/oidc/callback {code, state} con el código del proveedor
```

## Pendiente

- Sesiones con estado, rotación y cookie (B-067, paso 1.9) y código OIDC de un solo uso en vez de
  tokens en la URL (B-003; decisiones 25 y 29).
- Enlace entre cuenta local y OIDC: lo cubre la fusión de cuentas (B-082, decisión 40).
