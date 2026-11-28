# Planes

Se lee antes de escribir o trabajar un plan. Un plan es para trabajo que no cabe en una sesión o
que necesita decisiones antes de empezar. Un arreglo o un cambio de documentación no llevan plan:
guardan su estado en el cuerpo de su MR.

## Dónde y cómo se llama

- **Todos los planes viven en [docs/plans/](../plans/)**, también los de un solo módulo: un único
  sitio donde mirar. El fichero se llama `AAAA-MM-DD-nombre-corto.md`, con la fecha en que se
  escribió.
- **Se parte de la plantilla** [docs/plans/_plantilla.md](../plans/_plantilla.md). Sus secciones
  son obligatorias; una que no aplica dice *Nada* y por qué, no se borra.
- **Todo fichero de `docs/plans/` que no está en `archive/` está en curso.**

## El estado

- **Todo plan abre con su línea `**Estado:**`**, que es lo primero que lee quien retoma:
  `SIN EMPEZAR` / `Fase X HECHA AAAA-MM-DD` / `HECHO AAAA-MM-DD, archivado`.
  `./run docs` falla si falta en las cinco primeras líneas.
- **Un plan con fases lleva un tablero de fases justo debajo de la cabecera**, y es el **único**
  sitio donde vive el estado de sus fases. No se marca además el título de una fase, o los dos se
  separan. La línea `**Estado:**` resume el tablero.
- **Los estados son fijos**: `PENDIENTE` · `EN CURSO` · `HECHA (AAAA-MM-DD)` ·
  `BLOQUEADA: <por qué y por quién>` · `APLAZADA (AAAA-MM-DD)`.
- **`BLOQUEADA` nombra de quién depende**: el frontend (un contrato que necesitan), devops (la CI
  o el despliegue) o una decisión de producto. La fase dice qué falta y qué se puede adelantar
  contra un fake mientras tanto.
- **La cabecera nombra su elemento del backlog** (`B-NNN`). El orden entre planes vive en
  [backlog.md](../notes/backlog.md); el plan no guarda una segunda lista de prioridades.

## Cómo se trabaja

- **Una fase por sesión y por rama**, `<nombre-corto>/fase-<x>`, con `/clear` entre fases. El
  fichero del plan es el estado: cada paso se marca al terminarlo, para que la siguiente sesión
  retome leyéndolo.
- **La fase abre con las preguntas abiertas del plan** ([questions.md](questions.md)).
- **La MR de la fase marca su fila `HECHA`** y actualiza la línea `**Estado:**`.
- **Un plan nuevo entra por su propia MR**, o con la primera fase si es pequeño, para que quien
  revisa lo lea entero antes de que se empiece a trabajar.

## Lo que un plan revisa

Antes de proponerlo (sale de la antigua persona `architect`):

- ¿Respeta la dirección de dependencias y tiene puerto y fake cada dependencia externa nueva?
- ¿Cambia un contrato que consume el frontend? Se apunta en `docs/notes/release-v2.md`; no se espera a su equipo.
- ¿Necesita migración? ¿Es reversible (`downgrade`)?
- ¿Qué se registra en logs, `worker_events` o auditoría?
- ¿Cómo se prueba cada paso? Un paso pequeño, una verificación.

## Cómo se verá

**Todo plan dice cómo se comprueba lo que construye**: el endpoint o la pantalla del backoffice,
el estado de datos que hace falta y de dónde sale (el stack de desarrollo, un fake, un fixture).
Se pregunta al escribir el plan, no al trabajarlo: lo que solo se puede ver con datos que nadie
tiene no se puede confirmar.

## Al terminar

Cuando el plan está terminado, **la MR de su última fase**:

1. pasa las conclusiones que duran al `AGENTS.md` del módulo (invariantes, decisiones y su
   porqué), y a las notas de `docs/notes/` si cambian el modelo común;
2. mueve el fichero con `git mv` a `docs/plans/archive/`;
3. deja `**Estado:** HECHO AAAA-MM-DD, archivado`.

Un plan archivado no se edita: es el registro de cómo se decidió.

## Lo que un plan no hace

- **No lleva decisiones tomadas sin preguntar** ([questions.md](questions.md)).
- **Un comentario del código no nombra un número de fase.** Nombra el trabajo, *cuando exista el
  endpoint de comentarios*, no su posición en una cola: el número caduca en silencio al
  reordenar. Enlazar un plan o un `B-NNN` sí vale.
- **No duplica el requisito.** Cita su identificador (RF-06.2) y su texto vive en el documento de
  requisitos de V2.
