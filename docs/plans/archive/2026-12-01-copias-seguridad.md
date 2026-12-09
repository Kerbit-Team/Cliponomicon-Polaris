# Copias de seguridad

**Estado:** HECHO 2026-12-08, archivado
**Backlog:** B-080 · **Requisitos:** RF-08 · **Conduce:** SrSpooderman

| Fase | Se ocupa de | Necesita | Estado |
|---|---|---|---|
| A | Módulo `backups`: ajustes, destinos, volcado de la base, registro y tarea diaria | — | `HECHA (2026-12-01)` |
| B | «Sigo trabajando» del orquestador y copias de vídeos (cadenas, `manifest.json`, volcado emparejado) | A | `HECHA (2026-12-02)` |
| C | Lista de copias en el backoffice: comando para restaurar y borrado a mano | B | `HECHA (2026-12-08)` |
| D | `app restore` con modo mantenimiento | C | `HECHA (2026-12-08)` |

## El encargo

El usuario eligió «Copias de seguridad B-080» como siguiente tarea (2026-12-01). El alcance es B-080 con la decisión
38 ([decisions.md](../../notes/decisions.md)).

*Respondido al escribir el plan* (2026-12-01):

- **¿Dónde vive el código?** En un módulo nuevo, `app/modules/backups`. Lee los vídeos por el `public.py` de `media`.
- **¿Con qué programa se vuelca la base?** Con el `mysqldump` oficial de Oracle, desde su repositorio APT. Es un cambio
  del Dockerfile y se avisa a devops. MariaDB (B-096) tendrá su adaptador cuando llegue.
- **¿Cómo se respeta el máximo de copias de vídeos?** Por cadenas: una cadena es una copia completa más sus
  incrementales, hasta el máximo. Al llenarse, la siguiente copia es completa y empieza otra cadena; la anterior se
  borra cuando la nueva está terminada. Durante ese tiempo ocupa el doble.
- **¿Cómo se emparejan base y vídeos?** Cada copia de vídeos hace antes su propio volcado de la base y se empareja con
  él. Ese volcado va con su copia de vídeos: se borra con ella y no cuenta para el máximo de copias de la base.
- **¿Qué pasa con una copia que dura más que «Orquestación › Sin respuesta» (60 min)?** El paso avisa de que sigue
  vivo: el orquestador gana un «sigo trabajando» que reinicia el plazo. Lo podrán usar otros trabajos largos.
- **¿Quién la usa?** Solo el super admin: destinos, ajustes y lista de copias.
- **¿Se borran copias a mano?** Sí, desde la lista, con confirmación y auditado. De vídeos, solo una cadena entera o
  su última incremental, para no dejar ninguna copia sin poder restaurar.
- **¿Cómo se comprueba un destino?** Lo comprueba el worker, que es quien tiene la carpeta montada: al guardar un
  destino, el backoffice manda una orden y el worker prueba a escribir; la lista muestra el resultado.
- **¿De dónde sale el nombre de la instancia?** De un ajuste nuevo, «Nombre de la instancia», en la sección «Copias
  de seguridad». Es la carpeta de la instancia dentro de cada destino y el texto de confirmación de `app restore`.
- **¿Dónde se elige el destino de cada tipo?** En la pantalla «Destinos»: cada destino lleva «Para la base» y «Para
  vídeos», y marcar uno lo quita del anterior. La frecuencia se cambia en «Tareas programadas» (decisión 21) y el
  máximo de copias en los ajustes «Copias de seguridad».

*Respondido al abrir la fase A* (2026-12-01):

- **¿Qué versión del cliente se instala?** La regla de los 14 días deja fuera la `8.4.13.1` (publicada el
  2026-11-20), y el índice firmado del repositorio de Oracle solo ofrece su última versión. Se instala la `8.4.13`
  (2026-10-15) con sus cuatro `.deb` descargados del repositorio y fijados por URL y checksum, como el jar de Mateu.
- **¿Qué pasa con la fila de una copia fallida?** Se guardan las últimas N copias completas; las fallidas más antiguas
  que la más antigua guardada se borran con ellas. Las recientes siguen en la lista para ver el error.
- **¿Qué nombre de instancia trae por defecto?** `polaris`. Solo minúsculas, números y guiones.

*Respondido al abrir la fase B* (2026-12-02):

- **¿Qué pasa con la cadena de vídeos del destino antiguo al cambiar de destino?** Se borra, igual que al llenarse:
  cuando la nueva copia completa termina bien. Solo hay una cadena a la vez.

*Respondido al abrir la fase C* (2026-12-08):

- **¿Cómo nombra la copia el comando para restaurar?** Por su ruta: `app restore "<ruta>"`, que funciona aunque la base
  se haya perdido. Se ejecuta en el contenedor del worker, que es quien ve la carpeta.
- **¿Cómo se ve el volcado que va con una copia de vídeos?** Una sola fila por copia de vídeos, con una columna que dice
  cómo salió su volcado. Ese volcado no aparece como copia suelta: se restaura y se borra con ella.
- **¿Qué pasa al seleccionar la copia completa de una cadena con incrementales?** Se borra toda la cadena. Una
  incremental del medio da error: solo se borra la última.
- **¿Qué se ve mientras el worker borra?** La fila pasa a «Borrando» y desaparece cuando el worker termina. Si falla,
  queda con el error y se puede volver a borrar. Una copia fallida no tiene ficheros: su fila se borra en el momento.

*Respondido al abrir la fase D* (2026-12-08):

- **¿Dónde vive la marca de mantenimiento?** En una clave de NATS, que ven la API y el worker y no depende de la base.
  Si NATS no responde, se cuenta como que no hay mantenimiento. Se pone y se quita a mano con `app maintenance`, y
  `app restore` lo hace solo.
- **¿Qué responde la API en mantenimiento?** 503 con `{"detail": "En mantenimiento"}` y `Retry-After` en todas las
  rutas, también `/backoffice`. Solo `/health` y `/version` siguen respondiendo, para que Docker no reinicie la API. Se
  avisa al frontend en `release-v2.md`.
- **¿Qué hace `app restore` con los trabajos que están corriendo?** Activa el mantenimiento, para que no empiece nada
  nuevo, y espera a que terminen los que están en marcha, mostrando cuáles. Ctrl+C cancela y sale del mantenimiento.
- **¿Qué pasa con los flujos a medias que trae la copia?** Siguen solos: el orquestador reintenta su paso como
  cualquier otro sin respuesta. Las órdenes que había en NATS antes de restaurar se descartan.
- **¿Acepta el id de la copia?** No, solo la ruta: es la que enseña la pantalla y sirve sin la base. Se anota en la
  decisión 38c.
- **¿Hace una copia del estado actual antes?** Solo de la base: vuelca la base actual como una copia más de la base
  antes de cargar la otra. Los vídeos no se copian (puede tardar horas); el comando avisa antes de pedir confirmación.
- **¿Se descartan también los eventos sin leer?** Sí: se vacían las colas JOBS y EVENTS de NATS, porque describen
  datos que la restauración ha borrado.
- **¿Y si no hay destino para la base?** Avisa en el resumen, antes de pedir el nombre de la instancia, y sigue sin
  copia previa.
- **¿Qué registro de copias queda tras restaurar?** El de antes de restaurar: destinos y copias se leen antes de cargar
  la base y se vuelven a poner después, porque la restauración no cambia lo que hay en los destinos. Si no se puede
  leer (base perdida), queda el de la copia, con la copia restaurada y su volcado cerrados como completados. Sin
  esto, la copia restaurada vuelve como `running` y la siguiente copia la borraría por interrumpida.

## Contra qué corre

- **Decisión 38** (a, b y c): un tipo por tarea programada, con valores por defecto diaria y 14 copias (base) y
  semanal y 4 copias (vídeos); volcado nativo comprimido detrás de `DatabaseBackupTool`; vídeos como ficheros normales
  con `manifest.json`; registro en MySQL con tipo, fecha, destino, ruta, tamaño, checksum, estado y pareja; destinos
  remotos más adelante; restauración solo por comando.
- **Decisión 21**: cada tarea programada se declara en código y su frecuencia se cambia en «Tareas programadas».
- **Decisión 32**: los secretos de los ajustes están cifrados en la base, así que el volcado los lleva cifrados. Perder
  `ENCRYPTION_KEY` obliga a reescribirlos: se documenta que hay que guardarla junto a las copias.
- **Arquitectura**: hexagonal por módulo; una dependencia externa nueva (el programa de volcado, el sistema de
  ficheros del destino) entra por un puerto con su fake; desde fuera solo `public.py`.
- **Contrato con el frontend**: ninguno. Todo es backoffice y worker.

## Lo que se encontró

- **La imagen no tiene `mysqldump` ni `mariadb-dump`** (comprobado en el contenedor del worker). La API y el worker
  usan la misma imagen (`python:3.12-slim`).
- **El orquestador no sabe si un paso sigue vivo**: en `engine.tick`, un paso enviado hace más de
  `step_timeout_minutes` (60 por defecto) se da por fallido y se reintenta, aunque siga corriendo.
- **`DistributedLock`** existe con adaptador de MySQL (`app/shared/domain/locks.py`): sirve para que no corran dos
  copias del mismo tipo a la vez.
- **Tareas programadas**: `ScheduleDefinition(name, title, flow, cron)` en `orchestration/flows/__init__.py`
  `SCHEDULES`; el flujo lleva el paso con la orden del módulo.
- **Los vídeos** viven en `video_storage_path` (`/app/storage/videos`), gestionados por `media`
  (`LocalVideoStorage`). En el compose de desarrollo, la API y el worker montan `./storage/videos`.
- **La instancia no tiene nombre configurable.**

## Fase A: módulo, destinos y copia de la base

Rama `backups/fase-a`. El plan entra en la misma MR.

- [ ] Módulo `app/modules/backups` con sus capas, `public.py`, `AGENTS.md` y contrato en `.importlinter`.
- [ ] Ajustes `BackupSettings` («Copias de seguridad»): nombre de la instancia, máximo de copias de la base (14) y
  máximo de copias de vídeos (4).
- [ ] Destinos: tabla con nombre, carpeta, «Para la base», «Para vídeos» y el resultado de la última comprobación.
  Pantalla «Destinos» (grupo Operación, solo super admin) para crear, editar y borrar, con la orden
  `jobs.backups.destination.check`: el worker prueba a escribir en la carpeta y guarda el resultado.
- [ ] Registro de copias: tabla con tipo, inicio y fin, destino, ruta, tamaño, checksum (SHA-256), estado
  (`running` → `completed` | `failed`), error y pareja. Migración con `downgrade`.
- [ ] Puerto `DatabaseBackupTool` con el adaptador de MySQL (`mysqldump --single-transaction` comprimido en
  `.sql.gz`, con la contraseña por fichero de opciones temporal, nunca en la línea de órdenes) y su fake.
  Dockerfile: cliente MySQL de Oracle 8.4.13 (ver arriba). Sin `--routines` ni `--events`: la app no los crea y así
  el usuario de la base necesita menos permisos.
- [ ] Caso de uso de la copia de la base, con candado: escribe en
  `<carpeta del destino>/<nombre de la instancia>/database/<fecha>.sql.gz`, registra la copia y borra las que pasan
  del máximo (fichero y fila). Sin destino para la base, falla con un error claro.
- [ ] Orden `jobs.backups.database.run`, flujo `backups.database` y tarea programada diaria.
- [ ] Tests: dominio y casos de uso con fakes, repositorios en `db`, pantalla con `MateuTest` y el adaptador de
  MySQL contra el `mysql` del stack (marcador `integration`).
- [ ] Notas: `events.md`, `architecture.md` (módulo nuevo), `release-v2.md` (devops: el paquete nuevo y montar las
  carpetas de destino en el worker; changelog) y la tabla «Ajustes disponibles» del `README.md`.

## Fase B: copias de vídeos

Rama `backups/fase-b`. Diseño propuesto al abrirla (2026-12-02):

- **«Sigo trabajando»:** mientras un trabajo corre, el ejecutor emite `worker.job.running` cada tercio de
  «Orquestación › Sin respuesta» (`app.bootstrap` le pasa ese plazo; sin ajuste nuevo). El orquestador guarda en el
  paso cuándo lo oyó (`alive_at`, columna nueva) y el plazo cuenta desde ahí. Si el worker muere, deja de avisar y el
  plazo actúa como antes. Un trabajo colgado pero vivo seguiría avisando: se acepta.
- **Qué se copia:** `originals`, `variants` y `thumbnails` del almacenamiento de vídeos, que da `media` por su
  `public.py`; no las carpetas temporales (`processing_tmp`, `thumbnail_tmp`, `thumbnail_uploads`).
- **En el destino:** `<carpeta>/<instancia>/videos/<cadena>/<copia>/` con `files/` (misma estructura),
  `database.sql.gz` (el volcado emparejado, hecho antes de copiar) y `manifest.json` (ficheros con tamaño, fecha y
  SHA-256; en las incrementales, también los borrados).
- **Incremental:** compara con el estado de la cadena según sus manifests; un fichero con el mismo tamaño y fecha no se
  vuelve a leer.
- **Cadena:** columna nueva `chain_id` en `backup_copies`. Candado `backups.videos`. Tarea semanal, domingo 04:30.

- [x] «Sigo trabajando»: un trabajo largo avisa al orquestador mientras corre y el plazo de «Sin respuesta» empieza de
  nuevo. Tests del motor.
- [x] Copia de vídeos: completa o incremental según la cadena; los ficheros se copian tal cual, con la misma
  estructura de carpetas; `manifest.json` con ficheros, checksums y, en las incrementales, los borrados.
- [x] Antes de copiar, un volcado de la base emparejado con la copia de vídeos.
- [x] Al cambiar de destino, o al llenarse la cadena, la copia es completa; la cadena anterior se borra cuando la nueva
  está terminada.
- [x] Orden, flujo y tarea programada semanal. Tests con un almacenamiento falso y en `db`.

## Fase C: lista de copias

- [x] Pantalla «Copias de seguridad» (solo super admin): cada copia con su tipo, fecha, destino, tamaño, estado y pareja,
  y el comando exacto para restaurarla.
- [x] «Borrar», con confirmación y auditado; de vídeos, solo una cadena entera o su última incremental.
- [x] Prueba en el navegador con el stack de desarrollo.

## Fase D: restaurar

- [x] `app restore "<ruta>"` (solo por ruta, leyendo el `manifest.json`): modo mantenimiento, checksums antes de
  tocar nada, base, vídeos (completa más incrementales en orden), migraciones y salida de mantenimiento. Pide escribir
  el nombre de la instancia.
- [x] Modo mantenimiento: la API responde «en mantenimiento» y los workers no cogen trabajos.
- [x] Prueba en el stack de desarrollo.

## Cómo se verá

- **Fase A:** en el stack de desarrollo, con una carpeta de destino montada en el worker: se crea el destino en
  «Destinos» (y se ve «Comprobado»), se lanza la tarea desde «Tareas programadas», y se ven el `.sql.gz` en la carpeta,
  su fila en el registro y el flujo terminado en «Flujos». Con el máximo a 2 y tres copias, la más antigua desaparece.
  El volcado se descomprime y se carga en una base aparte para comprobar que sirve.
- **Fase B:** dos copias seguidas de un `storage` de prueba: la primera completa y la segunda con solo lo nuevo y lo
  borrado; los checksums del `manifest.json` coinciden.
- **Fase C:** la lista en el navegador, el comando de cada copia y un borrado.
- **Fase D:** restaurar una copia en el stack de desarrollo y comprobar los datos y los vídeos.

## Fuera de este plan

- Destinos remotos (S3, SFTP): más adelante (decisión 38b).
- Restaurar desde el backoffice: solo por comando (decisión 38c).
- El adaptador de MariaDB y el de PostgreSQL: B-096.
- La importación y exportación neutra: B-081.

## Cómo quedó

**Fase A (2026-12-01).** Construida como dice su lista, con estos detalles:

- La pantalla se llama «Destinos de copias» en el menú (grupo Operación), para que no se confunda con otros destinos.
- El volcado fallido o sin carpeta queda como copia `failed` con su error y hace fallar el paso del flujo, que se
  reintenta como cualquier otro. Sin destino para la base, el paso falla con `NoDestinationError` y no se registra copia.
- En el compose de desarrollo, el worker monta `./storage/backups` en `/backups` (ignorado por git).
- Verificado: `./run check` en verde; el test de integración, con `mysqldump` 8.4.13 dentro del worker contra el MySQL
  del stack (la imagen no trae pytest: se llamaron las dos funciones del test a mano). En el navegador: alta del
  destino `/backups` y comprobación del worker («Comprobado …»); ajustes en «Copias de seguridad»; máximo a 2 y tres
  copias: quedan dos ficheros y dos filas `completed` con su SHA-256, que coincide con el fichero; la última copia se
  cargó en una base aparte con las mismas 32 tablas, recuentos y versión de Alembic. Datos de prueba borrados.
- «Lanzar ahora» de «Tareas programadas» no se puede pulsar en el navegador (la tabla no tiene casillas). Es un fallo
  previo: hallazgo `docs/notes/findings/2026-12-01-tareas-programadas-sin-seleccion.md`. Las copias de la prueba se
  lanzaron con el mismo caso de uso (`manage_tasks.run_now`).

**Fase B (2026-12-02).** Construida como dice su diseño, con estos detalles:

- «Sigo trabajando» es genérico: cualquier trabajo que pase de un tercio de «Sin respuesta» avisa con
  `worker.job.running`. El aviso de una orden vieja (ya respondida o adelantada por un reintento) se ignora.
- Un fichero que desaparece entre el listado y su copia (un clip borrado mientras tanto) se deja fuera de esa copia en
  vez de hacerla fallar. Solo se borra una carpeta con la forma `…/videos/<cadena>/<copia>`, para que una ruta mal
  guardada nunca vacíe un destino.
- Si un manifest de la cadena no se puede leer, la copia es completa y empieza otra cadena.
- Verificado: `./run check` en verde; migraciones con `downgrade` probado y `alembic check` sin diferencias. En el stack,
  por el flujo y el worker: destino «Para vídeos» en `/backups`, copia completa (8 ficheros) y, tras añadir y borrar un
  fichero de prueba, una incremental con solo el nuevo y el borrado anotado, en la misma cadena; todos los SHA-256 de
  los manifests coinciden con los ficheros y las filas se apuntan entre sí. El «sigo trabajando» se probó con tests del
  motor y del ejecutor, no en el stack: no hay ahí un trabajo que dure 20 minutos. Datos de prueba borrados.

**Fase C (2026-12-08).** Construida como dicen su lista y las respuestas, con estos detalles:

- El estado nuevo `deleting` cabe en la columna `status`: no hace falta migración.
- El borrado de los ficheros va al worker por el flujo `backups.copies.delete`, con el candado del tipo de copia: si
  se está haciendo una, el paso falla y se reintenta. Las copias de vídeos se borran de la más nueva a la más antigua,
  para que un fallo a medias no deje una incremental sin su base.
- Una carpeta que ya no está cuenta como borrada solo si está la carpeta de su tipo (`…/videos`, `…/database`): si no,
  el destino no está montado y la fila se queda con el error «¿está montado el destino en el worker?».
- Mateu no deja ocultar la columna «Id» en un listado cuyas filas no se abren, no pinta `@subtitle` y no deja cambiar
  el texto de confirmación del borrado (hallazgo `2026-12-08-mateu-listing-id-column`). La columna «Id» se queda; la
  ayuda va en «Para restaurar (en el worker)» y en el error al intentar borrar una incremental del medio.
- Verificado: `./run check` en verde. En el navegador, con un destino en `/backups`, dos copias de la base y una cadena
  de vídeos de tres: la incremental del medio da el error; la última pasa a «Borrando» y desaparece con su carpeta;
  la completa se lleva la cadena entera (carpeta incluida); una copia de la base se borra con su fichero; una copia en
  un disco sin montar se queda con el error. Cuatro flujos `backups.copies.delete` completados y cinco entradas de
  auditoría. Datos de prueba borrados.

**Fase D (2026-12-08).** Construida como dicen su lista y las respuestas, con estos detalles:

- La marca vive en el bucket `maintenance` de JetStream (clave `state`, con la hora y el motivo); `app maintenance
  on|off|status` la maneja a mano. La API y cada proceso del worker la leen cada 2 s en segundo plano
  (`MaintenanceWatch`), y la primera vez en el momento, así que una petición nunca espera a NATS.
- En mantenimiento se paran el ejecutor de trabajos, el orquestador (sin soltar su candado), el relay y el escalado y
  el latido del supervisor, que también escriben en la base. El 503 va dentro de CORS, para que el navegador pueda
  leerlo.
- `app restore` espera 10 s tras activar el mantenimiento, para que todos los workers lo vean, y luego hasta que la cola
  JOBS no tiene trabajos sin confirmar. Mientras, enseña los pasos con la orden enviada.
- La copia previa de la base (`BackupDatabase.execute(prune=False)`) no borra copias viejas: podría llevarse la que se
  restaura. La carga borra antes todas las tablas y vistas, para que una tabla de una migración posterior no haga fallar
  las migraciones.
- Durante el mantenimiento el supervisor no anota su latido, así que «Estado» da los workers por caídos hasta que
  termina.
- La restauración deja vacías las carpetas de los clips que borra (`originals/<clip>/`): no se borran carpetas.
- Los mensajes de `app restore` y `app maintenance` van en castellano, como los errores de `backups` que enseñan; las
  demás órdenes de `app` siguen en inglés.
- Verificado: `./run check` en verde; tests de integración contra NATS (contrato con `purge` y la marca en un bucket
  propio) y `mysqldump` en el worker. El test de integración de la carga necesita crear una base de prueba, y el usuario
  de la aplicación no puede: no se ejecutó. La carga real se probó en el stack. Allí, con un destino en `/backups`:
  `app maintenance on` da 503 en `/videos` y `/backoffice` con `Retry-After`, y `/health` y `/version` siguen
  respondiendo. Copia de vídeos, una entrada de auditoría y un fichero de vídeo de prueba después; `app restore`
  respondió 503 durante la restauración, guardó la copia previa, cargó la base (la entrada de prueba desapareció),
  borró el fichero de prueba, migró y volvió a abrir. El registro de copias quedó como antes (tres copias completadas)
  y una copia de vídeos posterior no tocó la restaurada. El flujo `backups.database` lanzado después terminó, así que
  los workers volvieron a coger trabajos. También se restauró una copia de la base sola y se probó un nombre de
  instancia equivocado. Datos de prueba borrados.

## Al terminar

La MR de la fase D pasa las conclusiones al `AGENTS.md` de `backups`, mueve este fichero a `docs/plans/archive/` y
deja el estado en `HECHO`.
