# accounts — notas

Usuarios, roles, login local y OIDC, tokens, y la implementación del puerto de identidad
(`Actor`) que usan los demás módulos. Antes de tocarlo, lee
[security.md](../../../docs/rules/security.md). Es junto con `admin` el único módulo que usa `User`
en sus rutas.

## Autenticación y autorización

- **JWT HS256** firmado con `SECRET_KEY` (`python-jose`).
  - Access token: `sub`, `username`, `role`, `type=access`, caduca a los minutos de Configuración › Sesión (15 por defecto).
  - Refresh token: `sub`, `type=refresh`, caduca a los días de Configuración › Sesión (7 por defecto). Sin estado en servidor:
    no hay revocación ni rotación con lista negra.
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
  4. Redirige 303 a `<frontend_origin><frontend_callback_path>?access_token=...&refresh_token=...`.
  - Existe también `POST /auth/oidc/callback` para que un cliente canjee el `code` por JSON.
  - No hay enlace entre cuenta local y OIDC (backlog B-019).

## Diagrama: login local y refresh

```mermaid
sequenceDiagram
    autonumber
    participant C as Cliente
    participant API as /auth
    participant LU as LoginUser
    participant UR as UserRepository
    participant JWT as JwtService

    C->>API: POST /auth/login (JSON o form)
    API->>LU: execute(username, password)
    LU->>UR: get_by_username
    alt no existe, no es local, contraseña incorrecta
        LU-->>API: InvalidCredentialsError
        API-->>C: 401
    else inactivo
        LU-->>API: InactiveUserError
        API-->>C: 403
    else correcto
        LU->>UR: update(last_login_at)
        LU->>LU: UnitOfWork.commit()
        LU->>JWT: access (15 min) + refresh (7 días)
        API-->>C: 200 {access_token, refresh_token, user}
    end

    Note over C,API: Más tarde, el access token caduca
    C->>API: POST /auth/refresh {refresh_token}
    API->>JWT: decode_refresh_token (type=refresh)
    API->>UR: get_by_id; debe existir y estar activo
    API-->>C: 200 con un par nuevo (sin estado en servidor; el anterior sigue siendo válido)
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
    OL-->>API: access + refresh
    API-->>B: 303 a frontend_origin + frontend_callback_path?access_token&refresh_token&return_to
    Note over B: Alternativa: POST /auth/oidc/callback {code, state} → tokens en JSON
```

## Pendiente

- Sesiones con estado, rotación y cookie (B-067, paso 1.9) y código OIDC de un solo uso en vez de
  tokens en la URL (B-003; decisiones 25 y 29).
- Enlace entre cuenta local y OIDC: lo cubre la fusión de cuentas (B-082, decisión 40).
