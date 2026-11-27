# settings — notas

Configuración persistida que el owner edita desde el backoffice (decisión 32). La regla de uso
está en [code.md](../../../docs/rules/code.md) › Configuración.

## Configuración persistida

Implementa la decisión 32 (paso 1.3a). Lo que el owner ajusta desde el backoffice vive en el módulo `settings`, no en el `.env`.

- **Secciones:** cada módulo declara la suya en su `public.py` como subclase de `SettingsSection` (Pydantic, inmutable):
  `section_key`, `section_title` y un campo por ajuste con `Field(default, ge/le, title, description)`; los secretos son
  `SecretStr | None`. `app/bootstrap/settings_sections.py` las lista y `create_app` las registra.
- **Leer:** `read_settings(InteractionsSettings).max_reactions_per_user`, en cada uso (no al importar ni en el constructor),
  para que el cambio se aplique sin reiniciar. El caso de uso recibe una función (`lambda: read_settings(...).campo`) desde `wiring.py`.
- **Almacén en memoria** (`SettingsStore`, uno por proceso): carga todo de `setting_values` la primera vez y cada 60 s;
  el proceso que guarda lo invalida al momento. Las lecturas no tocan MySQL. Si la carga falla, usa los valores por defecto,
  lo registra y reintenta a los 5 s. Un valor guardado que ya no es válido (p. ej. el límite cambió en el código) o un secreto
  que no se puede descifrar se ignoran con un aviso en el log y se usa el valor por defecto de ese campo.
- **Guardar** (`UpdateSettings`): valida la sección entera; solo registra lo que cambia; si el valor es el por defecto, borra
  la fila; cada cambio va a `setting_changes` con el autor (`sub` y nombre de la identidad del backoffice). Un secreto vacío
  significa «no cambiar». **Restaurar** (`RestoreSetting`) pone el valor de antes de un cambio y lo apunta como cambio nuevo.
- **Secretos:** Fernet con `ENCRYPTION_KEY` (distinta de `SECRET_KEY`). Sin llave, guardar un secreto da error claro; el resto
  de ajustes funciona igual. Ni el formulario ni el historial ni los logs muestran su valor.
- **Backoffice:** `settings/entrypoints/backoffice.py` genera, por sección, el formulario (`settings/<key>`) y el historial
  (`settings/<key>/history`, solo lectura), los dos con `@eyes_only(roles=["super_admin"])`. Etiqueta = `title`, ayuda =
  `description`. Tipos admitidos (`field_adapter`): `int`, `float`, `bool`, `str`, `X | None` (campo que puede quedar vacío),
  `list[str]` (caja de texto, un valor por línea), `Enum` (desplegable) y secretos. Otro tipo falla al arrancar.
- **Cómo llega a la infraestructura:** los adaptadores no leen la configuración; la reciben al construirse. El `wiring.py`
  del módulo hace `read_settings(...)` en cada `get_*` (una vez por petición) y les pasa los valores: `JwtService`
  (duraciones), `KeycloakOidcProvider` (la sección entera), `LocalVideoStorage` (`UploadSettings`), `RqVideoProcessingQueue`
  (reintentos y tiempo), `SteamClient`/`SteamGridDbClient` (clave y URL). El worker hace lo mismo con Discord y la cola.
- **CORS:** `app/bootstrap/cors.py` (`SettingsCORSMiddleware`) lee `CorsSettings` en cada petición y delega en el
  `CORSMiddleware` de Starlette, que guarda mientras los orígenes no cambien. Sin orígenes no añade cabeceras.
- **Secciones actuales** (`app/bootstrap/settings_sections.py`, en el orden del menú): `accounts` (Sesión, Inicio de sesión
  OIDC, CORS), `videos` (Vídeos), `media` (Subidas, Procesado, Aviso en Discord), `interactions` (Interacciones) y `steam`
  (Steam y SteamGridDB). En el `.env` (`config.settings.Settings`) solo queda arranque y conexión; `APP_NAME`,
  `APP_VERSION`, `JWT_ALGORITHM` y `VIDEO_PROCESSING_QUEUE_NAME` son constantes del mismo fichero.
- **Pendiente:** la señal de recarga por NATS (paso 1.5); hasta entonces, los otros procesos tardan hasta 60 s.

```mermaid
sequenceDiagram
    autonumber
    participant SA as super_admin
    participant BO as Formulario (backoffice)
    participant UC as UpdateSettings
    participant DB as MySQL (setting_values / setting_changes)
    participant ST as SettingsStore (memoria)
    participant API as Caso de uso (p. ej. ReactToVideo)
    SA->>BO: cambia un valor y pulsa Guardar
    BO->>UC: execute(sección, valores, autor)
    UC->>UC: valida con la clase Pydantic
    UC->>DB: guarda o borra el valor + fila de historial (commit)
    UC->>ST: invalidate()
    API->>ST: read_settings(Sección)
    ST->>DB: recarga (solo si está invalidado o han pasado 60 s)
    ST-->>API: sección con el valor nuevo
```

## Pendiente

- Señal de recarga por NATS para los demás procesos (B-127).
