# Tests

Se lee antes de escribir o cambiar un test. La raíz enuncia las reglas; aquí están su detalle.
Sale de la antigua persona `qa` y de la sección de tests de `development.md`.

## Las marcas

Cada test lleva una marca, `@pytest.mark.<marca>` (definidas en `pytest.ini`):

| Marca | Prueba | Contra |
|---|---|---|
| `unit` | dominio y casos de uso | fakes de `tests/fakes.py` |
| `http` | contrato, permisos y códigos de error de una ruta | `TestClient` con `app.dependency_overrides` |
| `db` | repositorios y transacciones | un fichero SQLite temporal con claves foráneas (`tests/db/conftest.py`) |
| `integration` | bases de datos, NATS o Redis reales | servicios reales; se salta si falta su variable |

**`./run engines` repite los `db` en MySQL, MariaDB y PostgreSQL** (B-096), con las tablas que crean las migraciones, y añade
`tests/integration/test_database_engines.py`: candado, copias, migraciones y comparación de textos. Corre en la imagen de
Polaris, que trae los programas de copias. Se lanza al tocar modelos, migraciones, consultas, el candado o las copias.

**`./run test` y `./run check` ejecutan `unit or http or db`**, sin red ni servicios: es lo que
debe ejecutar la CI de devops.

## Cómo se escriben

- **`tests/fakes.py` tiene dobles en memoria de todos los puertos** y `tests/factories.py` crea
  entidades. Un fake se mantiene fiel al comportamiento del adaptador real: un fake que acepta lo
  que el real rechaza esconde bugs.
- **Tests HTTP**: fixtures `app` y `client` de `tests/conftest.py`, y
  `app.dependency_overrides[get_x] = lambda: fake`.
- **Ajustes**: el fixture automático `stored_settings` aísla el almacén; sin nada guardado, cada
  test ve los valores por defecto. Otro valor, con `configure(UploadSettings, max_size_mb=1)` (los
  secretos se pasan en claro y se cifran solos).
- **Pantallas del backoffice**: con `mateu_ui.testing.MateuTest` o la API de Mateu
  (`POST /backoffice/mateu/v3/sync/<ruta>`); ver [backoffice.md](backoffice.md).
- **Sin dependencias de orden ni de reloj real** cuando se pueda evitar: el reloj entra por un
  puerto o se fija en el test.

## Qué se prueba

- **La lógica lleva sus tests en la misma rama desde el principio**: caso de uso (`unit`) y
  endpoint (`http`). Un repositorio nuevo, su test `db`.
- **Todo cambio de contrato HTTP viene con su test HTTP actualizado.**
- **Un test por regla de permiso nueva o cambiada**, con los casos límite: anónimo y
  autenticado, cada rol, propietario y no propietario, recurso inexistente, idempotencia, límites.
- **Un bug confirmado lleva su test de regresión**, que falla antes del arreglo.
- **El procesado de vídeo** prueba el ciclo `pending → processing → ready | failed` y la entrega
  (`/stream`, `/thumbnail`, `/download`); ver [media.md](media.md).
- **`integration` solo cuando aporta**, y siempre opcional.
- **Un test que falla a veces no se reintenta**: se arregla o se borra. Si es de tu rama, en ella;
  si ya fallaba en `develop`, en una rama `fix/` aparte.

## Tests de integración

Los de base de datos van con `./run engines`. Los demás se saltan si falta su variable. **NATS tiene su servicio de
pruebas**, `nats-test` (profile `test`, `127.0.0.1:4223`, vacío en cada arranque): el NATS del
stack tiene el consumidor `jobs` real, que choca con el del test (B-129).

| Prueba | Variable |
|---|---|
| Bus de eventos | `NATS_INTEGRATION_URL=nats://localhost:4223`, tras `docker compose -f docker-compose.dev.yml --profile test up -d nats-test` (crea los streams si faltan y borra sus consumidores y mensajes al acabar) |
| Caché de la ACL | `REDIS_INTEGRATION_URL=redis://host:6379/15`: una base que el stack no use, porque el test la vacía al empezar y al acabar |

Se lanzan con `./run test -m integration`.

## Hecho

**Nada se da por verificado sin haberlo ejecutado.** El informe dice el comando, el número de
tests y el resultado; si algo falla, la salida relevante. Si algo no se pudo ejecutar, se dice.
