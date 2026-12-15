# MySQL, MariaDB y PostgreSQL

**Estado:** HECHO 2026-12-15, archivado
**Backlog:** B-096 · **Requisitos:** — · **Conduce:** SrSpooderman

| Fase | Se ocupa de | Necesita | Estado |
|---|---|---|---|
| A | Base común: migraciones, nombres, búsquedas y contador de vistos | — | `HECHA (2026-12-15)` |
| B | Candado de PostgreSQL y copias de seguridad de MariaDB y PostgreSQL | A | `HECHA (2026-12-15)` |
| C | `./run engines`: los tests en los tres motores, y las notas | B | `HECHA (2026-12-15)` |

## El encargo

«hecho vamos con la 96» y «vamos sin miedo» (2026-12-15).

*Respondido al escribir el plan* (2026-12-15):

- **¿Qué motores?** MariaDB y PostgreSQL, además de MySQL.
- **¿Cómo se comparan los nombres de usuario, categorías y tags en PostgreSQL?** Igual que en MySQL: «Ana», «ana» y «Aná» son
  el mismo nombre.
- **¿Y las búsquedas?** También igual: «cancion» encuentra «Canción». Con la extensión `unaccent` de PostgreSQL.
- **¿Qué versiones?** MariaDB 11.8 y PostgreSQL 17, las de Debian 13 (la base de la imagen).
- **¿Los programas de copias?** Todos en la imagen, que sigue siendo una sola.
- **¿Cómo se lanzan los tests de los motores?** Con un comando aparte; `./run check` no cambia.
- **¿Cómo se entrega?** Una rama y una MR, con un commit por fase.

## Contra qué corre

- Decisión «Motores de base de datos soportados» y la 11b y 38b de [decisions.md](../../notes/decisions.md).
- Una instancia de MySQL que ya existe no cambia: ni sus datos, ni sus respuestas, ni sus copias.
- El contrato HTTP no cambia.

## Lo que se encontró

- **Migraciones en PostgreSQL 17:** falla `d8f3a6b2c4e1`, que da `0` como valor por defecto a un booleano. Sin ese fallo se
  crean las 30 tablas.
- **PostgreSQL distingue mayúsculas y acentos** al comparar, y su `ILIKE` distingue acentos.
- **`video_views`** escribe con `INSERT … ON CONFLICT` de SQLite en todo lo que no sea MySQL o MariaDB.
- **El cliente de MariaDB de Debian sustituye al de MySQL** al instalarlo: hay que poner sus programas en una carpeta aparte.
- **`setting_changes.changed_at`** solo tiene microsegundos en MySQL, no en MariaDB.

## Fase A: base común y migraciones

- [x] `psycopg` en `requirements/base.txt`.
- [x] `d8f3a6b2c4e1` con booleanos portables (aprobado: en PostgreSQL no hay otra forma de pasarla).
- [x] Migración nueva `f1c7a3e9b2d6`: en PostgreSQL, `unaccent` y la colación `polaris_names` en los nombres únicos; en MariaDB,
  microsegundos en `setting_changes.changed_at`; en MySQL, nada.
- [x] Búsquedas por texto con una sola función (`app/shared/infrastructure/db/search.py`).
- [x] `video_views` con la sentencia de PostgreSQL.

## Fase B: candado y copias

- [x] `PostgresDistributedLock`, con el contrato de `tests/shared/lock_contract.py`.
- [x] `DatabaseBackupTool` para MariaDB (`mariadb-dump`) y PostgreSQL (`pg_dump`), elegidos por `DATABASE_URL`.
- [x] `app restore` rechaza, antes de tocar nada, un volcado de otro motor.
- [x] Los programas nuevos en el `Dockerfile`.

## Fase C: tests en los tres motores

- [x] `./run engines`: una base temporal por motor, los tests `db` y los de integración de motor, y borrarlas.
- [x] Arreglar las diferencias que salgan.
- [x] Notas, `README.md` y aviso para devops.

## Cómo se verá

`./run check`, `./run engines`, una copia y restauración reales en cada motor, y la API arrancada contra MariaDB y PostgreSQL
en contenedores temporales.

## Preguntas abiertas

Nada: respondidas arriba.

## Fuera de este plan

Pasar datos de un motor a otro (B-081), SQLite como base de producción y PostgreSQL 18.

## Cómo quedó

- `./run engines` pasa en MySQL 8.4, MariaDB 11.8 y PostgreSQL 17: los tests `db` y 11 de motor en cada uno.
- La aplicación entera (API, worker, NATS y FFmpeg) se probó en los tres, en contenedores temporales: subida y procesado de dos
  clips, 240 peticiones a la vez sobre el mismo clip sin errores, y copia y restauración con `app restore`.
- **MariaDB** daba «Record has changed since last read» al bloquear un clip que otra petición acababa de cambiar, porque desde
  la 11.6 enciende `innodb_snapshot_isolation`. La aplicación lo apaga en su conexión.
- La colación de los nombres se aplica también a los destinos de copias, que tienen nombre único.
- **Las migraciones hacia atrás** solo llegan al principio en PostgreSQL. En MySQL y MariaDB ya fallaban antes, y arreglarlo
  reescribe migraciones antiguas: hallazgo `2026-12-15-downgrade-mysql`. Se prueba bajar y subir la última.
- Otros hallazgos: `2026-12-15-avatar-64-kb` y `2026-12-15-porcentaje-database-url`.
