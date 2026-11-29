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

## Invariantes

- `access_rules` no tiene claves ajenas: `scope_id` puede ser un clip, una categoría o un tag, y `subject_id` un
  usuario, de tablas de otros módulos. Un id que no aplica se guarda como `""`, no `NULL`, porque MySQL deja repetir
  `NULL` en un índice único.
- `ManageRules`: el dueño gestiona las reglas de su clip; los admins, todas. Un alcance de clip exige su `ClipFacts`, y
  una regla solo se borra a través de su propio clip. Se audita (`access.rule.create`, `access.rule.delete`) salvo
  cuando el dueño cambia su propio clip.
- Al borrar un clip, el flujo `videos.clip.deletion` manda `access.clip_rules.delete`, y `DeleteClipRules` borra sus
  reglas. Repetirla no borra nada más.

## Pendiente

- Las reglas de una categoría, un tag o un usuario borrados se quedan, porque no hay eventos de esos borrados. No
  cambian ninguna decisión, ya que nada las alcanza.
