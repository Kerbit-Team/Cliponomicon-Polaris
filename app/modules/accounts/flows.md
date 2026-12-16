# accounts — diagramas de login

Las reglas están en [AGENTS.md](AGENTS.md); aquí, cómo se encadenan las piezas.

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
    API-->>B: 303 a frontend_origin + frontend_callback_path?code&return_to (o ?error&return_to si falla)
    B->>API: POST /auth/oidc/exchange {code} (antes de 1 min)
    API-->>B: 200 {access_token, user} + refresh token en cookie o cuerpo
    Note over B: Alternativa: POST /auth/oidc/callback {code, state} con el código del proveedor
```
