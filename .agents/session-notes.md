# Notas de sesión y estado

Memoria de continuidad entre sesiones de trabajo. Añadir entradas nuevas arriba.
Aquí va el historial; el trabajo pendiente vive en `.agents/backlog.md`.
No incluir datos privados (IPs, hostnames, dominios internos, credenciales).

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
