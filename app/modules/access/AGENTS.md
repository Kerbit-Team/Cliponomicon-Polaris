# access — notas

La ACL (B-068, decisión 27): reglas de quién puede ver, descargar, interactuar o insertar cada clip. Plan y fases:
[docs/plans/archive/2026-11-28-acl.md](../../../docs/plans/archive/2026-11-28-acl.md). `videos`, `media` e `interactions` le preguntan
desde la fase B; la gestión por API y backoffice es de la fase C.

## Cómo encaja

- **Una regla:** sujeto (`user` + id, `anonymous`, `registered`), efecto (`allow`, `block`), acción (`view`,
  `download`, `interact`, `embed`) y alcance (`instance`, `category` + id, `tag` + id, `clip` + id). Una sola regla
  por sujeto, acción y alcance (índice único de `access_rules`).
- **La precedencia vive solo en `domain/rules.py`** (`decide`). Su diagrama está en el plan › *Cómo se decide*:
  - el dueño y los admins pueden todo;
  - sin «ver», ninguna otra acción;
  - decide el nivel más cercano al clip que tenga reglas para el actor: clip, luego categorías y tags juntos, luego
    instancia;
  - dentro del nivel, las reglas con nombre de usuario ganan a las de grupo, y entre ellas gana el bloqueo;
  - sin reglas, permitido.
- **Listados:** `view_filter` da un `ViewFilter` con la misma respuesta, en forma de conjuntos que una consulta SQL
  puede aplicar. `ViewFilter.admits` es su versión en Python, y un test compara las dos con reglas al azar. Si cambias
  una, cambia la otra.
- **`access` no lee `videos` ni `catalog`** (decisión 2): quien pregunta le pasa un `ClipFacts` (id, dueño,
  categorías y tags).
- **Lo que necesita de otros módulos entra por puertos** montados en `wiring.py`: `UserDirectory` (si un usuario
  existe, para rechazar con 422 una regla que nombra a otro) y `RuleTargets` (nombres e ids de usuarios, categorías,
  tags y clips, para el backoffice).
- **Quién gestiona:** la API de un clip (`videos`, `ClipAccessRules`) y el backoffice (`RulesConsole`, solo admins)
  llaman a `ManageRules`. Los textos en castellano de una regla salen de `application/rule_text.py`, que comparten
  «Reglas de acceso» y el detalle de «Vídeos».

- **Caché (decisión 27c):** `CheckAccess` guarda en Redis (`infrastructure/decision_cache.py`) el `ViewFilter` de
  cada actor y cada respuesta de `can`, durante 5 min. Cada cambio de regla, tras su commit, sube una generación que va
  en todas las claves. La generación se lee antes que las reglas, así que una respuesta calculada mientras cambiaba una
  regla queda en una generación vieja y nadie la lee. Si Redis falla, se decide con MySQL, se avisa en el log y no se
  vuelve a probar Redis en 30 s.

- **Enlaces temporales (B-069, decisión 28; plan
  [docs/plans/archive/2026-11-29-enlaces-temporales.md](../../../docs/plans/archive/2026-11-29-enlaces-temporales.md)):** un enlace
  (`domain/links.py`) abre un solo clip a cualquiera que tenga su código, o solo a registrados, con las acciones que
  elige quien lo crea (siempre «ver»). «Interactuar» pide sesión aunque el enlace sea para cualquiera. `ManageLinks`
  los crea, lista y revoca con los permisos de las reglas (`can_manage`). La API vive en `videos` (`ClipLinks`,
  `entrypoints/link_routes.py`), que carga el clip, como con las reglas. Las duraciones salen de `AccessSettings`, que
  está en `wiring.py` y no en `public.py`: el `domain` de otros módulos importa `public.py` y no debe arrastrar el
  módulo de ajustes.
- **Abrir un enlace:** `OpenLinks.grant(code)` da un `LinkGrant`, que responde a `can(actor, acción, clip)` como
  `CheckAccess`, pero desde el enlace: solo su clip y solo sus acciones. Los casos de uso de `videos`, `media` e
  `interactions` lo reciben en lugar de `CheckAccess` (dependencias `*_by_link` de sus `wiring.py`) y no saben de
  enlaces. Sin enlace válido, el grant no deja nada, así que todo fallo acaba en el mismo 404. `record_use` suma un uso
  con un solo `UPDATE`, solo en `GET /links/{code}`.
- **Backoffice y limpieza:** `LinksConsole` da todos los enlaces a los admins, con el título del clip y el nombre del
  creador (por `RuleTargets`), y revoca cualquiera a través de `ManageLinks`. Un enlace de un clip borrado se revoca
  sin dueño, así que queda auditado. `PurgeOldLinks` (orden `access.links.purge`, tarea nocturna) borra los revocados
  o caducados hace más de `link_retention_days`.

## Invariantes

- `access_rules` no tiene claves ajenas: `scope_id` puede ser un clip, una categoría o un tag, y `subject_id` un
  usuario, de tablas de otros módulos. Un id que no aplica se guarda como `""`, no `NULL`, porque MySQL deja repetir
  `NULL` en un índice único.
- `ManageRules`: el dueño gestiona las reglas de su clip; los admins, todas. Un alcance de clip exige su `ClipFacts`, y
  una regla solo se borra a través de su propio clip. Se audita (`access.rule.create`, `access.rule.delete`) salvo
  cuando el dueño cambia su propio clip.
- Cada regla creada o borrada escribe `access.rules.changed` en la misma transacción (B-073), con su alcance y, si es
  de un clip, su dueño: `clippers` recuenta a partir de él.
- Al borrar un clip, el flujo `videos.clip.deletion` manda `access.clip_rules.delete`, y `DeleteClipRules` borra sus
  reglas y sus enlaces temporales. Repetirla no borra nada más.
- De un enlace solo se guarda el hash (SHA-256) de su código; el código sale una vez, en la respuesta que lo crea, y
  nunca va a los logs ni a la auditoría. Un SHA-256 simple basta porque el código son 128 bits al azar. Revocar no
  borra: marca `revoked_at`, y la limpieza de los viejos es una tarea programada.

## Fusión de cuentas (B-082)

- Orden `jobs.access.user.merge` (`MergeAccessOfUser`). `plan_rule_merge` (`domain/merge.py`) reparte las reglas de la
  cuenta eliminada:
  - sin regla de la que se queda para esa acción y ámbito: pasa a la que se queda con su id, su autor y su fecha;
  - con la misma: sobra;
  - con la contraria: gana el bloqueo (decisión 40).
- `RuleConflictsOfMerge` da esos choques sin cambiar nada, para el comparador.
- El autor de los enlaces temporales se reasigna, porque decide «mis enlaces»; el de las reglas no, porque es historia
  (respuestas del usuario, 2026-11-30). Tras el commit se vacía la caché de decisiones. Plan [2026-11-30-fusion-cuentas.md](../../../docs/plans/archive/2026-11-30-fusion-cuentas.md).

## Pendiente

- Las reglas de una categoría, un tag o un usuario borrados se quedan, porque no hay eventos de esos borrados. No
  cambian ninguna decisión, ya que nada las alcanza.
