# Aspecto del backoffice

**Estado:** HECHO (2026-11-30)
**Backlog:** B-138, B-113, B-119 · **Requisitos:** — · **Conduce:** SrSpooderman

| Fase | Se ocupa de | Necesita | Estado |
|---|---|---|---|
| A | Marca y estructura: logo, favicon, color, título, menú por grupos, modo oscuro y login | — | `HECHA (2026-11-29)` |
| B | Pantallas: «Estado» como panel, etiquetas cortadas (B-113) y botones en inglés (B-119) | A (color y marca) | `HECHA (2026-11-30)` |

## El encargo

> «creo que a mateu se le podía poner plantillas para que se vea mejor el backoffice» y «me refiero a cosas como
> colores, logos, disposiciones y hacerlo mejor visualmente» (SrSpooderman, 2026-11-29).

### Respondido al escribir el plan (2026-11-29)

- **Logo:** el de Cliponomicon (libro abierto con código binario y un ojo con el símbolo de reproducir), en versión
  negra y blanca, 1280×1280 PNG. El usuario los tiene fuera del repo; entran copias reducidas (ver fase A).
- **Logo en modo oscuro:** Mateu admite un solo logo y no lo cambia con el modo. Se usa el logo negro sobre una ficha
  blanca de esquinas redondeadas, que se ve en claro y en oscuro y sirve también de favicon.
- **Color de marca:** casi negro, `#18181B`, monocromo como el logo.
- **Título:** «Cliponomicon Polaris» (`APP_NAME`), sin «backoffice» detrás.
- **Menú:** a la izquierda, como hoy, pero por grupos y con «Estado» arriba:
  - Contenido: Vídeos, Comentarios, Reglas de acceso, Enlaces temporales;
  - Usuarios: Usuarios, Sesiones;
  - Operación: Flujos, Flujos muertos, Tareas programadas, Eventos del worker, Auditoría;
  - Configuración: las secciones de ajustes, como hoy.
- **Modo oscuro:** sí, con el interruptor de Mateu en la cabecera. Empieza en claro y el navegador recuerda la elección.
- **También entran:** «Estado» como panel, el login con la marca, B-113 y B-119.

### Respondido durante la fase A (2026-11-29)

- **¿Pantallas en YAML?** No. Mateu presenta YAML y código como opciones iguales; en Python el marco en YAML daría el
  logo por la vía oficial, pero no resuelve la cabecera ni el color, y el menú de «Configuración», que se genera solo,
  habría que mantenerlo a mano. Se sigue con `@app`.
- **¿Renderizador Redwood?** Se probó en el stack y funciona con nuestras pantallas, pero no tiene modo oscuro y carga
  sus ficheros desde la web de Oracle (71 peticiones a `static.oracle.com` al entrar). Se queda Vaadin.
- **¿Renderizador propio?** Se descartó: sería un frontend aparte (semanas de trabajo y mantenerlo con cada versión de
  Mateu) y va contra la regla de [backoffice.md](../../rules/backoffice.md).
- **Disposición:** `HAMBURGER_MENU`, la única que tiene a la vez cabecera (título e interruptor), menú por grupos a la
  izquierda y color de marca. El logo no sale en su cabecera; sí en el favicon y el login.

### Respondido al abrir la fase B (2026-11-30)

- **Tarjetas de «Estado»:** cada una lleva a su pantalla al pulsarla («Fallidos» a «Vídeos», «Flujos muertos» a
  «Flujos muertos»…).
- **B-119:** los textos están escritos a mano en el servidor de Mateu y no hay forma oficial de traducirlos. Se
  traducen en nuestras respuestas, con una lista fija en `mount.py` (rodeo como `add_brand`), hasta que Mateu lo
  arregle.
- **B-113:** primero se eligió ensanchar los campos con `Colspan`. Al probarlo, ni `Colspan` ni `Style` ensanchan el
  control numérico de Mateu (unos 190 px fijos): crece el hueco, no el campo. Segunda respuesta (2026-11-30): títulos
  más cortos en los números que se cortan, y lo que se quita pasa a la ayuda.

## Contra qué corre

- **Todo backoffice se hace con Mateu** ([backoffice.md](../../rules/backoffice.md)), sin frontend a mano. El login es la
  excepción que ya existe: una página nuestra (`accounts/entrypoints/backoffice_auth.py`).
- **Lo que falla o falta en Mateu se apunta como hallazgo `[MATEU]`**, y el rodeo en el código es el mínimo.
- **`mateu-ui==3.0.6` y el jar del renderizador van fijados a la misma versión**; este plan no los cambia.
- **Ningún paquete nuevo en el repo.** Las imágenes reducidas se generan una vez, fuera del repo, y entran como
  ficheros.
- **Textos en castellano**, neutrales y sin frases comerciales.

## Lo que se encontró

- **Hoy:** capturas de Estado, Usuarios, Vídeos, Flujos, Tareas programadas, Auditoría y el login (2026-11-29).
  - No hay marca: el azul por defecto de Mateu y el título «Cliponomicon Polaris backoffice».
  - El menú es una lista plana de 12 entradas más «Configuración».
  - «Estado» es una lista de pares etiqueta/valor: los fallos no destacan.
  - El login tiene otra fuente y un botón gris sin estilo.
- **Mateu 3.0.6 en Python:**
  - `@app(accent_color=..., theme_toggle=True, variant=...)` da el color de marca, el interruptor claro/oscuro y la
    disposición del menú. `@menu_item(group=...)` ya se usa para «Configuración».
  - Arquetipos de página: `Dashboard` (tarjetas `MetricCard` y paneles), `Welcome`, `ItemOverview`, `Foldout`,
    `CollectionDetail`. Además `@page_width`, `@style`, `@css_classes` y avisos (`PageBanner`).
  - **Logo y favicon:** el renderizador los pinta (el `App` del protocolo tiene `logo` y `favicon`), pero el `@app` de
    Python no los rellena; solo un `AppShell` de YAML o Java. Hallazgo `[MATEU]` nuevo. Rodeo: añadirlos a la respuesta
    de `/backoffice/mateu/v3/sync`, como ya hace `prefix_navigations` en `mount.py` (B-118).
- **Imágenes:** los PNG pesan unos 400 KB cada uno. No hay Pillow en el repo; las copias reducidas se hacen en un
  entorno aparte.

## Fase A: marca y estructura

- [x] Imágenes en `app/bootstrap/backoffice/static/`, generadas fuera del repo a partir del logo negro:
  - ficha blanca con el logo, a 256 px (cabecera y login) y 192 px;
  - favicon a 32 px, con solo el ojo recortado, porque a ese tamaño el libro no se distingue.
- [x] Servirlas con la API bajo `/backoffice/brand/`, con caché larga y su tipo.
- [x] `@app`: título `APP_NAME`, `accent_color="#18181B"`, `theme_toggle=True` y `variant=HAMBURGER_MENU` (cabecera
  y menú por grupos a la izquierda), para que no cambie solo al agrupar.
- [x] Logo, favicon y color en la respuesta de Mateu (rodeo en `mount.py`), con su hallazgo `[MATEU]`. El color va
  como variables de Lumo con `light-dark()`, porque el renderizador no aplica `accentColor`.
- [x] Menú por grupos, con «Estado» arriba, en `shell.py`.
- [x] Login con la marca: el logo, el título, el color en el botón y la misma familia de fuentes que Mateu; modo oscuro
  si el sistema lo usa (`prefers-color-scheme`).
- [x] Tests: el menú y sus grupos, el logo y el favicon en la respuesta de sincronización, las rutas de las imágenes y
  el HTML del login.
- [x] Notas: [backoffice.md](../../notes/backoffice.md) (marca y menú) y [backoffice.md](../../rules/backoffice.md) (dónde
  va una pantalla nueva en el menú).

## Fase B: pantallas

- [x] «Estado» como `Dashboard`: tarjetas con las cifras clave (clips listos, pendientes y fallidos; flujos en curso y
  muertos; workers; mensajes sin publicar) y los fallos recientes en un panel. Las cifras que indican un problema
  (fallidos, muertos) se resaltan cuando no son cero.
- [x] B-113: títulos más cortos en los campos numéricos de Configuración que Mateu corta, con el detalle en la ayuda.
- [x] B-119: traducir desde nuestro lado los botones que pone el servidor de Python («New», «Edit», «Save», «Cancel»,
  «Delete», «Back to list» y el aviso «Saved») si Mateu da cómo hacerlo. Si no, el hallazgo `[MATEU]` queda abierto
  con lo que se probó.
- [x] Tests: las cifras y el resaltado de «Estado» con `MateuTest`; los títulos de Configuración.
- [x] Notas: [backoffice.md](../../notes/backoffice.md).

## Cómo se verá

- **En el stack de desarrollo, con un navegador real (Playwright fuera del repo):** capturas antes y después de cada
  pantalla tocada, en claro y en oscuro, con un super_admin temporal que se borra al terminar.
- **Con `MateuTest` y la API de sincronización:** el menú, los grupos, el logo, el favicon y las cifras de «Estado».

## Preguntas abiertas

- Ninguna ahora.

## Fuera de este plan

- Cambiar las demás pantallas a otros arquetipos (`ItemOverview` en el detalle de un vídeo, `Welcome` como portada).
  Se puede proponer después, viendo cómo queda «Estado».
- CSS propio que dependa de cómo pinta Mateu por dentro.
- El frontend público, que es de otro equipo.

## Cómo quedó

### Fase A (2026-11-29)

- **Construido:** marca en `app/bootstrap/backoffice/` (imágenes en `static/`, ruta `/backoffice/brand/`, `add_brand`
  con logo, favicon y color en `mount.py`), menú por grupos y disposición en `shell.py`, y login con la marca en
  `accounts/entrypoints/backoffice_auth.py`.
- **En qué se apartó del plan:** la disposición es `HAMBURGER_MENU` y no `MENU_ON_LEFT`, que no tiene cabecera ni
  interruptor de tema. El color no sale de `accent_color` sino del `style` del marco. El logo no se ve en la cabecera.
  Todo queda en el hallazgo `2026-11-29-mateu-app-logo`.
- **Verificado:** `./run check` en verde; en el stack, con Playwright y un super_admin temporal ya borrado, capturas
  del login, «Estado» y «Vídeos» en claro y en oscuro, el interruptor de tema con el sistema en claro, el favicon y las
  cinco disposiciones de menú.

### Fase B (2026-11-30)

- **Construido:** «Estado» como `Dashboard` en `app/bootstrap/backoffice/status.py` (diez tarjetas con `build_cards`, rojo
  en las cifras de problema, enlace de cada tarjeta a su pantalla y paneles Workers, Últimos clips fallidos e
  Instancia); `translate_mateu_texts` en `mount.py` (B-119); 40 títulos numéricos de Configuración más cortos, con lo
  quitado en la ayuda (B-113).
- **En qué se apartó del plan:** B-113 se pensó con `Colspan`, pero ni `Colspan` ni `Style` ensanchan el control
  numérico, así que se acortaron los títulos (segunda respuesta del usuario). Eran 40, no unos 15 como se estimó. El
  límite medido en el navegador es 23 caracteres. «Fallidos» abre «Vídeos» ya filtrado (`?status=FAILED`).
- **Verificado:** `./run check` en verde; en el stack, con Playwright y un super_admin temporal ya borrado: «Estado» en
  claro y en oscuro, el clic en «Fallidos» y «Flujos muertos», «Vídeos» filtrado, los botones de usuarios en castellano y
  el aviso «Guardado», y las once pantallas de Configuración antes y después.

## Al terminar

La MR de la última fase pasa las conclusiones a las notas, mueve este fichero a `docs/plans/archive/` y deja el estado
en `HECHO`.
