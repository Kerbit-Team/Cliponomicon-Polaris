# Organizar la documentación de agentes como el frontend

**Estado:** HECHO 2026-11-27, archivado
**Backlog:** B-130 · **Requisitos:** — · **Conduce:** SrSpooderman

| Fase | Se ocupa de | Necesita | Estado |
|---|---|---|---|
| A | Herramientas: `./run`, comprobación de docs, `./run mr`, permisos compartidos, plantilla de planes y este plan | — | `HECHA (2026-11-27)` |
| B | `AGENTS.md` raíz corto con *Antes de…* y `docs/rules/`; personas repartidas; `/grill-me` | A | `HECHA (2026-11-27)` |
| C | Partir `.agents/architecture.md`: lo común a `docs/notes/architecture.md`, cada módulo a su `app/modules/<m>/AGENTS.md` | B | `HECHA (2026-11-27)` |
| D | Repartir `session-notes.md`, mover el backlog, crear `docs/notes/findings/`, pasar la memoria del agente al repo y borrar `.agents/` | C | `HECHA (2026-11-27)` |

## El encargo

> «mi compañero de frontend tiene mejor gestionado todo el tema de los agentes quiero que mires
> como se organiza con los archivos agents y tal, quiero que lo mires y lo apliques a nuestro
> proyecto» (2026-11-27)
>
> «clonamos todo creo que su metodo es mejor forma de trabajar que el nuestro actualmente asi que
> vamos a ello» (2026-11-27)

El modelo es el repositorio del frontend (`sirius`): raíz corta que enuncia reglas y una tabla
*Antes de…* que dice qué fichero leer en cada momento; reglas por momento con tope de líneas;
notas por funcionalidad; estado en ficheros; un hallazgo por fichero; permisos compartidos; un
script que lo comprueba.

### Respondido al escribir el plan

- **¿Quién revisa y mergea las MR?** SrSpooderman. El agente abre la MR y nunca mergea.
- **¿Carpeta?** `docs/`, como el frontend; `.agents/` desaparece.
- **¿Personas?** Se quitan; lo útil de cada una pasa a la regla que toca.
- **¿Vault ITmcp?** En polaris mandan las reglas del repo; el vault sigue siendo la norma
  general del resto de proyectos. `AGENTS.md` lo dirá.
- **¿Backlog?** `docs/notes/backlog.md` sigue siendo la cola priorizada con sus `B-NNN` (aquí no
  hay Vikunja). Los hallazgos nuevos van a `docs/notes/findings/`, un fichero cada uno.
- **¿Commits?** Conventional Commits en inglés. El título de la MR es el commit del squash.
- **¿`./run`?** Con el `.venv` local; el contenedor `api` no trae pytest. Llevar los tests a
  Docker queda en el backlog.
- **¿`session-notes.md`?** Se reparte y se borra; el diario queda en el historial de git.
- **¿`./run mr`?** Sí, con un token propio de GitLab en `settings.env`, solo con permisos de MR.
- **¿Memoria privada del agente?** Lo del proyecto pasa a `docs/rules/`; en la memoria solo
  quedan preferencias personales.

### Respondido al abrir la fase B

- **¿Revisa el agente su propio diff?** Sí: antes de `--ready` hace una pasada con la lista de
  `docs/rules/review.md` y la cuenta en el cuerpo de la MR. Después revisa y mergea el usuario.
- **¿El arreglo acotado espera el adelante?** No, como en el frontend. Deja de ser acotado si toca
  un contrato HTTP, una migración o más ficheros de los que nombró.
- **¿Dónde van las personas de área?** Una regla por área: `security.md`, `media.md` y
  `backoffice.md` en `docs/rules/`; lo de `devops`, en `environment.md`.

### Respondido al abrir la fase C

- **¿Dónde van las 45 decisiones de V2?** Enteras en `docs/notes/decisions.md`, con su número:
  el código las cita 64 veces por número.
- **¿Los diagramas de los flujos?** Con su módulo.
- **¿El plan de fases hacia V2?** Ya en la fase C, a `docs/plans/2026-11-24-fases-v2.md` con su
  estado y su tablero; `.agents/architecture.md` se borra en esta fase.
- **¿El flujo 12 (login del backoffice viejo de React)?** Se quita: describe código que ya no
  existe, y el login de Mateu está en `docs/notes/backoffice.md`.

### Respondido al abrir la fase D

- **¿El historial de `session-notes.md`?** Resumido por paso, de 2 a 4 líneas, en *Cómo quedó*
  del plan de fases; el detalle queda en el historial de git.
- **¿Los avisos para devops y para el changelog de V2?** A `docs/notes/release-v2.md`, hasta que
  se comuniquen.
- **¿Versiones recién publicadas?** Regla nueva en `code.md`: al menos 14 días publicadas.
- **¿Los `[HALLAZGO]` que ya están en el backlog?** Se quedan en la cola; `findings/` es para
  los nuevos.

## Contra qué corre

- `AGENTS.md` y las normas de import-linter actuales siguen valiendo hasta que la fase B las
  reescriba; ningún cambio de este plan toca el código de `app/`.
- Privacidad: ni IPs, ni hostnames, ni dominios privados, ni tokens en el repo. La URL de GitLab
  vive en `settings.env`.

## Lo que se encontró

- `.agents/` suma unas 3400 líneas; `architecture.md` tiene 1473 y `session-notes.md` 448.
- No había `.venv`: sesiones anteriores creaban uno temporal. `ruff check` pasa en limpio, pero
  ruff no está en `requirements/dev.txt`; `./run` usa el del `.venv` o el del equipo.
- `settings.env` no estaba en `.gitignore`.
- No se pudieron leer los ajustes de GitLab del proyecto (squash obligatorio, rama por defecto,
  ramas protegidas): el token de MR no tiene permiso para ello.

## Fase A: herramientas

- [x] `settings.env` en `.gitignore`.
- [x] `run`: `install`, `check`, `test`, `imports`, `lint`, `docs`, stack de Docker y `mr`.
- [x] `tools/check_agents_md.sh`: topes de líneas, enlaces relativos, línea `**Estado:**` de los
      planes abiertos, ningún `CLAUDE.md`.
- [x] `tools/mr.py`: `create`, `update`, `show`, `comments` contra la API de GitLab.
- [x] `.claude/settings.json`: permisos compartidos.
- [x] `docs/plans/_plantilla.md` y este plan.
- [x] Entradas del backlog: este plan (B-130), tests en Docker (B-131), fijar ruff (B-132).
- [x] `AGENTS.md` y `.agents/development.md`: lo mínimo para que no contradigan lo nuevo.
- [x] `./run check` en verde y MR abierta (!1).

## Fase B: raíz y reglas

- [x] `AGENTS.md` raíz de 200 líneas como máximo, con *Antes de…*.
- [x] `docs/rules/`: `session.md`, `questions.md`, `plans.md`, `code.md`, `testing.md`,
      `environment.md`, `merge-requests.md`, `review.md`, `mistakes.md`, `security.md`,
      `media.md`, `backoffice.md`.
- [x] Personas repartidas en esas reglas; `.agents/personas/` se borra.
- [x] `.agents/development.md` → `docs/rules/environment.md`; `api.md`, `events.md` y
      `backoffice.md` → `docs/notes/`.
- [x] `.claude/skills/grill-me/` (va aquí y no en A porque ejecuta `docs/rules/questions.md`).

## Fase C: notas por módulo

- [x] Un `AGENTS.md` por módulo de `app/modules/` (los nueve), más `app/shared/`,
      `app/shared/infrastructure/messaging/` y `app/shared/infrastructure/workers/`; el más
      largo, `media`, con 141 líneas.
- [x] `docs/notes/architecture.md` con lo común: estructura, capas, comando `app`, modelo de
      datos, logging, despliegue y los flujos 1 a 3.
- [x] `docs/notes/decisions.md` y `docs/plans/2026-11-24-fases-v2.md`.
- [x] Referencias a `.agents/architecture.md` actualizadas en `AGENTS.md`, `docs/` y el backlog;
      `.agents/architecture.md` borrado.

## Fase D: estado y limpieza

- [x] Historial de `session-notes.md` → *Cómo quedó* de `docs/plans/2026-11-24-fases-v2.md`,
      resumido por paso.
- [x] Trampas de `session-notes.md` → `docs/rules/mistakes.md` (seis); avisos pendientes →
      `docs/notes/release-v2.md`.
- [x] `.agents/backlog.md` → `docs/notes/backlog.md`; `docs/notes/findings/` con su README; las
      reglas que mandaban hallazgos al backlog apuntan a `findings/`.
- [x] Regla de dependencias: al menos 14 días publicadas (`code.md`).
- [x] Memoria privada del agente: borrado lo del proyecto; quedan preferencias personales.
- [x] `.agents/` borrado; `.dockerignore` al día.

## Cómo se verá

- `./run check` en verde en cada fase.
- El cuerpo de cada MR lleva una tabla *sección antigua → dónde está ahora*.
- Revisión de privacidad del diff antes de pedir el push.

## Preguntas abiertas

Ninguna.

## Fuera de este plan

- El código de `app/`.
- Tests en Docker (B-131).
- Vikunja, Jenkins y el vault ITmcp.
- Los ajustes de GitLab: squash obligatorio, plantilla de squash, `develop` por defecto y ramas
  protegidas los pone una persona Maintainer.

## Cómo quedó

**Fase A.** `/grill-me` pasa a la fase B: ejecuta `docs/rules/questions.md`, que aún no existe.

**Fase B.** Los «Detalles de Mateu» de `docs/notes/backoffice.md` pasan a
`docs/rules/backoffice.md`: son reglas para quien escribe una pantalla, no diseño. Las reglas de
`[MATEU]` y «todo backoffice con Mateu», que estaban en la memoria privada del agente, ya están en
esa regla. Se actualizan las rutas de `events.md` en dos docstrings de `app/` (solo texto).
La sección «Sin Docker» de `environment.md` añade `python -m app worker` (supervisor) junto al
procesado con RQ (`python -m app.workers.video_processing`), que `development.md` no nombraba.

**Fase C.** Los flujos 1 y 2 están desfasados desde la fase 1; se movieron tal cual y queda el
hallazgo B-133. B-019 estaba sustituido por B-082: `accounts` cita B-082. Los diagramas
pierden su número («6. Subida de vídeo» pasa a «Diagrama: subida de vídeo»). El `AGENTS.md` raíz
gana la fila «trabajar en un módulo» y el aviso de que esas notas cargan tarde, como en el
frontend.

**Fase D.** `.dockerignore` no excluía `settings.env`, y el `Dockerfile` copia todo el contexto
(`COPY . .`): desde la fase A, un `docker build` habría metido el token de GitLab en la imagen. Se
arregla aquí (añadido `settings.env`, y `docs/`, `**/AGENTS.md`, `.claude/`, `tools/` y `run` en
lugar de `.agents`) y se comprueba con un build de prueba. El plan de fases no sigue la plantilla
(es anterior); se le añaden *Preguntas abiertas* y *Cómo quedó*.

## Al terminar

Hecho en la MR de la fase D: las conclusiones están en `AGENTS.md` y `docs/rules/`, y este fichero
está en `docs/plans/archive/`.
