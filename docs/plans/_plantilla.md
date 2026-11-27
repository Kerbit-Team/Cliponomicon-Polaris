# <Título>

**Estado:** SIN EMPEZAR
**Backlog:** <B-NNN> · **Requisitos:** <RF-xx, RNF-xx> · **Conduce:** <quién>

| Fase | Se ocupa de | Necesita | Estado |
|---|---|---|---|
| A | una frase | `—` o la fase de la que depende | `PENDIENTE` |

## El encargo

Las palabras de quien lo pidió, citadas y con fecha. Debajo, *Respondido al escribir el plan*:
cada pregunta hecha y su respuesta.

## Contra qué corre

Lo que el plan no puede cambiar: requisitos y decisiones acordadas, contratos que consume el
frontend (con la fecha en que se comprobaron), invariantes de los módulos que toca.

## Lo que se encontró

Lo investigado antes de proponer: qué hay ya en el código, qué ofrecen las dependencias, medidas.

## Fase A: <nombre>

Qué construye, en pasos que se marcan al terminar. Qué ficheros toca. Qué tests lleva.

- [ ] Paso

## Cómo se verá

Cómo se comprueba lo construido: el endpoint, la pantalla del backoffice, los datos que hacen
falta y de dónde salen (stack de desarrollo, fake, fixture), o *Nada* y por qué.

## Preguntas abiertas

Lo que aún no está decidido y a quién hay que preguntarlo. Una respondida sale de aquí y su
respuesta pasa al texto.

## Fuera de este plan

Lo que se excluye a propósito, para que nadie lo eche en falta ni lo añada de paso.

## Cómo quedó

Se rellena al terminar cada fase: lo que el trabajo encontró y en qué se apartó de lo escrito.
Nunca una elección que no tomó una persona.

## Al terminar

La MR de la última fase pasa las conclusiones a las notas, mueve este fichero a
`docs/plans/archive/` y deja el estado en `HECHO`.
