# Notas de sesión y estado

Memoria de continuidad entre sesiones de trabajo. Añadir entradas nuevas arriba.
Aquí va el historial; el trabajo pendiente vive en `.agents/backlog.md`.
No incluir datos privados (IPs, hostnames, dominios internos, credenciales).

## 2026-11-25: fase 1, paso 1.1 (comando `app`)

- La fase 0 ya tiene los commits del usuario.
- Comando `app` (B-065 hecho), con `argparse` y sin dependencias nuevas:
  - `app/__main__.py` → `app/bootstrap/cli.py`; la imagen instala `/usr/local/bin/app`;
  - `generate-key`: 32 bytes en base64 apto para URL (compatible con Fernet para el 1.3); no carga `config.settings`, así que funciona sin `.env`;
  - `create-superuser` y `reset-password` en `accounts/entrypoints/cli.py`, con los casos de uso `CreateSuperuser` y `ResetPassword` y `open_console_commands` en `accounts/wiring.py`;
  - puerto nuevo `UserRepository.has_user_with_role`;
  - aviso en el arranque sin `super_admin` (`lifespan` de `app_factory.py`).
- Opción A acordada: `reset-password` aún no revoca tokens (no hay sesiones); apuntado en B-067.
- Se quitaron `seed_super_admin.py`, su paso en los tres compose y `SUPER_ADMIN_*` de `settings.py`, `.env.example` y el README.
- README: sección nueva «Comando app» con las tres órdenes, a petición del usuario.
- Comprobado: 225 tests en verde, `lint-imports` con 11 contratos y 78 excepciones, y en la imagen Docker: `generate-key` sin `.env`,
  aviso al arrancar, alta, segundo alta rechazado, reset y login con la contraseña nueva.
- Aviso para devops: los compose ya no ejecutan la siembra y sobran `SUPER_ADMIN_USERNAME`/`SUPER_ADMIN_PASSWORD`.
- Pendiente de commit. Mensaje propuesto: `feat: add app console command with generate-key, create-superuser and reset-password`.
- Siguiente: paso 1.2 (base del backoffice nuevo con Mateu, B-090).

## 2026-11-24: fase 0 cerrada (estado actual)

- Pasos 0.1 a 0.8 hechos; el detalle de cada uno está en la sección siguiente. Nada tiene commit todavía: el usuario los hará.
  Mensajes propuestos, uno por paso:
  - 0.1 `build: pin direct dependency versions`
  - 0.2 `build: add import-linter contracts for module boundaries`
  - 0.3 `refactor: merge auth and users modules into accounts`
  - 0.4 `refactor: split catalog and interactions modules out of videos`
  - 0.5 `refactor: extract media module from videos and shared`
  - 0.6 `refactor: add shared Actor identity port implemented by accounts`
  - 0.7 `refactor: add unit of work so repositories no longer commit`
  - 0.8 `docs: update architecture, api and agent docs after phase 0`
  - Como están en el mismo árbol de trabajo, separarlos exige `git add` por ficheros; alternativa: un solo commit `refactor: phase 0 reorganization`.
- Estado del código:
  - módulos `accounts`, `videos`, `media`, `catalog`, `interactions`, `steam`, `admin`; `shared` sin dependencias de módulos;
  - identidad con `Actor` en `shared`; unidad de trabajo con `UnitOfWork`;
  - 204 tests `unit or http or db` en verde; `lint-imports` con 11 contratos y 78 excepciones (B-086);
  - el contrato HTTP no cambia; única diferencia del OpenAPI: el enum de roles se llama `Role`.
- Aviso para devops: el comando de tests de la CI pasa a `pytest -m "unit or http or db"` (marcador `db`, paso 0.7).
- 0.8: diagramas de `architecture.md` al día (dependencias generadas de los imports reales, `commit` en los flujos,
  rutas de `media`), tabla de módulo dueño en `api.md`, módulos en `AGENTS.md`. Lo cosmético que quedaba va al backlog (B-108, B-109).
- Hallazgos de la fase 0 pendientes: B-098 a B-109.
- Siguiente: fase 1, paso 1.1 (comando `app`, B-065), según `architecture.md` › Plan de fases.

## 2026-11-16 a 2026-11-24: decisiones de arquitectura de V2

- Se repasaron uno a uno los puntos de «Cosas a decidir» de `.agents/architecture.md` (1–44). Todos están decididos salvo:
  - 41 (MultiPOV) y 42 (modo demo), aplazados a V2.1;
  - el diseño del backoffice, que se separó a `.agents/backoffice.md` (incluye el antiguo punto 45).
- Decisiones de alcance amplio:
  - Imagen única con roles `api` y `worker`.
  - Orquestador central (cerebro) que coordina todos los flujos (B-093).
  - Outbox común con relay único por candado.
  - Unidad de trabajo: los repositorios dejan de hacer `commit`.
  - Eventos y órdenes en CloudEvents.
  - Estado de los trabajos en las tablas del orquestador; sin tabla `jobs` ni stream `DEAD`.
  - Redis solo para lo reconstruible, con planes B si cae.
  - Sesiones en MySQL con rotación del refresh token, entregado en cookie `httpOnly` por defecto.
  - Toda la configuración funcional en el backoffice, sin redundancia con el `.env`.
  - Soporte de MySQL, MariaDB y PostgreSQL (B-096), con exportación neutra para mudarse de motor.
  - Corte directo sin compatibilidad con V1 (RQ, variables de entorno antiguas).
- Documentos nuevos: `.agents/events.md` (catálogo de eventos y órdenes) y `.agents/backoffice.md`.
- Backlog: nuevos B-092 a B-096. Siguiente id libre: B-097.
- Avisos que el usuario pondrá en el changelog de V2:
  - terminar todos los procesos y apagar antes de actualizar (decisión 22);
  - guardar los valores actuales del `.env` para meterlos a mano en el backoffice (decisión 32c; inventario en B-064).
- La documentación ya está en commits del usuario (`0229ac1`, `ee0c71b`).
- Fase 0, paso 0.1 hecho: dependencias directas fijadas, 187 tests en verde con Python 3.12 instalando desde cero. Pendiente de commit.
- Fase 0, paso 0.2 hecho:
  - import-linter 2.17 con 9 normas y 72 excepciones (B-086);
  - 27 `__init__.py` vacíos añadidos en `app/`, porque sin ellos import-linter no veía las carpetas;
  - `lint-imports` pasa, un import prohibido de prueba lo hace fallar, y 187 tests en verde.
  - Pendiente de commit.
- Fase 0, paso 0.3 hecho:
  - `auth` y `users` unidos en `app/modules/accounts/` con `git mv`; las rutas pasan a `auth_routes.py`/`user_routes.py` y los schemas a `auth_schemas.py`/`user_schemas.py`;
  - `users/application/user_service.py` (vacío) borrado;
  - `get_user_repository` vive ahora en `accounts/wiring.py`;
  - tests en `tests/accounts/`.
  - Comprobado: 63 rutas idénticas a las de antes, 187 tests en verde y `lint-imports` con 58 excepciones, ninguna nueva.
  - La documentación de fondo (diagramas, `api.md`) se pone al día en el 0.8.
  - Pendiente de commit.
- Fase 0, paso 0.4 hecho:
  - nuevos módulos `catalog` e `interactions`, sacados de `videos`;
  - puerto nuevo `InteractionRepository` con los métodos de favoritos y reacciones que estaban en `VideoRepository`;
  - en los tests, `FakeInteractionRepository` comparte estado con `FakeVideoRepository`, y `conftest.py` lo conecta solo en los tests HTTP;
  - los tests siguen en `tests/videos/` y `tests/http/`; separarlos por módulo se puede hacer en el 0.8.
  - Comprobado: OpenAPI idéntico al del commit anterior, 187 tests en verde y `lint-imports` con 79 excepciones (58 de antes + 21 destapadas, marcadas `B-086 0.4`).
  - Hallazgos apuntados: B-098, B-099 y B-100.
  - Pendiente de commit.
- Fase 0, paso 0.5 hecho:
  - nuevo módulo `media`: puertos de almacenamiento, FFmpeg y cola; `ProcessVideo`; tablas de variantes y errores de procesado; rutas de ficheros y reintento; aviso a Discord (provisional);
  - `shared/infrastructure/providers/storage/` y `discord_webhook.py` salen de `shared`; `shared` ya no depende de ningún módulo;
  - opción A acordada: las columnas de procesado siguen en `videos` y las escribe `MediaProcessingRepository` (hallazgo B-101);
  - `app/workers/video_processing.py` se queda en su sitio (el comando de los compose y el nombre del trabajo RQ no cambian) y usa `media`;
  - en los tests, `FakeMediaProcessingRepository` comparte estado con `FakeVideoRepository`, conectado en `conftest.py`;
  - también se corrigió el espaciado entre funciones en los ficheros movidos en 0.4 y 0.5.
  - Comprobado: OpenAPI idéntico, mismas 14 tablas, el worker carga solo sus mappers, 187 tests en verde y `lint-imports` con 11 contratos y 96 excepciones (34 nuevas marcadas `B-086 0.5`).
  - El diagrama de dependencias de `architecture.md` se rehace en el 0.8.
  - Hallazgos apuntados: B-101 y B-102.
  - Pendiente de commit.
  - Corrección hecha en el 0.6: al sacar `get_video_model` en el 0.5 quedó en mitad de `videos/infrastructure/repository.py` y los métodos privados de detrás (`_list_conditions`, `_replace_*_assignments`…) quedaron anidados dentro. Los tests no lo vieron porque usan dobles; lo detectó una prueba con SQLite. Movida al final del fichero y revisado con un script que no queda ningún método con `self` anidado ni se ha perdido ningún método respecto al commit anterior.
- Fase 0, paso 0.6 hecho:
  - `Actor(id, role)`, `Role` y la regla de rangos en `app/shared/domain/actor.py`; `UserRole` queda como alias (B-103);
  - puerto de identidad en `app/shared/wiring.py`: `get_current_actor`, `get_optional_current_actor`, `require_admin_actor`, `require_super_admin_actor`, y los esquemas OAuth2 (también los usa `accounts`);
  - `accounts` lo implementa con `get_current_actor_from_user`, y `app.bootstrap` lo conecta con `app.dependency_overrides`;
  - `videos`, `media`, `catalog` e `interactions` usan `Actor` en rutas, casos de uso y reglas de permisos; `accounts` y `admin` siguen con `User`;
  - las variables siguen llamándose `current_user` aunque ahora sean un `Actor`; renombrarlas a `current_actor` es cosmético y puede ir en el 0.8;
  - al subir un clip el dueño sale del clip guardado (el repositorio real ya lo carga); `FakeVideoRepository.owners` lo simula;
  - tests nuevos en `tests/shared/test_actor.py`.
  - Comprobado:
    - 194 tests en verde (187 + 7);
    - con la app real y SQLite, 16 peticiones de 401/403/200 dan lo mismo que el commit anterior (código, texto y `WWW-Authenticate`);
    - `lint-imports` con 11 contratos y 78 excepciones.
  - Única diferencia en el OpenAPI: el esquema del enum de roles se llama `Role` en vez de `UserRole`; los valores y los JSON no cambian, y el backoffice no lo usa (sus tipos son manuales).
  - Hallazgos apuntados: B-103 y B-104.
  - Pendiente de commit.
- Fase 0, paso 0.7 hecho (unidad de trabajo):
  - puerto `UnitOfWork` y `SqlAlchemyUnitOfWork` en `shared`; `get_unit_of_work` en `shared/wiring.py`; `flush_changes` sustituye a los `commit` de los repositorios;
  - guardan los casos de uso (`StoreSteamGame`, `FavoriteVideo`, `ReactToVideo`, `RegisterUser`, `LoginUser`, `OidcLogin`, `UploadVideo`, `UpdateVideo`, `DeleteVideo`, `ProcessVideo`) y, sin caso de uso, las rutas de categorías, tags, usuarios, reintento y la compensación de la subida; `admin` con el cambio mínimo;
  - `OidcLogin` mantiene dos `commit` (tras crear o refrescar, y tras el último acceso) para no cambiar el comportamiento con usuarios inactivos;
  - `UploadVideo` hace `rollback` antes de borrar el fichero si falla;
  - marcador nuevo `db` y `tests/db/` (SQLite en fichero temporal, claves foráneas activadas); `FakeUnitOfWork` en `tests/fakes.py` y en `conftest.py`.
  - **Aviso para devops:** el comando de la CI pasa a `pytest -m "unit or http or db"`.
  - Comprobado:
    - 204 tests en verde (194 + 8 `db` + 2 HTTP); los `db` detectan un `commit` dentro de un repositorio y un caso de uso sin `commit` (probado metiendo esos errores a propósito);
    - un script confirma que toda escritura de repositorio fuera de los repositorios va seguida de un `commit` (encontró la compensación de la subida, ya corregida);
    - con la app real y SQLite, 23 peticiones de escritura (registro, login, tags, categorías, subida, subida fallida, cola caída, edición, favoritos, reacción, reintento, borrados) dan las mismas respuestas y el mismo estado final de tablas que el commit anterior;
    - OpenAPI igual que tras el 0.6; `lint-imports` con 11 contratos y 78 excepciones.
  - Hallazgos apuntados: B-105, B-106 y B-107.
  - Pendiente de commit.

### Siguientes pasos sugeridos

- El plan de fases (0, 1 y 2) está aprobado en `architecture.md` › Plan de fases hacia V2.
- El usuario dará la señal para empezar la fase 0 (sin Mateu), por el paso 0.1 (fijar versiones).
- El backoffice va con Mateu, solo para administración pero con las funciones comunes. Sus fases están en `.agents/backoffice.md`.

## 2026-11-16: migración de repositorio, documentación y proceso de planificación

- El proyecto se movió de GitHub al repositorio GitLab `cliponomicon/polaris`; `origin` apunta allí.
  Ramas `main` y `develop` subidas. Se trabaja sobre `develop`.
- Se leyó el código completo y se creó la documentación de agentes. El punto de entrada es `AGENTS.md`
  y el resto vive en `.agents/`: arquitectura, API, desarrollo, personas y backlog.
  Es genérica para cualquier LLM y no tiene ficheros propios de ningún proveedor.
- `TODO.md` se migró a `.agents/backlog.md` con ids `B-NNN`, junto con los hallazgos de esta sesión:
  CI obsoleta, datos de red en `.env.example`, tokens OIDC en la URL, desfase del README, etc.
  Se marcaron como hechos los elementos ya implementados (JSON logging, `/admin/config` y Discord).
- Proceso acordado: el trabajo sale del backlog y se planifica en la conversación con la persona
  `architect`. Se implementa tras la aprobación del usuario. No se guardan planes ni decisiones en ficheros.
  Todo es local, sin issues de GitLab y sin agrupar por versión.
- Se incorporó al backlog la parte de backend de los requisitos de Cliponomicon V2 (B-064 a B-085).
  También se marcaron como sustituidas las mejoras antiguas que V2 deja obsoletas.
- Dirección acordada:
  - Monolito modular orientado a eventos, con outbox y bus detrás de un puerto, que permita desacoplar módulos en el futuro.
  - Objetivo de aprendizaje y divulgación de arquitectura.
  - Cada owner despliega su instancia (plug and play).
  - Broker: NATS JetStream. RQ se retira cuanto antes (B-089).
  - Supervisor de workers con autoescalado mediante procesos dentro del contenedor.
  - El bus de eventos entra en el bloque de bases, junto al worker con varios tipos de trabajo (B-066, B-086 a B-089).
- Tests: 187 `unit or http` en verde (Python 3.12).
- Pendiente: hacer commit de `AGENTS.md`, `.agents/`, el borrado de `TODO.md` y el cambio en `.dockerignore`.

### Siguientes pasos sugeridos

- Primeros candidatos: B-001 (CI GitLab), B-002 (`.env.example`), B-003 (tokens OIDC), B-035 (README).
