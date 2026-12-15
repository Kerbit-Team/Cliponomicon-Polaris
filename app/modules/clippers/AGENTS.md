# clippers — notas

Perfiles de clipeador (B-073, RF-05, decisión 35). Plan:
[docs/plans/archive/2026-11-29-clipeadores-carrusel-discord.md](../../../docs/plans/archive/2026-11-29-clipeadores-carrusel-discord.md).
Rutas en `entrypoints/routes.py` (`/clippers`, `/me/clipper/star-clip`); casos de uso en
`application/profiles.py`.

## Cómo encaja

- **Es una proyección (decisión 4):** la tabla `clipper_profiles` guarda, por usuario, el número de clips, la categoría
  estrella, la fecha del último clip y el clip estrella elegido. Nadie depende de `clippers`.
- **Cuenta solo los clips `ready` que puede ver un anónimo** (`view_filter(None)`), para que un perfil público no deje
  ver clips ocultos. Con 0 clips el perfil se oculta, pero la fila se queda: guarda el clip estrella elegido.
- **No lee tablas de otros módulos (decisión 2).** Lo pide por puertos que monta `wiring.py`:
  - `PublicClips`: `videos` (`ready_clips`, `existing_ids`) y la ACL;
  - `ClipperUsers`: nombres y avatar, de `accounts` (`UserNames`);
  - `CategoryNames`: nombres de categoría, de `catalog` (`ReadCatalog`);
  - `ClipCards`: título y miniatura del clip estrella, solo si ahora es `ready` y público.
- **Los nombres se guardan solo para ordenar y buscar** (respuesta del plan). La respuesta los lee al momento de
  `accounts`; tras un cambio de nombre, el orden y la búsqueda se ponen al día en el siguiente recuento.

## Cuándo se recuenta

`RefreshClippers.refresh` recuenta a un dueño entero desde cero, así que repetir la orden da lo mismo. `rebuild`
recuenta a todos y borra el perfil de un usuario que ya no existe.

```mermaid
flowchart LR
    P["media.clip.processing<br/>(último paso)"] -->|clip_id| R[jobs.clippers.profile.refresh]
    D["videos.clip.deletion<br/>(último paso)"] -->|user_id| R
    U[videos.clip.updated] --> F1[flujo clippers.profile.refresh] --> R
    A[access.rules.changed] -->|regla de un clip| F1
    A -->|instancia, categoría o tag| F2["flujo clippers.profiles.rebuild<br/>(uno a la vez)"] --> B[jobs.clippers.profiles.rebuild]
    N["tarea programada<br/>cada noche 03:45"] --> F2
```

- **El paso de `media.clip.processing` va el último:** el motor busca los pasos por su posición, y un flujo que ya
  corría cuando llegó este paso conserva los suyos.
- **Solo corre una reconstrucción a la vez.** Un cambio de regla que llega mientras corre se pierde; lo recoge la
  reconstrucción de la noche, que también arregla lo que ningún evento avisa (una categoría o un usuario borrados).

## Invariantes

- Categoría estrella: la de más clips; en un empate, la del clip más reciente (`domain/profiles.py`, `summarize`).
- El clip estrella (`StarClip`) es propio, `ready` y público al elegirlo. Si la ACL lo oculta después, no se enseña y se
  guarda; si se borra, el recuento lo vacía y no se reasigna.
- El avatar público (`/clippers/{id}/avatar`) solo se sirve mientras el perfil es visible.

## Fusión de cuentas (B-082)

- Orden `jobs.clippers.user.merge` (`RefreshClippers.merge`), después de que `videos` reasigne los clips:
  - recuenta a la cuenta que se queda;
  - le da el clip estrella de la eliminada si no tenía uno (decisión 40);
  - borra el perfil de la eliminada.

  Plan [2026-11-30-fusion-cuentas.md](../../../docs/plans/archive/2026-11-30-fusion-cuentas.md).

## Pendiente

- Si se cambia un nombre de usuario, el orden y la búsqueda esperan al siguiente recuento: `accounts` no emite
  `accounts.user.updated`.
- `ClipCards` carga cada clip estrella de una página por separado: hasta `limit` consultas.
