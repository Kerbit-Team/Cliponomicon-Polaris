# Revisar una merge request

Se lee antes de dar una MR por lista y antes de revisar una. Hay dos revisiones: **la pasada del
agente sobre su propio diff**, antes de `./run mr update --ready`, y **la del usuario**, que es
quien mergea (acordado 2026-11-27). Sale de la antigua persona `reviewer`.

## La pasada del agente

Antes de marcar la MR como lista, el agente relee su diff como si fuera de otro:

```
git fetch origin
git diff origin/develop...HEAD
```

**Lee los ficheros enteros que toca**, no solo las líneas cambiadas, y comprueba:

- **Bugs**: casos límite, `None`, permisos por rol y por propietario, transacciones (¿algo que no
  se deshace va antes del `commit`?), concurrencia, ficheros temporales que no se limpian.
- **Capas** ([code.md](code.md)): sin lógica de negocio en rutas ni pantallas, sin FastAPI ni
  SQLAlchemy en `domain/`, sin `HTTPException` en `application/`, imports por `public.py`.
- **Tests** ([testing.md](testing.md)): lo nuevo tiene los suyos, un bug tiene su test de
  regresión y `./run check` pasa.
- **Lo que acompaña** al cambio: migración, ajustes, variables, `docs/notes/api.md`,
  `docs/notes/events.md` y el `AGENTS.md` del módulo (*Checklist al cambiar* de la raíz).
- **Privacidad del diff**: sin secretos, IPs, hostnames, dominios privados ni rutas personales.
- **Alcance**: nada fuera de la tarea. Lo que sobra sale de la rama; lo que está mal fuera de
  ella, a [findings/](../notes/findings/README.md).

**Cada hallazgo tiene un escenario concreto de fallo**, no una sospecha. Lo que se puede arreglar
dentro de la tarea se arregla en la rama, en un commit nuevo; lo que no, se pregunta. El resultado
va a *Revisión del agente* en el cuerpo de la MR: qué encontró y qué cambió, o «sin hallazgos».

Si la sesión tiene `/code-review`, se puede usar además; no sustituye a esta lista.

## La revisión del usuario

Puede pedírsela a un agente en una sesión aparte. Entonces **quien conduce es quien revisa**.

1. Abre la sesión como dice [session.md](session.md), con tu propio trabajo guardado.
2. `git fetch origin` y `git switch --detach origin/<rama>`. En modo *detached* no queda una rama
   local que limpiar ni se puede empujar a ella por descuido.
3. `./run mr show --branch <rama>` enseña el cuerpo de la MR.
4. **`./run check`**, entero. Los totales se comparan con *Cómo se verificó* del cuerpo.
5. **El cuerpo contra el diff**: que lo que dice que se construyó es lo que hay, y que no hay
   nada más. Lo que el cuerpo no menciona se pregunta.
6. **Cómo verlo**: se sigue lo que da el cuerpo con `./run up` y el backoffice o la API.

## Qué hace el agente con lo que encuentra al revisar

- **No edita, no hace commit y no empuja a esa rama.** El arreglo se hace en una sesión que
  trabaja la rama, con lo decidido a la vista.
- **Entrega una lista ordenada por gravedad**, cada punto con `fichero:línea`, qué pasa, qué
  regla o requisito toca y la corrección propuesta. Distingue lo que impide mergear de lo que es
  una sugerencia.
- **Quien revisa decide qué se pide** y lo escribe en GitLab, sobre la línea a la que se refiere.
  La sesión que trabaja la rama lo lee con `./run mr comments`.
- **Algo mal que ya estaba en `develop`** no es de esa MR: va a [findings/](../notes/findings/README.md).
- **No se da por bueno lo que no se vio**: un endpoint sin datos o un servicio que no estaba se
  dice tal cual.

## Mergear

Lo hace el usuario, nunca el agente: con squash, borrando la rama, y comprobando antes que el
título y el cuerpo de la MR son el mensaje que quedará. Al acabar una revisión en *detached*,
`git switch` de vuelta a tu rama.
