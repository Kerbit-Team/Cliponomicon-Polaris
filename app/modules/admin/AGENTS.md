# admin — notas

El router `/admin/*` que usaba el backoffice viejo de React (borrado el 2026-11-25). **Se retira
en el paso 1.10**, cuando las pantallas de Mateu cubran lo que hacía; no se le añade nada nuevo.

## Lo que ya está decidido

- **No tiene `domain/` ni `application/`**: las rutas usan `AdminReadModel`, `AdminEventRecorder`
  y `AdminQueueInspector` de `infrastructure/` y, a veces, casos de uso y puertos de `videos`,
  `media` y `accounts`. Sigue con `User`, no con `Actor`.
- **Su auditoría guarda por su cuenta**, aunque la operación falle (excepción a la unidad de
  trabajo). `AdminAuditEntryModel` es otro nombre de `AuditEntryModel` de `shared`.
- Desde el 1.3c-3, la cola RQ y `worker_events` son de [media](../media/AGENTS.md); las rutas
  `/admin/queue/*` usan sus casos de uso.
