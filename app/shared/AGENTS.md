# shared — notas

Lo genérico que usan todos los módulos: base de datos, unidad de trabajo, `Actor`, auditoría,
idempotencia, logging, candado distribuido y mensajería. **No depende de ningún módulo**
(import-linter). Las reglas de uso están en [code.md](../../docs/rules/code.md); la mensajería y
el rol worker tienen sus notas en [messaging](infrastructure/messaging/AGENTS.md) y
[workers](infrastructure/workers/AGENTS.md). `Actor` y el puerto de identidad están descritos en
[accounts](../modules/accounts/AGENTS.md), que los implementa.

## Transacciones (unidad de trabajo, paso 0.7)

- Puerto `UnitOfWork` (`app/shared/domain/unit_of_work.py`) con `commit()` y `rollback()`; adaptador `SqlAlchemyUnitOfWork`
  y `get_unit_of_work` en `app/shared/wiring.py`. Comparte la sesión de la petición con los repositorios.
- Los repositorios no hacen `commit`: usan `flush_changes` (flush + expirar), que mantiene los valores que pone la base
  (`updated_at`, valores por defecto) y deja los errores de integridad dentro del repositorio.
- Guarda quien orquesta: el caso de uso o, si no hay, la ruta (categorías, tags, usuarios, reintento). Lo irreversible va después:

```mermaid
sequenceDiagram
    participant R as Ruta
    participant UC as Caso de uso
    participant Repo as Repositorio
    participant UoW as UnitOfWork
    participant Ext as Ficheros / cola
    R->>UC: execute()
    UC->>Repo: create / update (flush)
    UC->>UoW: commit()
    UC-->>R: resultado
    R->>Ext: encolar, borrar ficheros
    Note over UC,UoW: si algo falla antes del commit, no se guarda nada
```

- Procesado en el worker: tres `commit` (procesando, listo o fallido), para que el estado «procesando» se vea mientras FFmpeg trabaja.
- Excepción que guarda por su cuenta: la idempotencia. Reserva la clave al momento, en una sesión propia que abre y cierra en
  cada llamada, así que no toca la transacción de la petición (B-107).

## Auditoría (paso 1.3c-1)

- Puerto `AuditLog` en `app/shared/domain/audit.py`; adaptador `SqlAlchemyAuditLog` en `app/shared/infrastructure/audit.py`,
  que escribe en la tabla `admin_audit_entries` (mantiene el nombre; sin migración). `get_audit_log` en `app/shared/wiring.py`.
- No hace `commit` propio: el caso de uso lo registra antes de su `commit()`, así que la
  entrada solo existe si el cambio se guardó.
- Lo usan los casos de uso de cuentas (`accounts/application/user_management.py` y `RegisterUser` con `actor`), tanto desde
  `/users` y `/auth/register` como desde el backoffice. Acciones: `user.create`, `user.update` (con los valores antes y después),
  `user.delete` y `user.password.set` (solo cuando un admin pone la contraseña de otro; nunca se guarda la contraseña).
- Fechas (1.5d, B-125): `created_at` de la auditoría es `DATETIME(6)` en MySQL/MariaDB
  (`PreciseDateTime` de `app/shared/infrastructure/db/types.py`) y lo pone el código con `utc_now()`, sin valor por defecto
  en la base. Así las acciones del mismo segundo conservan su orden.
- Más acciones auditadas: `video.processing.retry` y `video.delete` (1.3c-2); `queue.job.requeue`, `queue.job.delete` y
  `queue.failed_jobs.clear` (1.3c-3). Las de cola y reprocesado se auditan también cuando fallan.
- Lectura (1.3c-4): puerto `AuditTrail` (`list` con filtros y página, `get`) y adaptador `SqlAlchemyAuditTrail` en los mismos
  ficheros; `get_audit_trail` y `open_audit_trail` en `app/shared/wiring.py`. Lo usan la pantalla «Auditoría»
  (`app/shared/entrypoints/audit_backoffice.py`).

## Candado distribuido (paso 1.4)

- Para que una pieza del rol `worker` (relay del outbox, orquestador, supervisor) tenga una sola instancia activa (decisión 11b).
  Aún no lo usa nadie; el primero será el relay (1.5).
- Puerto `DistributedLock` en `app/shared/domain/locks.py`: `acquire(name, wait_seconds=0)` devuelve un `LockHandle` o `None`.
  El handle tiene `release()`, sirve como `with` e `is_held()`, que el líder debe consultar cada cierto tiempo para saber si
  sigue siéndolo (p. ej. si MySQL se reinició).
- Adaptador `MySqlDistributedLock` (`app/shared/infrastructure/locks/mysql.py`), también válido para MariaDB: `GET_LOCK`,
  `RELEASE_LOCK` e `IS_USED_LOCK` sobre una conexión propia de un engine con `NullPool`. Si el proceso muere, la base cierra la
  conexión y suelta el candado. Los nombres llevan el prefijo `cliponomicon:` y se acortan con un hash si pasan de 64 caracteres.
- Adaptador `PostgresDistributedLock` (`locks/postgres.py`): `pg_advisory_lock` con un número sacado del nombre, también sobre una
  conexión propia. No sirve a través de PgBouncer en modo transacción.
- `get_distributed_lock()` en `app/shared/wiring.py` elige el adaptador por el motor de `DATABASE_URL`; SQLite, que solo se usa en
  los tests, da `UnsupportedDatabaseError`.
- Contrato común en `tests/shared/lock_contract.py`, probado con el doble (`FakeDistributedLock`) y con los tres motores
  (`./run engines`).

## Motores de base de datos (B-096)

- MySQL 8.4, MariaDB 11.8 y PostgreSQL 17 se comportan igual para el resto del código:
  - `matches_text` (`db/search.py`) busca sin mayúsculas ni acentos; en PostgreSQL, con `unaccent`;
  - `UniqueName` (`db/types.py`) es un nombre que no se repite aunque cambien mayúsculas o acentos; en PostgreSQL, con la
    colación `polaris_names`, que crea una migración. `ILIKE` no funciona sobre ella: se busca con `matches_text`;
  - `ImageBytes` (`db/types.py`) guarda imágenes de hasta 16 MB. Un `LargeBinary` a secas se queda en 64 KB en MySQL y MariaDB;
  - `new_engine` (`db/session.py`) apaga `innodb_snapshot_isolation` en MariaDB. Con él encendido, bloquear una fila que otro
    cambió desde que empezó la transacción da un error en vez de leer la nueva.
