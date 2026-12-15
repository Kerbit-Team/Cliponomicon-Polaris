# backups — notas

Copias de seguridad (B-080, decisión 38). Plan y fases:
[docs/plans/archive/2026-12-01-copias-seguridad.md](../../../docs/plans/archive/2026-12-01-copias-seguridad.md). La fase
A trajo los destinos, la copia diaria de la base y su retención; la B, la copia semanal de vídeos y el «sigo
trabajando» del orquestador; la C, la lista de copias con el borrado a mano; la D, `app restore` con el modo
mantenimiento.

## Cómo encaja

- **Todo es solo para super admin**: los casos de uso lo comprueban (`BackupPermissionError`) y la pantalla lleva
  `@eyes_only(roles=["super_admin"])`.
- **Un destino** (`domain/model.py`, `Destination`) es una carpeta con ruta absoluta **montada en el worker**. La API
  no la ve. Cada tipo de copia (base, vídeos) va a un único destino: marcar «Para la base» en uno quita la marca del
  que la tenía (`ManageDestinations.save`). Un destino marcado no se puede borrar.
- **Comprobar un destino es cosa del worker**: al crear un destino o cambiar su carpeta sale `DestinationSaved`. El
  flujo `backups.destination.check` manda la orden `CheckDestination`, y `CheckDestinationFolder` escribe y borra un
  fichero de prueba y guarda el resultado (`checked_at`, `check_error`). La pantalla lo muestra en «Comprobación».
- **La copia de la base** (`application/database.py`, `BackupDatabase`):
  - se lanza con el flujo `backups.database`, desde su tarea programada (03:30) o con «Lanzar ahora»;
  - una a la vez, con el candado `backups.database` sin espera; si está tomado, la segunda no hace nada;
  - escribe `<carpeta>/<instancia>/database/<AAAAMMDDTHHMMSSZ>.sql.gz`, donde la instancia es el ajuste
    «Nombre de la instancia» (por defecto `polaris`);
  - la fila se guarda como `running` **antes** del volcado, para que un corte deje rastro;
  - si falla, borra el fichero a medias, marca la copia `failed` con el error y relanza `BackupFailedError`, así que el
    paso del flujo falla y se reintenta como cualquier otro;
  - con el candado tomado, una copia suelta que sigue `running` es de un worker que murió: se marca `failed`
    («Interrumpida…») y se borra su fichero a medias;
  - nunca sobrescribe un fichero que ya existe (dos copias en el mismo segundo): esa copia falla y el reintento usa
    otra hora. Al fallar solo borra el fichero que empezó ella.
- **Retención** (`copies_to_prune`): se guardan las últimas N copias completadas («Copias de la base»). Las
  completadas que sobran y las fallidas anteriores a la más antigua que se guarda se borran. Las fallidas más nuevas
  se quedan para que se vea su error. Las copias `running` y las emparejadas con una copia de vídeos (`paired_id`)
  no cuentan. Las filas se borran en el commit y los ficheros después, porque un fichero borrado no se puede deshacer.
- **Volcado**: `_dump_tool` (`wiring.py`) elige el adaptador por el motor de `DATABASE_URL` (B-096). Lo común está en
  `infrastructure/native_dump.py`. Cada volcado dice en su cabecera de qué motor es, y `check` rechaza el de otro.
- **MySQL** (`infrastructure/mysql_dump.py`, `MysqlDumpTool`): `mysqldump` de Oracle 8.4 (decisión 38b), con
  `--single-transaction` (sin bloquear tablas), `--no-tablespaces`, triggers y `utf8mb4`. Sin rutinas ni eventos: la
  aplicación no los crea. La contraseña va en un fichero de opciones temporal con permisos 0600, nunca en la línea de
  órdenes. La salida pasa por gzip sin cargarse en memoria.
- **MariaDB** (`MariadbDumpTool`): lo mismo con `mariadb-dump` y `mariadb`, sin exigir un certificado verificable, como la app.
- **PostgreSQL** (`infrastructure/postgres_dump.py`): `pg_dump` y `psql`, sin dueños ni permisos. La carga borra las tablas y
  lee el volcado en una transacción: si falla, la base queda como estaba. `pg_dump` no puede ser más viejo que el servidor.
- **La copia de vídeos** (`application/videos.py`, `BackupVideos`; reglas en `domain/videos.py`):
  - flujo `backups.videos`, tarea semanal (domingo 04:30); candado `backups.videos`;
  - primero un volcado de la base (fila `database` con `paired_id` hacia la copia de vídeos, y al revés): lo que se
    sube durante la copia sobra en la restauración en vez de faltar. Ese volcado no cuenta para «Copias de la base»;
  - copia `originals`, `variants` y `thumbnails` (`VIDEO_BACKUP_FOLDERS` y `video_storage_root()` de `media`), no las
    carpetas de trabajo;
  - en el destino: `<carpeta>/<instancia>/videos/<cadena>/<AAAAMMDDTHHMMSSZ>/` con `files/` (misma estructura y fecha
    de modificación), `database.sql.gz` y `manifest.json`. La ruta de la fila es esa carpeta y su checksum, el del
    manifest;
  - **cadenas** (`next_video_copy`): la siguiente copia es completa si no hay cadena, si la última está en otro destino o
    si ya tiene «Copias de vídeos» completadas; si no, es incremental. Una completa terminada borra las demás cadenas
    con sus volcados (`chains_to_drop`; respuesta del 2026-12-02: también la de un destino antiguo);
  - **incremental** (`plan_files`): compara con el estado de la cadena leído de sus manifests (`chain_state`); un
    fichero con el mismo tamaño y fecha no se vuelve a leer. Si un manifest no se puede leer, empieza una cadena nueva;
  - al fallar, borra la carpeta que creó y marca las dos filas `failed`; una copia `running` que encuentra al empezar
    es de un worker muerto y se cierra igual.
- **La lista «Copias de seguridad»** (`application/copies.py`, `ManageCopies`; reglas en `domain/deletion.py`):
  - una fila por copia, la más nueva primero. El volcado de una copia de vídeos no es una fila: va en la columna «Su
    base» (respuesta del 2026-12-08);
  - el comando para restaurar es `app restore '<ruta>'` (`restore_command`), solo en las completadas: por ruta, para
    que sirva sin la base;
  - **borrar** (`plan_deletion`): la copia completa de vídeos se lleva su cadena; una incremental, solo si las más
    nuevas de su cadena con ficheros también se borran; una fallida, siempre. Nada que se esté haciendo, ni su cadena;
  - las fallidas no tienen ficheros: su fila se borra en el momento. Las demás pasan a `deleting` («Borrando») y
    `CopiesDeletionRequested` lleva al worker (`RemoveCopies`, flujo `backups.copies.delete`), que borra con el
    candado de su tipo, las de vídeos de la más nueva a la más antigua. La que no puede borrar se queda `deleting` con
    el error; volver a borrarla lo reintenta;
  - una carpeta que no está cuenta como borrada solo si está la de su tipo (`…/videos` o `…/database`); si no, el
    destino no está montado y la copia no se toca;
  - cada copia de la lista borrada deja una entrada de auditoría `backups.copy.delete` con su ruta;
  - Mateu enseña la columna «Id» y no pinta `@subtitle` en un listado: hallazgo `2026-12-08-mateu-listing-id-column`.
- **Restaurar** (`app restore "<ruta>"`, en `app/bootstrap/restore_cli.py`; casos de uso en `application/restore.py`):
  - solo por ruta (respuesta del 2026-12-08): un `.sql.gz` de `…/database/` o la carpeta de una copia de vídeos. El
    volcado emparejado suelto no se acepta: se restaura con su copia;
  - `PrepareRestore` lo comprueba todo sin tocar nada: que el volcado sea de este motor, el gzip entero y, si el registro tiene la copia, su SHA-256; en
    una de vídeos, la cadena desde su última copia completa (`restore_chain`), su volcado y cada fichero que restaura,
    leído de la copia que lo escribió por última vez (`chain_files`). Un fichero fuera de las carpetas de vídeos falla;
  - después: nombre de la instancia, mantenimiento, espera a los trabajos, copia de la base actual sin borrar copias
    viejas (`execute(prune=False)`: podría llevarse la que se restaura), carga (`DatabaseBackupTool.load`, que borra
    antes todas las tablas), vídeos (`RestoreVideos`: copia lo que difiere en tamaño o fecha y borra lo que la copia no
    tiene), migraciones, registro de copias, colas de NATS vaciadas y fuera de mantenimiento;
  - **el registro de copias y los destinos se leen antes de cargar y se vuelven a poner** (`KeepBackupRecord`): el
    volcado trae su propia copia como `running` y la siguiente copia la borraría por interrumpida. Sin registro que
    leer (base perdida), se cierran como completadas la copia restaurada y su volcado;
  - desde la carga, un fallo deja el mantenimiento puesto y lo dice; antes, lo quita.
- **Una copia no tiene clave ajena a su destino**: guarda su ruta absoluta y el nombre del destino, y sobrevive a que
  el destino se borre.

## Invariantes

- `domain` no importa nada de fuera; los volcados y las carpetas entran por los puertos `DatabaseBackupTool` y
  `BackupStorage` (`domain/ports.py`), con fakes en `tests/fakes.py`.
- `LocalBackupStorage.prepare` rechaza una ruta relativa que salga de la carpeta del destino.
- Los textos de error de la pantalla salen de `_user_facing` en `entrypoints/backoffice.py`, en castellano.

## Pruebas

- `tests/backups/`: dominio y casos de uso, con fakes y carpetas temporales. `test_restore_command.py` sigue el orden
  de `app restore` con pasos falsos.
- `tests/db/test_backups.py`: repositorios. `tests/http/test_backup_destinations_backoffice.py` y
  `test_backup_copies_backoffice.py`: las pantallas.
- `tests/integration/test_database_engines.py`: volcado y carga con los programas reales de cada motor (`./run engines`).
- En desarrollo, `docker-compose.dev.yml` monta `./storage/backups` en `/backups` del worker.

## Pendiente

- Destinos remotos (decisión 38b), importación y exportación neutra (B-081).
