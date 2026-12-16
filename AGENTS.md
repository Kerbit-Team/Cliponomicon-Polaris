# AGENTS.md

Guía para cualquier agente de código (Claude Code, Codex, Gemini, Cursor…) que trabaje en este
repositorio. Donde un paso nombra herramientas de Claude Code (`/clear`, la herramienta de
preguntas, `.claude/settings.json`), otro agente usa su equivalente.

**No hay `CLAUDE.md` ni `CLAUDE.local.md` en el repo.** Claude Code solo lee un `AGENTS.md` cuando
no hay uno de esos en su carpeta o por encima, así que uno solo taparía en silencio todas las notas.

**Este fichero tiene 200 líneas como máximo; cualquier otro `AGENTS.md` y cualquier fichero de
`docs/rules/`, 150.** La raíz se lee entera en cada sesión, así que su longitud se paga siempre.
Una regla nueva entra aquí en una o dos líneas; el detalle va al fichero que nombra *Antes de…*.
`./run docs` falla si se cruza un límite. **La raíz enuncia la regla; el fichero de detalle dice
cómo se cumple y por qué**, sin volver a enunciarla con otras palabras.

## Proyecto

Backend de **Cliponomicon Polaris** (antes SpiderShare): API para subir, procesar y compartir
clips de vídeo de juegos, con usuarios y roles, categorías ligadas a Steam/SteamGridDB, favoritos,
reacciones y un backoffice de operación. El frontend es otro repositorio (Sirius), de otro equipo,
y consume esta API.

- API: FastAPI + SQLAlchemy 2 + Alembic + MySQL 8.4, MariaDB 11.8 o PostgreSQL 17. Mensajería: NATS (eventos, órdenes, outbox).
- Procesado de vídeo: flujo `media.clip.processing` del orquestador y FFmpeg (desde el 1.8, sin RQ).
  Rol worker sobre NATS (`app worker`): relay del outbox, orquestador y ejecutores de trabajos.
- Backoffice: Mateu (`mateu-ui`), servido por la API en `/backoffice`.
- **La CI/CD (Jenkins) y el despliegue son de devops**: aquí se dejan los comandos y la
  configuración que necesitan (`./run check`, Dockerfile, compose).

## Quién es quién

- **Quien conduce** es el usuario (SrSpooderman): responde las preguntas, confirma el
  comportamiento y da el *adelante*.
- **Quien revisa y mergea** también es el usuario. El agente abre la MR y **nunca mergea**.
- **El frontend se adapta a la API**: el contrato HTTP se diseña aquí, sin esperar a su equipo, y cada cambio se
  avisa en [release-v2.md](docs/notes/release-v2.md) (acordado 2026-11-28).
- Una regla que nace de una decisión se anota con su fecha.
- **El vault ITmcp es la norma general del usuario; en polaris mandan las reglas de este repo**
  donde difieran (acordado 2026-11-27).

## Antes de…

Las reglas de este fichero son breves. Su detalle y sus motivos están en estos ficheros, que se
leen en el momento que dice la fila.

| Antes de… | Lee |
|---|---|
| abrir sesión, cambiar de rama o cerrar sin haber terminado | [docs/rules/session.md](docs/rules/session.md) |
| hacer las preguntas con las que abre una tarea | [docs/rules/questions.md](docs/rules/questions.md) |
| escribir o trabajar un plan | [docs/rules/plans.md](docs/rules/plans.md) |
| escribir Python, una migración o un ajuste | [docs/rules/code.md](docs/rules/code.md) |
| escribir o cambiar un test | [docs/rules/testing.md](docs/rules/testing.md) |
| tocar auth, permisos, subidas, entrega de ficheros, logs o secretos | [docs/rules/security.md](docs/rules/security.md) |
| tocar el worker, FFmpeg, el almacenamiento o la entrega de vídeo | [docs/rules/media.md](docs/rules/media.md) |
| crear o cambiar una pantalla del backoffice | [docs/rules/backoffice.md](docs/rules/backoffice.md) |
| ejecutar cualquier comando, tocar Docker o compose, o empezar en un equipo | [docs/rules/environment.md](docs/rules/environment.md) |
| crear una rama, hacer commit, abrir una merge request | [docs/rules/merge-requests.md](docs/rules/merge-requests.md) |
| dar una MR por lista o revisar una | [docs/rules/review.md](docs/rules/review.md) |
| mover, renombrar o partir algo | [docs/rules/mistakes.md](docs/rules/mistakes.md) |
| anotar algo mal que está fuera de tu tarea | [docs/notes/findings/](docs/notes/findings/README.md) |
| tocar un endpoint | [docs/notes/api.md](docs/notes/api.md) |
| emitir o consumir un evento, una orden o un trabajo | [docs/notes/events.md](docs/notes/events.md) |
| trabajar en un módulo | el `AGENTS.md` de su carpeta (`app/modules/<m>/`, `app/shared/`) |
| cambiar capas, flujos comunes o el modelo de datos | [docs/notes/architecture.md](docs/notes/architecture.md) |
| decidir algo de V2, o leer por qué se decidió | [docs/notes/decisions.md](docs/notes/decisions.md) |

**Las notas de una carpeta cargan tarde.** Claude Code carga el `AGENTS.md` de una carpeta solo
cuando su herramienta Read abre un fichero de ella, así que léelo tú antes de trabajar allí.

## Antes de trabajar, pregunta

**Toda tarea empieza leyendo, diciendo qué se va a hacer y preguntando lo que admite dos
lecturas**: una petición se lee más clara para quien la escribió de lo que es. Lee primero la
petición, el backlog, el plan, las notas y el código, y no preguntes lo que ya responden. El
procedimiento está en [questions.md](docs/rules/questions.md).

- **Todo lo que no es un arreglo acotado espera el *adelante*** antes de la primera edición,
  aunque no hubiera nada que preguntar. Un cambio de reglas o de dependencias espera siempre.
- **Un arreglo acotado no espera**: una errata, una línea, un test roto. Dice qué va a hacer y
  sigue, salvo que algo admita dos lecturas (acordado 2026-11-27).
- **Una pregunta que aparece a mitad de trabajo lo detiene** y se hace entonces; nunca se decide a
  solas y se lista al final para que alguien lo corrija.
- **Las respuestas se escriben donde el trabajo guarda su estado** (el plan o el cuerpo de la
  MR), para que un `/clear` u otra sesión no las pierdan.
- **Una regla que estorba no se salta**: se para y se pregunta. Si el usuario la cambia, el cambio
  va en su propia MR `docs/`.

## Dónde vive cada cosa

| Lugar | Contiene |
|---|---|
| [docs/notes/backlog.md](docs/notes/backlog.md) | La cola priorizada de trabajo, ids `B-NNN` |
| [docs/plans/](docs/plans/) | Los planes abiertos; terminados, en `archive/` |
| [docs/rules/](docs/rules/) | El detalle de las reglas de este fichero |
| [docs/notes/](docs/notes/) | Lo que se sabe del sistema: API, eventos, diseño del backoffice |
| [docs/notes/architecture.md](docs/notes/architecture.md) | Lo común: capas, estructura, modelo de datos, logging, despliegue |
| [docs/notes/decisions.md](docs/notes/decisions.md) | Las decisiones de V2, numeradas (el código las cita por número) |
| `app/modules/<m>/AGENTS.md`, `app/shared/**/AGENTS.md` | Lo propio de cada módulo: cómo encaja, invariantes, flujos y lo pendiente |
| [docs/notes/findings/](docs/notes/findings/README.md) | Lo encontrado mal fuera de una tarea, un fichero por hallazgo |
| [docs/notes/release-v2.md](docs/notes/release-v2.md) | Avisos pendientes para devops, el frontend y el changelog de V2 |
| Comentario de cabecera o docstring | El contrato de ese fichero o función |
| Documento de requisitos de V2 | Los RF y RNF; se citan por id, no se copian |

- **Lo que una tarea encuentra mal fuera de ella es un hallazgo en `docs/notes/findings/` y no se
  arregla.** Si impide terminarla, se hace el arreglo mínimo y se cuenta en el informe final.
- **Todo es local**: no se usan issues ni milestones de GitLab; la cola es el backlog.
- **El estado vive en ficheros, no en la conversación.** Un plan abre con su línea `**Estado:**`.
- **Nada del proyecto se guarda en la memoria privada del agente**: otra sesión u otro agente no la
  ve. Lo aprendido va a un fichero del repo (acordado 2026-11-27).

## Ramas y merge requests

**El trabajo llega a `develop` por una MR que mergea el usuario**; el agente nunca mergea. `main`
solo recibe releases. **Nada va directo a `develop` ni a `main`**, tampoco documentación. El cómo
está en [merge-requests.md](docs/rules/merge-requests.md).

1. **Toda tarea empieza limpiando las ramas locales ya mergeadas** y corta una rama nueva de
   `origin/develop`: `feat/`, `fix/`, `refactor/`, `docs/`, `chore/` o `<plan>/fase-<x>`.
2. **Commit con libertad; push cuando el usuario lo pide.** Pedirlo una vez vale para toda la rama.
3. **Una tarea sin plan abre su MR como borrador tras el primer commit**, y guarda en su cuerpo
   las preguntas y respuestas.
4. **Commits y título de la MR en Conventional Commits, en inglés** (`feat:`, `fix:`…).
5. **Antes de pedir la revisión, `./run check` pasa en limpio** y el agente hace su pasada de
   revisión ([review.md](docs/rules/review.md)). Un rojo que introduce tu rama se arregla en ella;
   uno que ya estaba en `develop` es una rama `fix/` aparte que va antes.
6. **El cuerpo de la MR** dice qué se construyó, en qué se apartó de lo pedido, cómo se verificó y
   qué encontró la revisión. El agente la crea y la actualiza con `./run mr`.
7. **Si la rama choca con `develop`, se mergea `develop` dentro**: ni rebase ni push forzado.
8. **Informa del enlace de la MR y para.** Una rama mergeada no recibe más push.

**Cambiar de rama o cerrar la sesión exige el árbol limpio**, con un commit de guardado y nunca
stash ([session.md](docs/rules/session.md)).

## Arquitectura

Módulos de `app/modules/`: `accounts` (usuarios, auth, OIDC), `videos` (el clip), `media`
(ficheros, FFmpeg, cola, procesado), `catalog` (categorías y tags), `interactions` (favoritos y
reacciones), `orchestration` (flujos y tareas programadas), `settings` (configuración editable),
y `steam`. `app/shared` solo tiene lo genérico. Lo que se exige siempre:

- **Hexagonal ligera por módulo**: `entrypoints` → `wiring` → `infrastructure` → `application` →
  `domain`. `domain` sin FastAPI ni SQLAlchemy. Las rutas no usan `infrastructure` directamente.
- **Desde fuera de un módulo solo se usa su `public.py`**; `shared` no depende de ningún módulo.
  `app.bootstrap` y los `wiring.py` pueden importar cualquier módulo, porque montan las piezas.
- **`lint-imports` lo comprueba** (`.importlinter`), sin excepciones desde el 2026-12-15 (B-086). Una nueva
  **se acuerda antes con el usuario**.
- **Cada carpeta de `app/` tiene `__init__.py`**; sin él, import-linter no la ve.

## Reglas de código

El detalle y los motivos están en [code.md](docs/rules/code.md).

- **Un error que ya está en el código no es precedente**: se comprueba contra las reglas.
- **Los casos de uso lanzan excepciones propias**; la traducción a HTTP vive en las rutas.
  Nunca `HTTPException` desde `application/`.
- **Los repositorios no hacen `commit`**: guarda el caso de uso con su `UnitOfWork`, y lo que no
  se puede deshacer va después.
- **Fuera de `accounts`, la identidad es un `Actor`** de `app/shared/wiring.py`.
- **Los parámetros de funcionamiento no van al `.env`**: son campos de la `SettingsSection` del
  módulo y se leen con `read_settings` en cada uso.
- **Una dependencia externa nueva entra por un puerto con su fake**; un paquete nuevo se pregunta.
- **Código, docstrings y comentarios en inglés; documentación y textos del backoffice en
  castellano**, neutrales y sin frases comerciales. Diagramas en Mermaid.

## Tests y hecho

- **La lógica lleva sus tests en la misma rama**: caso de uso, endpoint, repositorio, pantalla.
  Un bug confirmado lleva su test de regresión ([testing.md](docs/rules/testing.md)).
- **Una tarea está hecha** cuando: el usuario confirmó el comportamiento, los tests están
  escritos, `./run check` pasa, la revisión del agente está hecha, las notas y el plan reflejan lo
  construido y la MR está abierta con su enlace entregado. Mergear no es parte de la tarea.
- **Nada se da por verificado sin haberlo ejecutado.** Si algo no se pudo ejecutar, se dice.

## Checklist al cambiar

- Modelo SQLAlchemy → migración nueva revisada para los tres motores y `./run engines`; un módulo de modelos nuevo, en
  `app/bootstrap/models.py`.
- Variable de entorno (solo arranque y conexión) → `config/settings.py`, `.env.example` y
  `README.md`.
- Ajuste → campo en la sección del módulo, tabla «Ajustes disponibles» del `README.md` y test con
  el fixture `configure`.
- Endpoint → schemas, tests HTTP y [api.md](docs/notes/api.md). Evento → [events.md](docs/notes/events.md).
- Procesado de vídeo → ciclo `pending → processing → ready | failed` y la entrega.
- Algo que deben saber devops, el frontend o el changelog → [release-v2.md](docs/notes/release-v2.md).

## Privacidad

- **Sin datos personales ni de infraestructura en el repo**: IPs internas, hostnames, dominios
  privados, usuarios SSH, credenciales, webhooks ni secretos OIDC. Detalle en
  [security.md](docs/rules/security.md).
- **`.env`, `stack.env` y `settings.env` nunca se añaden**, y el diff se revisa antes de cada push.
- **Un hook de git revisa cada commit** (documentación, ficheros de entorno, datos privados, ruff e imports) y el agente
  nunca se lo salta con `--no-verify`: arregla lo que señala o pregunta
  ([merge-requests.md](docs/rules/merge-requests.md), acordado 2026-12-16).
