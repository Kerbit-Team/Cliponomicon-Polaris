# Fusión de cuenta local y SSO

**Estado:** HECHO 2026-12-01, archivado
**Backlog:** B-082 · **Requisitos:** RNF-01 · **Conduce:** SrSpooderman

| Fase | Se ocupa de | Necesita | Estado |
|---|---|---|---|
| A | `accounts`: caso de uso de la fusión, evento `accounts.users.merged` y flujo con su último paso | — | `HECHA (2026-11-30)` |
| B | Pasos del flujo en `videos`, `interactions`, `access` y `clippers` | A | `HECHA (2026-12-01)` |
| C | Comparador en el backoffice y prueba en el navegador | B | `HECHA (2026-12-01)` |

## El encargo

El usuario eligió esta tarea como la siguiente de la fase 2 de V2 (2026-11-30): «Fusión de cuentas B-082».

*Respondido al escribir el plan (2026-11-30):*

- **¿Qué cuentas se pueden fusionar?** Solo una local con una SSO. La resultante se queda con la identidad SSO y pierde
  la contraseña.
- **¿Quién puede fusionar?** Solo un super admin. Queda auditado.
- **¿Qué se hace con los registros que solo dicen quién hizo algo?** Se dejan como están: la auditoría, el historial de
  ajustes y el autor (`created_by`) de las reglas de acceso son historia.
- **¿Y el autor de un enlace temporal?** Se reasigna, como dice la decisión 40: `created_by` decide qué enlaces salen en
  «mis enlaces» del usuario, así que no es solo historia.
- **¿Y quién borró un comentario (`video_comments.deleted_by`)?** Se pasa a la cuenta que se queda. La base lo pondría
  a vacío al borrar la cuenta y se perdería el dato.
- **¿Dónde se hace?** Solo en el backoffice. Sin endpoint de la API: el frontend no tiene que hacer nada.
- **¿Puede un super admin fusionar su propia cuenta?** Sí. El comparador avisa de que se cerrará su sesión.
- **¿Qué rol queda?** Se elige uno de los dos roles, pero la fusión se rechaza si la instancia se quedaría sin ningún
  super admin.
- **¿Se puede usar la cuenta que se queda mientras corre el flujo?** Sí. Solo se bloquea la que se elimina, desde el
  principio.

*Respondido a mitad de la fase A (2026-11-30):*

- **`app/modules/accounts/AGENTS.md` ya tenía 149 líneas (límite 150): ¿cómo se hace sitio para la fusión?** Los dos
  diagramas de login pasan a `app/modules/accounts/flows.md`, enlazado desde el `AGENTS.md`.

*Respondido al abrir la fase B (2026-12-01):*

- **Vistos del mismo clip en las dos cuentas: ¿cómo se juntan?** Queda visto si cualquiera de las dos lo estaba, con
  la fecha de visto más antigua. Las reproducciones se suman. El último origen y el último dispositivo son los de la
  fila vista más recientemente. La primera fecha es la menor y la última, la mayor.
- **Favorito del mismo clip en las dos: ¿qué fecha se queda?** La más antigua.

## Contra qué corre

- **Decisión 40** ([decisions.md](../../notes/decisions.md)):
  - los clips, los comentarios y los enlaces temporales se reasignan;
  - de los favoritos repetidos se conserva uno;
  - de los vistos repetidos, uno, con la primera fecha de visualización y la última;
  - las reacciones se unen sin repetir emoji; si se pasa del máximo por usuario y clip, se quedan las más recientes;
  - en las reglas de acceso en conflicto gana el bloqueo, y el comparador avisa de los choques antes de confirmar;
  - el clip estrella es el de la cuenta que se queda o, si no tiene, el de la otra;
  - `accounts` emite `accounts.users.merged`, y el orquestador ordena a cada módulo reasignar lo suyo en un flujo
    visible y reintentable.
- **B-082:**
  - se conserva el UUID de la cuenta elegida;
  - se revocan las sesiones de las dos cuentas (B-067);
  - la resultante solo entra por SSO.
- **Base de datos:** `videos.owner_id`, los `user_id` de `interactions`, `video_comments.author_id`,
  `clipper_profiles.user_id` y `auth_sessions.user_id` borran en cascada al borrar el usuario. Por eso la cuenta
  eliminada solo se borra en el **último** paso del flujo, cuando ya no le queda nada.
- **`accounts`:**
  - un super admin nunca se asigna editando;
  - nadie cambia su propio rol ni su estado;
  - `DeleteUser` no borra un super admin.

  La fusión no usa esos casos de uso: tiene sus propias reglas, las de arriba.
- **Backoffice:** el detalle de un listado no puede llevar botones propios (B-122), así que el comparador es una
  pantalla propia del grupo Usuarios, no una acción en el detalle del usuario.
- **Eventos:** `accounts.users.merged` ya está apuntado en [events.md](../../notes/events.md) con `survivor_id` y
  `removed_id`.

## Lo que se encontró

- **Columnas que apuntan a un usuario:**

  | Módulo | Columnas |
  |---|---|
  | `videos` | `owner_id` |
  | `interactions` | `video_favorites.user_id`, `video_reactions.user_id`, `video_views.user_id`, `video_comments.author_id` y `video_comments.deleted_by` |
  | `clippers` | `clipper_profiles.user_id` |
  | `access` | `access_rules.subject_id` (sin clave foránea), `access_rules.created_by` y `temporary_links.created_by` |
  | `accounts` | `auth_sessions.user_id` |
  | `settings` | `setting_values.updated_by_id` y `setting_changes.changed_by_id` (historia) |

- **Un flujo** es un `FlowDefinition` en `app/modules/orchestration/flows/`: un evento que lo dispara, un contexto y
  pasos que envían órdenes (`JobOrder`). El modelo a seguir es `clip_deletion.py`. Cada orden la ejecuta su módulo
  con un manejador que debe poder repetirse sin daño.
- **El motivo de cierre de una sesión** (`RevokeReason`) se guarda como texto: un motivo nuevo, `merged`, no necesita
  migración.
- **Una cuenta SSO** se guarda con `auth_provider=oidc`, `password_hash="!oidc"` y `oidc_subject` único.
- **No hace falta ninguna migración**, si nada cambia al trabajar las fases.

## Fase A: `accounts`, evento y flujo

Rama `fusion-cuentas/fase-a`.

- [x] Dominio (`accounts/domain/merge.py`), las reglas de la fusión:
  - una cuenta local y una SSO, distintas, las dos activas;
  - cada campo final (usuario, nombre, bio, avatar, rol) sale de una de las dos;
  - no deja la instancia sin super admin.
- [x] Caso de uso `MergeUsers` (`accounts/application/merge.py`), en una sola unidad de trabajo:
  - comprueba que quien actúa es super admin;
  - bloquea la cuenta que se elimina;
  - si el usuario elegido es el de esa cuenta, se le cambia el suyo, para liberarlo;
  - pasa la identidad SSO a la que se queda si era la local, y le quita la contraseña;
  - aplica los campos elegidos;
  - cierra las sesiones de las dos cuentas (`RevokeReason.MERGED`);
  - audita `user.merge` con los dos ids y los valores elegidos;
  - registra `UsersMerged` en el outbox.

  Lanza excepciones propias: `MergeNotAllowedError`, con el motivo.
- [x] Evento `UsersMerged` (`accounts.users.merged`), exportado en `accounts/public.py`.
- [x] Orden `DeleteMergedUser` (`jobs.accounts.user.delete_merged`) y su manejador:
  - borra la cuenta eliminada si sigue bloqueada;
  - si ya no existe, no hace nada.
- [x] Flujo `accounts.users.merge` (`orchestration/flows/user_merge.py`), por ahora solo con ese último paso.
- [x] Notas: `events.md` (evento, orden y flujo), `accounts/AGENTS.md`.
- [x] Tests:
  - unitarios de las reglas: pares válidos e inválidos, campos fuera de las dos cuentas, último super admin, fusionar
    la propia cuenta;
  - del caso de uso con fakes: sesiones, auditoría, evento, usuario liberado, identidad SSO;
  - de base de datos (SQLite con claves foráneas, como el resto de tests `db`);
  - del flujo: el evento lo dispara y el último paso borra.

## Fase B: los pasos de cada módulo

Rama `fusion-cuentas/fase-b`. Cada módulo declara su orden en `public.py`, su manejador repetible y sus tests `db`. El flujo los ejecuta en este orden, antes de borrar la cuenta:

- [x] `videos`, `jobs.videos.clips.reassign`: `owner_id` de los clips.
- [x] `interactions`, `jobs.interactions.user.merge`:
  - favoritos: uno por clip;
  - vistos: uno por clip, con la primera fecha y la última;
  - reacciones: unión sin repetir emoji, y por encima del máximo de `InteractionsSettings`, las más recientes;
  - comentarios: autor y `deleted_by`.
- [x] `access`, `jobs.access.user.merge`:
  - reglas cuyo sujeto es la cuenta eliminada: pasan a la que se queda, y en un choque gana el bloqueo;
  - `temporary_links.created_by`;
  - `access_rules.created_by` no se toca.
- [x] `clippers`, `jobs.clippers.user.merge`:
  - clip estrella de la que se queda o, si no tiene, el de la otra;
  - recuento del perfil de la que se queda.

  El perfil de la eliminada se va con ella.
- [x] Una consulta de solo lectura de `access` para que el comparador muestre los choques de reglas antes de confirmar.
- [x] Notas: `events.md` y el `AGENTS.md` de cada módulo.

## Fase C: el comparador

Rama `fusion-cuentas/fase-c`.

- **¿Con qué navegador se prueba la pantalla?** (2026-12-01) En esta sesión no hay extensión de Chrome ni Playwright
  en el equipo: con la imagen oficial de Playwright en Docker, solo para esta prueba.

- [x] Pantalla «Fusionar cuentas» en el grupo Usuarios (`accounts/entrypoints/backoffice.py`), solo para super admin:
  - se eligen la cuenta local y la SSO;
  - se elige cuál se queda;
  - se muestra cada campo de las dos, con un desplegable para el valor final;
  - avisa de los choques de reglas de acceso, y de que se cerrará la propia sesión si es el caso;
  - el botón «Fusionar» pide confirmación.

  Los errores de las reglas salen en castellano.
- [x] Tests de la pantalla (permisos, estado inicial, avisos y acción) con `MateuTest` o la API de Mateu.
- [x] Prueba en el navegador (ver *Cómo se verá*).
- [x] Notas: `docs/notes/backoffice.md` y `release-v2.md` (changelog). Al ser la última fase, pasar las conclusiones a
  los `AGENTS.md` y archivar el plan.

## Cómo se verá

- **Fases A y B:** con tests, porque no hay pantalla. Los de repositorio (`db`) corren en SQLite con claves foráneas, con dos
  cuentas creadas por fixture y datos repetidos (el mismo favorito, visto y reacción en las dos), para comprobar la
  deduplicación.
- **Fase C:** en el stack de desarrollo, con datos de prueba que se borran al terminar:
  - una cuenta local de prueba con un clip, un favorito, un visto, una reacción, un comentario y un enlace temporal;
  - una cuenta SSO de prueba, creada en la base con un `oidc_subject` inventado, con datos que choquen con los de la
    local.

  Se fusionan desde el comparador. Después se comprueba en «Flujos» que el flujo termina, y en los listados que todo
  queda en la cuenta que se queda, sin repetidos.

## Preguntas abiertas

Ninguna.

## Fuera de este plan

- Fusionar dos cuentas locales o dos SSO.
- Un endpoint de la API para el frontend.
- Deshacer una fusión.
- Reasignar la auditoría, el historial de ajustes y el autor de las reglas de acceso.
- Copias locales del nombre en otros módulos (`accounts.user.updated`, B-104).

## Cómo quedó

### Fase A (2026-11-30)

- Hecho como estaba escrito. El evento se escribe con el puerto `Outbox`, como en `access`, porque `User` no registra
  eventos.
- `UserRepository` gana `count_with_role` y `move_oidc_identity`. Esta última suelta primero el `oidc_subject` de la
  cuenta eliminada y después se lo da a la que se queda, porque la columna es única.
- `"!oidc"` pasa a ser la constante `OIDC_PASSWORD_HASH`, que usan el login OIDC y la fusión.
- El último paso solo borra una cuenta bloqueada con el nombre `merged-<id>`: es la marca de la fusión, sin columna
  nueva y sin migración.
- Los diagramas de login se movieron a `app/modules/accounts/flows.md` (respuesta de arriba).
- La revisión encontró un fallo. Con dos fusiones del mismo par a la vez (un doble clic), la segunda copiaba a la cuenta
  que se queda una identidad SSO ya vacía. Ahora `MergeUsers` lee las dos cuentas con `SELECT … FOR UPDATE`
  (`get_by_id(lock=True)`), y la segunda se rechaza por cuenta bloqueada. Lleva su test de regresión.

### Fase B (2026-12-01)

- Hecho como estaba escrito. Al abrir la fase se respondieron cómo se juntan los vistos y la fecha del favorito
  (arriba).
- `interactions` mueve sus filas con un puerto propio, `InteractionMergeStore`; las decisiones están en
  `interactions/domain/merge.py` (`merge_views`, `merge_reactions`). Al quitar un favorito repetido mantiene
  `videos.favorite_count`, como ya hacía `add_favorite` (excepción conocida B-098, sin imports nuevos).
- `access`: una lectura nueva, `of_subject`; los cambios se hacen con `remove` y `add`, conservando el id, el autor y la
  fecha. `plan_rule_merge` también da los choques a `RuleConflictsOfMerge`, para el comparador.
- `videos` no ejecutaba ninguna orden hasta ahora: gana su `JOB_ROUTES`, que reúne `app/bootstrap/messaging.py`.
- Test de punta a punta (`tests/db/test_user_merge.py`): dos cuentas con clips, favoritos, vistos, reacciones,
  comentario, reglas, enlace y perfil; la fusión; y cada paso del flujo, dos veces, por la ruta del ejecutor.

### Fase C (2026-12-01)

- Pantalla `MergeAccounts` (ruta `users-merge`, grupo Usuarios), solo para `super_admin`:
  - «Comparar» llena los desplegables de los valores finales: cada opción dice el valor de la cuenta que se queda o
    el de la otra;
  - los avisos dicen los choques de reglas (`RuleConflictsOfMerge.describe`, con el nombre del vídeo o la categoría)
    y si se cerrará la propia sesión;
  - «Fusionar» pide confirmación y se niega si las cuentas o la que se queda cambiaron desde «Comparar».
- `AccountsServices` gana `merge_users` y `merge_rule_conflicts`; este último lo monta el `wiring` con
  `access.wiring.build_rule_conflicts_of_merge`.
- Hallazgo `2026-12-01-mateu-hidden-form-field`: `Hidden()` sin expresión no oculta un campo de formulario; rodeo
  `Hidden("true")`.
- Prueba en el navegador (Playwright en Docker, 2026-12-01): una cuenta local y una SSO de prueba con clips,
  favorito, visto y reacción repetidos, comentario, reglas que chocan, enlace y perfil; fusión desde la pantalla;
  el flujo terminó con sus 5 pasos en el primer intento, «Flujos» lo muestra completado y en la base todo quedó en la
  cuenta que se queda, sin repetidos. Los datos de prueba y la cuenta super admin temporal se borraron después.
