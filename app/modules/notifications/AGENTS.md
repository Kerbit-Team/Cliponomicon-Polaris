# notifications

Avisos fuera de la instancia: hoy, Discord (B-079). También sirve `/share/{id}`, la tarjeta que Discord despliega
(decisión 43). Antes el aviso vivía en `media`; salió de allí con B-102.

## Cómo encaja

- **Órdenes:**
  - `notifications.discord.clip_ready`: segundo paso del flujo `media.clip.processing`;
  - `notifications.discord.carousel`: flujo `notifications.discord.carousel`, que nace con `discovery.carousel.selected`.
- **Clips:** los lee de `videos`, sus ficheros de `media` y los permisos de `access`, a través del puerto
  `ShareableClips` (adaptador en `wiring.py`). Un clip «se puede compartir» si está `ready` y un anónimo puede verlo e
  insertarlo: `can(None, embed)`, que ya exige `view`.
- **Ajustes:** `DiscordSettings`, en `public.py`. Su `section_key` sigue siendo `discord`, así que los valores
  guardados cuando estaba en `media` se conservan.

## Invariantes

- **Un aviso por clip y un mensaje del carrusel por día, como mucho (B-046).** Cada uno deja una fila en
  `notification_deliveries` (`kind`, `subject` = id del clip o día, `status`, `reason`), con clave única por
  `kind` y `subject`. Una fila de ese clip o día, en cualquier estado, impide volver a enviarlo:
  - `sent`: se envió.
  - `skipped`: no se envió, y `reason` dice por qué: `disabled`, `missing_webhook_url`, `missing_public_base_url`,
    `not_public` o `empty`. Activar los avisos después no anuncia los clips ya omitidos.
  - `failed`: el webhook falló también en el último intento.
- **Un fallo del webhook** es temporal: el orquestador lo reintenta. Solo el último intento escribe `failed`. La fila
  se escribe después de enviar, así que un worker que muere justo entre medias puede enviarlo dos veces.
- **Sin filas antiguas:** la tabla no trae los clips anunciados antes de crearla. Un clip ya anunciado que se reprocesa
  después de actualizar puede anunciarse una vez más.
- **Mensajes sin menciones** (`allowed_mentions` vacío): un nombre como `@everyone` queda como texto. Un error nunca
  lleva la URL del webhook, porque esa URL contiene su token.
- **`/share/{id}`** nunca muestra el título de un clip que no tiene tarjeta, y responde igual si el clip no existe.
  Escapa todo lo que escribe en el HTML. El detalle está en [api.md](../../../docs/notes/api.md) › Compartir.

## Flujos

```mermaid
sequenceDiagram
    participant OR as Orquestador
    participant JR as JobRunner
    participant NT as Notices
    participant DB as notification_deliveries
    participant DC as Discord

    OR->>JR: jobs.notifications.discord.clip_ready (o .carousel)
    JR->>NT: clip_ready(clip_id) / carousel(day, ids)
    NT->>DB: ¿ya hay fila?
    alt ya avisado u omitido
        NT-->>JR: nada
    else falta algo o no es público
        NT->>DB: skipped + motivo
    else
        NT->>DC: POST webhook (enlaces /share)
        alt responde bien
            NT->>DB: sent
        else falla
            NT->>DB: failed (solo en el último intento)
            NT-->>JR: DiscordError → reintento
        end
    end
```

## Prueba real

`app discord-probe <clip> [--carousel] [--dry-run]` muestra la página `/share` del clip y dice si su tarjeta es
completa. Sin `--dry-run`, la publica en el webhook con una línea de prueba. No necesita «Activado» y no escribe
ninguna fila, así que no cuenta como el aviso del clip.

## Pendiente

- B-048: ver en el backoffice el estado de cada aviso (la tabla ya lo guarda).
- Entregar el mp4 con X-Accel cuando se haga en `media` (hoy, `FileResponse`).
