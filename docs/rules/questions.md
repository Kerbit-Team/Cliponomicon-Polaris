# Preguntar antes de trabajar

Se lee antes de las preguntas con las que abre una tarea. La raíz tiene la regla y sus umbrales;
aquí está cómo se trabaja. Es el mismo procedimiento que usa el frontend (a su vez, el *grilling*
de Matt Pocock), y el skill [`/grill-me`](#grill-me) lo ejecuta a demanda.

## Por qué

Una decisión que el agente toma solo y cuenta después cuesta una reversión cuando es errónea; la
misma decisión preguntada antes cuesta un diálogo. Y lo que se respondió tiene que quedar escrito
para que otra sesión, u otro agente, no lo vuelva a preguntar ni lo decida distinto.

## El orden

1. **Lee primero; un hecho se busca, no se pregunta.** La petición, el elemento del backlog, el
   requisito de V2, el plan y sus *Preguntas abiertas*, el `AGENTS.md` del módulo, las notas de
   `docs/notes/` y el código. Lo que resuelven los ficheros o las reglas (el nombre de una rama,
   dónde va un fichero, qué test lo cubre) es un hecho.
2. **Di qué se va a hacer**, en pocas líneas: qué cambia, dónde y qué se deja como está.
3. **Pregunta por rondas.** Cada punto que admite dos lecturas es una decisión, y las decisiones
   cuelgan unas de otras. Una ronda pregunta todas las decisiones cuyos requisitos previos están
   resueltos, y ninguna que dependa de una respuesta que aún no se ha dado; la ronda siguiente se
   calcula de nuevo a partir de las respuestas.
4. **Espera el adelante.** Sin nada más que preguntar, di qué cambiaron las respuestas en lo dicho
   en el paso 2, o que no cambiaron nada, y espera el adelante de quien conduce antes de la
   primera edición. Una tarea sin nada que preguntar también dice qué hará y espera.
5. **Escribe las respuestas** antes de la primera edición, donde el trabajo guarda su estado: el
   plan (junto a *El encargo*). Una tarea sin plan las recoge en el cuerpo de su MR, que por eso
   se abre como borrador tras el primer commit ([merge-requests.md](merge-requests.md)).

**El arreglo acotado** (una errata, una línea, un test roto) hace los pasos 1 y 2 y sigue sin
esperar (acordado 2026-11-27). Deja de ser acotado en cuanto toca un contrato HTTP, una migración,
un texto del backoffice con más de una lectura, o más ficheros de los que nombró en el paso 2:
entonces para y pregunta.

## Cómo se hace una pregunta

- **Con la herramienta de preguntas, hasta cuatro por diálogo**; una ronda con más usa varios
  diálogos, y la ronda siguiente espera todas las respuestas.
- **Cada pregunta se entiende sola.** El diálogo puede tapar lo escrito antes, así que la pregunta
  nombra los ficheros, piezas o requisitos de los que trata.
- **La opción recomendada va primero**, marcada *(Recommended)*, con su motivo en la descripción.
  Las opciones se excluyen entre sí; la herramienta añade *Other* para una respuesta propia.
- **Lenguaje simple.** Un término técnico poco común se explica en una frase con un ejemplo del
  proyecto.
- **Lo que no puede decidir quien conduce se nombra como tal**: una decisión del frontend o de
  devops se anota como bloqueo en el plan, con a quién hay que preguntar, y no se inventa.

## Planes

- **Una fase abre con las preguntas abiertas de su plan.** Sus *Preguntas abiertas*, y toda
  elección que sus pasos dejen abierta, son la primera ronda, antes de cambiar ningún fichero.
  Una pregunta respondida sale de la lista y su respuesta pasa al texto del plan.
- **Un plan no lleva una lista de elecciones tomadas sin preguntar.** Cada una se pregunta
  mientras se escribe el plan; la que aparece después es una pregunta a mitad de trabajo.

## A mitad de trabajo

**Una pregunta que aparece a mitad de trabajo lo detiene.** Se hace enseguida, antes de cualquier
edición a la que afecte, y su respuesta se escribe como las de la primera ronda. Nada se decide a
solas para listarlo al final; *Cómo quedó* recoge lo que el trabajo encontró, nunca una elección
que no tomó una persona.

## /grill-me

[`.claude/skills/grill-me/SKILL.md`](../../.claude/skills/grill-me/SKILL.md) ejecuta este
procedimiento sobre lo que nombre quien conduce (una idea, un plan, un requisito, el trabajo en
curso) y sigue haciendo rondas más allá de la primera, hasta que no queda ninguna rama sin
resolver. **Solo lo inicia una persona**; lo que hace que toda tarea pregunte es la regla de la
raíz.
