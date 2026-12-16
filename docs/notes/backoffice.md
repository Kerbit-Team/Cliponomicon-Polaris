# Backoffice: diseño

El diseño del backoffice (pantallas, vistas, navegación y contrato de metadatos) se piensa aparte de la lógica del backend.

- [decisions.md](decisions.md) decide **qué datos y qué acciones** expone el backend para operar y configurar el sistema.
- Este documento decide **cómo se presentan** en el backoffice.

Estado: **base hecha (paso 1.2, 2026-11-25)**. Hay login, identidad, menú y una primera vista («Estado de la instancia»).
Las pantallas de lo que ya existe se hacen entre el 1.3 y el 1.10.

## Cómo está hecho

- Mateu (`mateu-ui==3.0.25` en `requirements/base.txt`) lo sirve **la propia API**, bajo `/backoffice`. Es una interfaz más
  del backend, como las rutas HTTP y el comando `app`: sus pantallas llaman a los mismos casos de uso.
- El renderizador web (`io.mateu:mateu-primer`, 0,6 MB, desde el 2026-11-30; antes `mateu-vaadin`) lo descarga el
  `Dockerfile` con checksum y lo indica `MATEU_UI`. Primer lo lleva todo dentro: no carga nada de fuera (Redwood se
  descartó porque carga sus ficheros de la web de Oracle).
  Sin `MATEU_UI` solo responde la API de Mateu (`POST /backoffice/mateu/v3/sync/...`), que es lo que usan los tests.
- **Dónde va cada cosa:**
  - cada módulo pone sus pantallas en `app/modules/<módulo>/entrypoints/backoffice.py`, junto a sus rutas y su `cli.py`;
  - `app/bootstrap/backoffice/` solo monta las piezas: el menú (`shell.py`, `@app` + `@menu_item`) y `mount.py`
    (`add_mateu`, middleware de identidad, router de login). Una pantalla nueva se añade a `shell.py`, en su grupo del menú, y su módulo a `mount.py`;
    las de configuración se generan solas (ver abajo).
- **Marca y menú (B-138):**
  - título `APP_NAME` («Cliponomicon Polaris»), color `#18181B` (`ACCENT_COLOR` en `shell.py`) e interruptor de modo
    claro/oscuro en la cabecera;
  - cabecera con el logo, el título y el interruptor, y el menú por grupos a la izquierda (`AppVariant.HAMBURGER_MENU`),
    con «Estado» arriba y los grupos Contenido, Usuarios, Operación y Configuración;
  - el color: con Primer (2026-11-30), `accent_color` marca en modo claro la entrada seleccionada del menú y algunos
    bordes; los enlaces y el botón principal siguen los colores de Primer, y en modo oscuro no cambia nada. Primer no
    aplica el `style` del marco, así que se quitó el rodeo de color que se usaba con Vaadin;
  - logo y favicon: el logo negro sobre una ficha blanca, que se ve en los dos modos, y el ojo del logo como favicon.
    Están en `app/bootstrap/backoffice/static/` y se sirven en `/backoffice/brand/`, sin sesión, para que el login los
    muestre. `mount.py` los pone con `@logo` y `@favicon` de Mateu;
  - el login usa el mismo logo, color y fuentes, y sigue el modo oscuro del sistema.
- **Login** (`accounts/entrypoints/backoffice_auth.py`):

```mermaid
sequenceDiagram
    autonumber
    participant B as Navegador
    participant M as Mateu (/backoffice)
    participant L as /backoffice/login
    participant MW as Middleware de identidad
    B->>M: GET /backoffice/status
    M-->>B: página; sin sesión, el renderizador redirige
    B->>L: GET /backoffice/login?continue=...
    B->>L: POST usuario, contraseña y «Recuérdame»
    L->>L: LoginUser abre una sesión backoffice; solo admin y super_admin
    L-->>B: 303 a continue + cookie httpOnly backoffice_session (token de la sesión)
    B->>M: POST /backoffice/mateu/v3/sync/status (con la cookie)
    MW->>MW: sesión abierta → usuario activo → request.state.mateu_identity (rol)
    M->>M: @eyes_only(roles) decide 200 o 403
    MW-->>B: 401 en vez de 403 si no hay sesión: el cliente vuelve al login
```

  - Cookie `httpOnly`, `SameSite=Strict`, `Path=/backoffice`, `Secure` si la petición llega por HTTPS.
  - Guarda el token de una sesión `backoffice` de `auth_sessions` (1.9c), comprobada en cada petición: cerrarla desde
    «Sesiones» o la API tiene efecto al momento. Duraciones de Configuración › Sesión: sin «Recuérdame», 12 h desde el
    login y cookie de sesión del navegador; con él, 30 días desde el último uso (se escribe como mucho una vez por
    minuto), con tope de 90.
  - `continue` solo acepta rutas de `/backoffice` del mismo host (evita redirecciones abiertas).
  - Cerrar sesión: `/backoffice/logout`, que también cierra la sesión en la tabla.
  - `GET /backoffice/login` con una sesión válida de `admin` o `super_admin` manda a `continue` sin enseñar el formulario. El
    cliente de Mateu no ve la cookie y vuelve al login cuando no fue él quien lo abrió (al entrar tras «Cerrar sesión»).
- **Permisos:** cada vista lleva `@eyes_only(roles=...)`; con otro rol, Mateu responde 403 y la oculta del menú. Sin sesión, el
  middleware cambia ese 403 por un 401, que es lo que lleva al cliente al login.
  Las acciones no declaradas (`@button`, `@toolbar`, `@action`) también dan 403.
- **Datos:** Mateu crea la vista en cada petición, así que se carga en `__init__`. Fuera de `Depends`, la sesión de base de datos
  la abre `open_accounts_services` (`accounts/wiring.py`). Los tests sustituyen esa función.
- **Detalles de Mateu a tener en cuenta:** en [docs/rules/backoffice.md](../rules/backoffice.md).
- **Configuración** (paso 1.3a, módulo `settings`): las pantallas no se escriben a mano. Por cada sección registrada,
  `build_section_views` crea dos vistas con `type()`: el formulario (`settings/<key>`, botones «Guardar» e «Historial») y el
  historial (`settings/<key>/history`, solo lectura, botones «Restaurar» y «Volver»). `shell.py` (`build_shell`) añade una
  entrada por sección en el grupo de menú «Configuración». Solo `super_admin`. La identidad lleva el claim `sub` (id del
  usuario) para apuntar el autor de cada cambio. Detalle en [settings](../../app/modules/settings/AGENTS.md).
- **Usuarios** (paso 1.3c-1, `accounts/entrypoints/backoffice.py`, ruta `users`): listado de Mateu con capacidades
  (`Listing` + `Searchable`, `Filterable`, `Navigable`, `Editable`, `Creatable`, `Deletable`). Lo ven `admin` y `super_admin`;
  cada uno solo ve su cuenta y las de rango inferior.
  - Listado: usuario, nombre, rol, origen (local u OIDC), activo y último acceso; búsqueda por usuario o nombre; filtros por rol,
    origen y activo.
  - Detalle de solo lectura y edición de usuario, nombre, bio, rol y activo. La contraseña se pone desde la edición («Nueva
    contraseña»; para la propia también «Tu contraseña actual»), no con una acción aparte.
  - Alta con usuario, contraseña y rol (solo los roles que el admin puede dar) y borrado con confirmación.
  - Cada acción llama a los casos de uso de cuentas; quién actúa se lee de nuevo de la base en cada llamada (claim `sub`), así
    que un cambio de rol o una desactivación se aplica al momento. Los errores de las reglas salen como aviso en castellano.
- **Vídeos** (1.3c-2, `videos/entrypoints/backoffice.py`, ruta `videos`): listado paginado en la base, detalle con variantes
  y, sin botones, las reglas de acceso del clip; «Reprocesar» y «Delete» sobre filas marcadas, solo `super_admin`. La lista se
  ordena al pulsar el título de una columna (`SORT_FIELDS`), salvo «Dueño» y «Estado». «Tamaño», y en el detalle «Espacio
  ocupado», es lo que ocupan sus ficheros (B-077); «—» es que falta medirlo.
- **Reglas de acceso** (B-068, `access/entrypoints/backoffice.py`, ruta `access-rules`): admins. Todas las reglas de la
  ACL, de instancia, categoría, tag y clip, con filtro por alcance y búsqueda por usuario o nombre. Alta con el usuario
  por su nombre, la categoría o etiqueta por su nombre y el vídeo por su id; borrado de filas marcadas. Se gestionan
  aquí y no en el detalle de «Vídeos» porque Mateu no ejecuta botones en ese detalle (hallazgo
  `2026-11-28-mateu-boton-detalle`).
- **Enlaces temporales** (B-069, `access/entrypoints/backoffice.py`, ruta `temporary-links`): admins. Todos los enlaces,
  el más nuevo primero, con vídeo, creador, principio del código, para quién, acciones, estado (activo, caducado,
  revocado), caducidad y usos. Filtro por estado y búsqueda por vídeo o creador. «Revocar» (con confirmación) marca los
  enlaces elegidos; no los borra. La tarea nocturna `access.links.purge` borra los caducados o revocados hace más de
  los días de Configuración › Acceso.
- **Comentarios** (B-071, `interactions/entrypoints/backoffice.py`, ruta `comments`): admins. Todos los comentarios,
  el más nuevo primero, con vídeo, autor, texto (cortado a 200 caracteres), estado (visible, editado, eliminado),
  fecha y quién lo eliminó. El admin ve también el texto de los eliminados, para moderar. Filtro por estado y búsqueda
  por vídeo, autor o texto. «Borrar» (con confirmación) es un borrado lógico y queda en la auditoría
  (`interactions.comment.delete`).
- **Auditoría** (1.3c-4, `app/shared/entrypoints/audit_backoffice.py`, ruta `audit`): solo lectura, paginada, búsqueda por
  usuario o id, filtros por acción, tipo y resultado; el detalle muestra los metadatos (antes y después de un cambio).
- **Sesiones** (1.9c, `accounts/entrypoints/backoffice.py`, ruta `sessions`): sesiones de la API y del backoffice, las
  propias y las de rangos inferiores. Búsqueda por usuario, filtro abiertas o cerradas (abiertas por defecto) y
  «Cerrar» en la barra para las seleccionadas (auditado si no es tuya). El estado de una cerrada dice su motivo.
  En **Usuarios**, «Cerrar sesiones» cierra todas las de los usuarios seleccionados. Va en la barra del listado y no
  en el detalle: Mateu no ejecuta un `view_toolbar_button` en el detalle de un `Listing` (hallazgo
  `2026-11-28-mateu-boton-detalle`).
- **Fusionar cuentas** (B-082, `accounts/entrypoints/backoffice.py`, ruta `users-merge`), solo `super_admin`:
  - se eligen la cuenta local, la SSO y cuál se queda;
  - «Comparar» muestra el valor de cada campo en las dos y avisa de los choques de reglas de acceso y de si se
    cierra la propia sesión;
  - «Fusionar» pide confirmación.

  Es una pantalla propia y no una acción del detalle de «Usuarios» por lo mismo que «Cerrar sesiones».
- **Flujos**, **Flujos muertos** y **Tareas programadas** (1.6d, `orchestration/entrypoints/backoffice.py`, rutas `flows`,
  `dead-flows` y `scheduled-tasks`). Las ven `admin` y `super_admin`; actuar es solo de `super_admin` y queda auditado:
  - Flujos: listado paginado en la base, filtros por estado y tipo, detalle con todos los pasos; «Cancelar» sobre filas
    marcadas (solo los que están en curso).
  - Flujos muertos: paso y último error; «Reintentar» (el paso muerto vuelve a empezar con todos sus intentos) y
    «Descartar».
  - Tareas programadas: cuándo se ejecutan (en palabras y con la zona horaria), qué hacer si se pierde la hora, próxima y
    última ejecución y su resultado; «Lanzar ahora» y edición en un panel con opciones sencillas («cada día a las…»,
    «cada N horas»), sin escribir cron.
  - Las fechas se muestran en la zona horaria de Orquestación.
- **Estado** (portada, 1.3c-4, `app/bootstrap/backoffice/status.py`, ruta `status`): panel de solo lectura que junta cifras de
  `accounts`, `videos` y `media`. Vive en `bootstrap` porque esos módulos no se conocen entre sí. Desde el 1.6d, también
  flujos en curso y muertos, mensajes sin publicar del outbox y trabajos pendientes en `JOBS` («NATS no responde» si no contesta).
  Desde el 1.7c, la sección «Workers»: una fila por supervisor de `worker_nodes`, con estado Activo, Parado o Caído.
  Desde B-138 (2026-11-30) es un `Dashboard` de Mateu: una banda de tarjetas (`MetricCard`, `build_cards`) y debajo los
  paneles Workers, Últimos clips fallidos e Instancia, a lo ancho; las columnas las elige el renderizador. Las cifras
  que indican un problema llevan «▼ Revisar» en rojo (`trend=down`, porque Primer no aplica el `style`): fallidos o
  flujos muertos por encima de cero, NATS sin responder, un worker caído o ninguno, y ningún super admin. Cada tarjeta
  con pantalla propia lleva a ella (`CARD_ROUTES`); «Workers activos» no enlaza, porque su tabla está debajo (B-134); «Fallidos» abre «Vídeos» con `?status=FAILED`, porque el listado lee sus
  filtros de la URL. «Espacio ocupado» (B-077) suma los clips y dice cuánto queda en su disco y cuántos faltan por medir.
- Pantallas de todos los módulos obtienen quién actúa con `backoffice_actor()` (`app/shared/entrypoints/backoffice.py`).

## Ya decidido

- El router `admin` actual desaparece.
- El backoffice pasa a ser una SPA genérica *metadata-driven*: el backend describe vistas, formularios y acciones como
  metadatos, y la SPA los pinta.
- **Framework: [Mateu](https://github.com/miguelperezcolom/mateu)**, en lugar de React.
  - Lo construye el equipo de backend.
  - Mateu define la interfaz como un modelo, en YAML o en código (Java, C# o Python), y la interfaz se deriva de él.
  - Tiene un contrato JSON documentado entre el backend y el renderizador, la *wire specification* (`POST {baseUrl}/mateu/v3/…`).
  - Ofrece un servidor para Python/FastAPI, que encaja con nuestro backend.
  - A tener en cuenta (revisado el 2026-11-25 con la 3.0.6):
    - el servidor de Python está «soportado con huecos documentados» (https://mateu.io/reference/parity/); los huecos son de pantallas avanzadas;
    - varias APIs de la 3.0 están marcadas como experimentales;
    - está pensado sobre todo para backoffices y aplicaciones CRUD. Las pantallas muy visuales necesitan componentes propios.
  - El equipo usa las skills del plugin `mateu@mateu` (sobre todo `mateu-python`).
  - Licencia Apache-2.0.
- **Alcance:** el backoffice es solo para administración. No es la web pública de usuarios, que sigue siendo el frontend del otro equipo.
  - Además de las funciones de administración, incluye las funciones comunes (ver clips, subir, comentar, reaccionar…).
  - Así un admin puede usar y comprobar todo sin depender del diseño del frontend.
  - Esas pantallas comunes son funcionales, no de diseño cuidado.
- ~~Primero, una prueba de concepto~~: hecha en el 1.2; Mateu funciona servido por la propia API (ver «Cómo está hecho»).
- El backoffice es la fuente para editar la configuración interna (ver [decisions.md](decisions.md) › Configuración orientada al
  backoffice).

## Fases

Encajan en el plan general ([plan de fases](../plans/2026-11-24-fases-v2.md)).

1. **Fase 0:** nada de Mateu. El diseño de este documento puede avanzar en paralelo, sin código.
2. **Inicio de la fase 1 (paso 1.2):** ✅ prueba de concepto y base: login, identidad, menú, convención por módulo y la vista «Estado de la instancia».
3. **Fase 1, paso 1.3:** ✅ (1.3a) la primera pantalla real, la configuración, a partir de las secciones Pydantic de cada módulo. En el 1.3b crecen sus secciones.
4. **Fase 1, con el orquestador (1.6–1.8):** la vista de control. ✅ Flujos, muertos, tareas programadas y cifras en «Estado» (1.6d).
5. **Paso 1.3c (B-117):** pantallas de lo que ya existe. ✅ Usuarios (1.3c-1), Cola y Eventos del worker (1.3c-3; retiradas en el 1.8b y con B-134) y Vídeos (1.3c-2, ruta `videos`, `videos/entrypoints/backoffice.py`; acciones de barra con `@list_toolbar_button`, porque los botones propios no salen en el detalle `Navigable`; ver B-121); siguen cola y worker, auditoría y panel.
6. **Final de la fase 1 (1.10):** cuando el nuevo cubra usuarios, cola y configuración, se retira el router `admin`. El backoffice viejo (`backoffice/`, en React) se borró antes, el 2026-11-25, por decisión del usuario.
7. **Fase 2:** cada funcionalidad trae sus vistas de administración y su versión funcional de las pantallas comunes (reglas de acceso, backups, fusión de cuentas, comentarios…).

## Cosas a decidir

1. **Contrato de metadatos.** El formato lo da Mateu (modelo UIDL y *wire specification*). Decidido en el 1.2:
   - las vistas son clases Python de Mateu (`@ui`, `Crud[T]`, `@eyes_only`) en `entrypoints/backoffice.py` de cada módulo,
     no en `public.py`: son una interfaz del módulo, como sus rutas;
   - permisos por rol con `@eyes_only`, con la identidad que pone el middleware;
   - versionado: el de Mateu (compatible dentro de la versión mayor); `mateu-ui` y el jar van fijados a la misma versión.
   Queda: cómo se migra cada pantalla del backoffice actual y qué pasa con los elementos del backlog que dependen de `/admin` (al llegar al 1.10).
2. **Vista de control de operación.** Cómo se presentan los datos y acciones de la decisión 23 de [decisions.md](decisions.md): flujos en curso, muertos, estado de colas y tareas programadas.
3. **Pantallas de funciones comunes.** Reproductor de vídeo, carrusel, listados de clips y perfil de clipeador, en versión funcional para admins. En Mateu pueden necesitar componentes propios (p. ej. el reproductor).
4. **Edición de la configuración.** Cómo se presentan y validan los parámetros configurables. Incluye un editor sencillo de programaciones ("cada día a las…", "cada N horas") que genere cron sin escribirlo a mano (decisión 21).

Cuando en [decisions.md](decisions.md) aparezca una cuestión de pantallas o de presentación, se apunta aquí.
