# Abrir y cerrar una sesión

Se lee al abrir sesión, antes de cambiar de rama y antes de cerrar sin haber terminado. Lo que una
sesión deja a medias lo retoma otra, quizá con otro agente u otro equipo, y solo ve lo que hay en
git: nada de la conversación.

## Al abrir sesión

1. **`git status` y `git branch -vv`**, antes de nada.
2. **Un árbol con cambios que esta sesión no creó se enseña a quien conduce.** No se descarta, no
   se guarda en stash y no se hace commit de él sin preguntar: puede ser trabajo de otra sesión
   que no llegó a guardarse.
3. **`git fetch origin --prune`.** Si la rama en la que estás tiene remota y va atrasada,
   `git pull --ff-only`. Si no avanza en limpio, las dos copias han divergido: se para y se
   pregunta.
4. **Si cambió `requirements/`**, el siguiente `./run` reinstala el `.venv` solo. **Si cambió
   `Dockerfile` o `docker-compose.dev.yml`**, el stack se reconstruye con `./run up`.
5. **Si hay migraciones nuevas** y se va a usar el stack, `./run migrate` (la API también las
   aplica al arrancar en Docker).

Hasta aquí no se ha decidido nada. Qué tarea se hace lo dice quien conduce.

## Seguir un trabajo empezado

- **La rama dice qué es**: `<plan>/fase-<x>` abre su plan de [docs/plans/](../plans/); su línea
  `**Estado:**` y su tablero dicen qué viene después.
- **Una rama `feat/`, `fix/`, `chore/`, `refactor/` o `docs/` guarda su estado en el cuerpo de su
  MR** ([merge-requests.md](merge-requests.md)): `./run mr show` lo enseña.
- **`git log origin/develop..HEAD`** enseña lo hecho en la rama; se lee antes de tocar nada.
- **No se rehace lo que ya está decidido y escrito**, aunque lo empezara otra sesión.

## Antes de cambiar de rama o de cerrar la sesión

Vale para el final del día, para un arreglo urgente que se cuela y para los cambios que pide una
revisión.

1. **El árbol queda limpio con un commit de guardado en la rama.** Nunca stash: un stash vive en
   un equipo, no tiene nombre y nadie lo encuentra después.
2. **La línea `**Estado:**` del plan queda al día**: qué se hizo lo último y qué viene después. En
   una tarea sin plan, el agente actualiza el cuerpo de la MR (`./run mr update`).
3. **Se dice a quien conduce si la rama tiene commits sin subir.** El agente no hace push por su
   cuenta, y una rama sin subir deja el trabajo atrapado en este equipo.
4. **Si queda una pregunta sin responder**, va escrita en *Preguntas abiertas* del plan o en el
   cuerpo de la MR, no solo dicha.

`/clear` va después de estos pasos, no antes.

## Una tarea cada vez

**Aparcar una tarea es cerrarla con los cuatro pasos de arriba** y abrir la otra en su propia rama
desde `develop`. No se llevan cambios de una rama a otra en el árbol de trabajo, ni se mezclan dos
tareas en una rama porque «ya que estaba».

Al volver, se abre la sesión como siempre y se sigue desde su estado escrito.
