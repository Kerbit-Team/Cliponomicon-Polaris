# discovery — notas

El carrusel diario (B-078, RNF-07, decisión 37) y, más adelante, la popularidad. Plan:
[docs/plans/archive/2026-11-29-clipeadores-carrusel-discord.md](../../../docs/plans/archive/2026-11-29-clipeadores-carrusel-discord.md).
Caso de uso `DailyCarousel` en `application/carousel.py`.

## Cómo encaja

- **No tiene rutas.** `GET /carousel` vive en `videos`, que pinta cada clip como en `/videos`, y pide la selección a
  `DailyCarousel` desde `videos/wiring.py` (respuesta del plan). Así no hace falta una excepción de import, aunque
  `videos` depende de `discovery` en su `wiring.py`.
- **Los candidatos** son los clips `ready` que puede ver un anónimo (`PublicClipIds`, de `videos` y la ACL).
- **La selección del día vive en Redis** (`infrastructure/carousel_store.py`), con la fecha local como clave y dos días
  de vida. «Día local» es la zona de Configuración › Orquestación (`local_today` en `wiring.py`).

## Cómo se elige

```mermaid
flowchart TD
    T["tarea discovery.carousel.daily<br/>00:00 local"] --> S[DailyCarousel.select]
    G[GET /carousel] --> R[DailyCarousel.read]
    R -->|hay selección guardada| F[quita los que ya no son públicos]
    R -->|no hay| C[elige al azar y la guarda con SET NX]
    S --> C
    C --> F
    S --> E[discovery.carousel.selected]
    C -.->|Redis caído| D[elección con la fecha como semilla]
```

- **La primera selección guardada gana** (`SET NX`): si una petición elige justo después de medianoche, la tarea
  encuentra la suya, la anuncia y no elige otra.
- **Solo la tarea emite `discovery.carousel.selected`.** Un recálculo porque se perdió la clave no lo emite, así que
  Discord recibe un mensaje al día.
- **Sin Redis** (decisión 26), la elección sale de un generador con la fecha como semilla: es la misma en todas las
  peticiones del día. Se avisa en el log.

## Invariantes

- Hasta 5 clips, sin repetir; con menos candidatos, los que haya (`domain/carousel.py`).
- Leer nunca elige otros si hay selección guardada: los que dejan de ser públicos solo desaparecen.

## Pendiente

- La popularidad (decisión 4, «más adelante»).
