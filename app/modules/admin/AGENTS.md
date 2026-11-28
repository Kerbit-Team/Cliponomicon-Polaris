# admin — notas

El router `/admin/*` que usaba el backoffice viejo de React (borrado el 2026-11-25). **Se retira
en el paso 1.10**, cuando las pantallas de Mateu cubran lo que hacía; no se le añade nada nuevo.

## Lo que ya está decidido

- **No tiene `domain/` ni `application/`**: las rutas usan `AdminReadModel` y `AdminEventRecorder`
  de `infrastructure/` y, a veces, casos de uso y puertos de `videos`,
  `media` y `accounts`. Sigue con `User`, no con `Actor`.
- **Su auditoría guarda por su cuenta**, aunque la operación falle (excepción a la unidad de
  trabajo). `AdminAuditEntryModel` es otro nombre de `AuditEntryModel` de `shared`.
- `worker_events` es de [media](../media/AGENTS.md) desde el 1.3c-3. `/admin/queue/*` se fue con RQ en el 1.8b.
- `/admin/dashboard` (1.8b): `SqlAlchemyAdminReadModel` lee de `DashboardSources`, que monta `wiring.py`: órdenes en
  NATS, flujos de procesado muertos, supervisores con latido y un ping a Redis (`infrastructure/health.py`).
