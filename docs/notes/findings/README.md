# Hallazgos

Lo que una sesión encontró mal **fuera de su tarea**. **Cada hallazgo es un fichero de esta
carpeta**, abierto hasta que el arreglo lo borra o el usuario lo pasa a la cola del
[backlog](../backlog.md) con un `B-NNN`.

Un fichero por hallazgo y no una fila del backlog, porque dos ramas que añaden una fila a la misma
lista chocan al mergear, y porque así el usuario decide qué entra en la cola (acordado
2026-11-27). Los `[HALLAZGO]` que ya estaban en el backlog antes de esa fecha siguen allí.

## Qué va dónde

| Se encuentra | Va a |
|---|---|
| Un bug, una regla rota, un doc que no coincide con el código, código muerto, una regla que el código y los docs leen distinto, **fuera de la tarea** | **Un fichero aquí** |
| Lo mismo, **dentro de la tarea** | Se arregla en la tarea, o se pregunta ([questions.md](../../rules/questions.md)) |
| Lo mismo, fuera de la tarea **pero impide terminarla** | El arreglo mínimo en la tarea, contado en el cuerpo de la MR y en el informe final |
| Una trampa que ya costó una sesión | [mistakes.md](../../rules/mistakes.md) |
| Un fallo o carencia de Mateu Python | Un fichero aquí con `[MATEU]` en el título ([backoffice.md](../../rules/backoffice.md)) |
| Trabajo nuevo que el usuario pide | Directamente al [backlog](../backlog.md) |

## Cómo se usa

- **Anótalo y sigue.** Crea el fichero en tu rama y nombra su identificador en el informe y en el
  cuerpo de la MR. Un hallazgo no es una pregunta sobre la tarea, así que no detiene el trabajo.
- **No se arregla en esa rama**, aunque sea fácil. El arreglo es su propia rama desde `develop`, y
  **esa MR borra el fichero**: `fix/` con su test de regresión si es un `bug`; `docs/` si es un
  `doc`; `chore/` o `refactor/` para lo demás.
- **Si el usuario lo pasa a la cola**, la MR que añade el `B-NNN` borra el fichero y el elemento
  del backlog cita su nombre.
- **Un hallazgo anotado en una rama aún sin mergear no existe en `develop`.** Su arreglo espera a
  ese merge, o se corta de esa rama.
- **El fichero se llama `AAAA-MM-DD-dos-o-tres-palabras.md`**, y ese nombre es su identificador.

## Formato de un hallazgo

```markdown
# <Lo que está mal, como afirmación>

**Tipo:** bug | regla rota | práctica | doc | código muerto | duda de regla | seguridad
**Dónde:** fichero y línea, o el endpoint o la pantalla y los pasos
**Encontrado:** AAAA-MM-DD, en la rama `<rama>`

Qué pasa y cómo se ve, en dos o tres líneas.

**Arreglarlo cuesta:** los ficheros que mueve, o la decisión que hace falta antes.
```

Un hallazgo de tipo `duda de regla` lo tiene que decidir el usuario, y su arreglo espera a esa
decisión. Uno de tipo `seguridad` grave se dice además en el momento ([security.md](../../rules/security.md)).
