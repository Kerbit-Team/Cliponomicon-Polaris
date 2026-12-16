# Ramas, commits y merge requests

Se lee antes de crear una rama, hacer commit o abrir una merge request. La raíz enuncia las
reglas; aquí está cómo se cumplen y por qué. Abrir y cerrar una sesión está en
[session.md](session.md); revisar una MR, en [review.md](review.md).

## Las ramas

- **`develop` es la integración**: todo trabajo llega por una MR que revisa y mergea el usuario.
  Qué hace la CI de devops (Jenkins) con ella no se ve desde este repo.
- **`main` son las releases.** El merge de `develop` a `main` y las versiones los decide y los
  hace el usuario. El agente no toca `main` ni `APP_VERSION`, y `CHANGELOG.md` solo cuando se le
  pide.
- **La limpieza del principio**, en este orden, para no borrar trabajo:
  1. `git branch -vv`: anota las ramas que están `ahead` o que no tienen rama remota.
  2. `git fetch origin --prune`.
  3. Corta la rama nueva (abajo).
  4. Borra con `git branch -D` las que ahora salen `gone` y **no** estaban en la lista del paso 1.
     `gone` significa que su MR se mergeó o se cerró; con squash git no las reconoce como
     mergeadas, por eso `-D`.

  Una rama de la lista del paso 1 no se borra: se enseña a quien conduce.
- **La rama se corta así**: `git switch -c <rama> --no-track origin/develop`. Sin `--no-track`
  seguiría a `develop`, y un `git push` sin argumentos iría contra ella. Tras el corte,
  `git branch -f develop origin/develop` deja la `develop` local al día.

| Rama | Para |
|---|---|
| `feat/<qué>` | una funcionalidad o parte de ella, sin plan |
| `<plan>/fase-<x>` | una fase de un plan; `<plan>` es el nombre corto de su fichero |
| `fix/<qué>` | el arreglo de un bug, con su test de regresión |
| `refactor/<qué>` | un cambio de estructura sin cambio de comportamiento |
| `docs/<qué>` | solo documentación, también el arreglo de un hallazgo de tipo `doc` |
| `chore/<qué>` | herramientas, dependencias y configuración |

- **Una tarea, una rama, una MR.** Lo que se encuentra mal fuera de la tarea va a
  [findings/](../notes/findings/README.md), no a la rama.
- **Una rama que necesita otra sin mergear espera a su merge.** Si quien conduce decide no
  esperar, se corta de esa rama y, tras su squash, se mergea `develop` dentro.

## Los commits y el push

- **En la rama, los commits son puntos de guardado**: pequeños y frecuentes. Se aplastan al
  mergear, así que no hace falta pulirlos, pero siguen el formato de abajo.
- **Conventional Commits en inglés** (`feat:`, `fix:`, `refactor:`, `docs:`, `chore:`, `test:`),
  también en el título de la MR, que es el commit que queda en `develop` (acordado 2026-11-27).
- **Nunca se hace commit de un secreto.** `.env`, `stack.env` y `settings.env` están ignorados;
  si uno aparece en `git status`, se para y se avisa.
- **El hook `tools/hooks/pre-commit` rechaza el commit** si la documentación no pasa `./run docs`, si se añade un fichero de
  entorno, si las líneas nuevas llevan datos privados (IP internas, rutas personales, claves, tokens, webhooks) o si un cambio
  de Python no pasa ruff o `lint-imports`. Mira lo que está en el índice, no el árbol de trabajo. Lo activa `./run install`.
- **Los dominios y nombres privados van en `.private-terms`**, en la raíz e ignorado por git: uno por línea. Sin ese fichero el
  hook avisa y no los busca.
- **El hook no pasa los tests** ni mira la rama o el mensaje: `./run check` sigue siendo obligatorio antes de la revisión.
- **Un push publica**, por eso lo pide una persona. Dicho una vez para una rama, vale para los
  siguientes push de esa rama, nunca para otra.

## Una tarea sin plan guarda su estado en la MR

Una tarea sin plan no tiene dónde escribir las respuestas, y un `/clear` las perdería. Por eso
**su MR se abre como borrador tras el primer commit**, con *Preguntas y respuestas* ya en el
cuerpo:

```
git push -u origin <rama>
./run mr create --draft --title "<tipo>: <qué>" < cuerpo.md
```

`./run mr` habla con GitLab con el token de `settings.env` ([environment.md](environment.md)):
crea la MR contra `develop`, con squash y borrado de la rama marcados. La descripción entra por la
entrada estándar, desde un fichero temporal fuera del repo. **Cada vez que el estado cambia, el
agente actualiza el cuerpo**: `./run mr update < cuerpo.md`. `./run mr show` la enseña.

Sin token, el agente escribe el cuerpo en el chat y quien conduce lo pega.

## Antes de pedir la revisión

1. Quien conduce ha confirmado el comportamiento, y los tests están escritos.
2. `git fetch origin` y, si la rama choca con la base, `git merge origin/develop`. Ni rebase ni
   push forzado: el squash deja ese commit de merge fuera de la base.
3. **Si tras el merge hay dos cabezas de Alembic** (`alembic heads` da dos), la rama añade una
   migración de merge; no se reescribe una migración que ya está en `develop`.
4. `./run check` pasa en limpio. Hoy es la única comprobación antes de mergear.
5. Las notas reflejan lo construido: el `AGENTS.md` del módulo, el plan, `docs/notes/api.md` si
   cambió un endpoint y `docs/notes/events.md` si cambió un evento.
6. **La pasada de revisión del agente** ([review.md](review.md)) está hecha y contada en el cuerpo.

**Un rojo que introduce tu rama se arregla en ella. Un rojo que ya estaba en `develop` es una rama
`fix/` aparte, que va antes**: se aparca la tarea ([session.md](session.md)) y se arregla primero.

## El cuerpo de la merge request

Es el commit en que se convertirá, porque se mergea con squash:

```markdown
<Título: qué hace el cambio, en una frase>

## Qué se construyó
## En qué se aparta de lo pedido        (o «En nada»)
## Cómo se verificó                     (los totales de ./run check; qué se miró a mano)
## Revisión del agente                  (qué encontró la pasada de review.md y qué se arregló)
## Cómo verlo                           (el endpoint, la pantalla y los datos)
## Preguntas y respuestas               (solo si la tarea no tiene plan)
## Backlog                              (los B-NNN y hallazgos que añade o cierra)
```

- **Si no se pudo ejecutar algo, el cuerpo lo dice**: qué no se verificó y por qué.
- **Una tabla *antes → ahora*** cuando la MR mueve documentación, para que no se pierda nada.
- **Al terminar**, con el cuerpo al día: `./run mr update --ready`. El agente da el enlace y para.

## Después

- **Los cambios que pide la revisión** se leen con `./run mr comments`, que enseña los hilos sin
  resolver con su fichero y línea. Se hacen en la misma rama, en commits nuevos, y el cuerpo se
  actualiza. Resolver un hilo es de quien lo abrió.
- **Una rama mergeada no recibe más push**: lo que falte es una rama nueva.
- **Si la CI de devops falla tras el merge**, el usuario pega el log. Se aparca la tarea en curso
  y se abre `fix/` desde `develop`, o **se revierte la MR** si el arreglo no es inmediato.

## Ajustes de GitLab que estas reglas suponen

Los pone una persona con rol Maintainer. **El 2026-11-27 no se pudieron comprobar** (el token de
MR no los lee); este párrafo se borra cuando alguien confirme que están puestos.

- *Squash commits when merging*: **Require**.
- Plantilla del commit de squash con `%{title}` y `%{description}`.
- `develop` como rama por defecto, para que una MR abierta desde la web apunte a ella.
- `develop` y `main` protegidas: sin push directo ni forzado.
