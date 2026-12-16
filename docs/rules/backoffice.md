# Pantallas del backoffice

Se lee antes de crear o cambiar una pantalla, el menú o una acción del backoffice. Sale de la
antigua persona `frontend`. El diseño (qué pantallas hay, login, fases) está en
[backoffice.md](../notes/backoffice.md).

## La regla

- **Todo backoffice se hace con Mateu** (`mateu-ui`, Python), nunca con un frontend a mano
  (decisión del usuario, 2026-11-25). Se trabaja con el skill `mateu-python` del plugin
  `mateu@mateu`; si no aparece, el plugin no está cargado y se le dice al usuario.
- **Una pantalla vive en `app/modules/<módulo>/entrypoints/backoffice.py`**, junto a las rutas y
  el `cli.py` del módulo. `app/bootstrap/backoffice/` solo monta las piezas: el menú en
  `shell.py` y el módulo en `mount.py`. Las de configuración se generan solas.
- **La pantalla llama a los casos de uso del módulo**, igual que una ruta HTTP: sin lógica de
  negocio en la pantalla. Si falta un caso de uso, se escribe en `application/`.
- **Cada vista lleva `@eyes_only(roles=...)`**; con otro rol, Mateu responde 403
  y la oculta del menú; sin sesión, el middleware responde 401 y el cliente va al login. Quién actúa se obtiene con `backoffice_actor()` y se relee de la base en
  cada acción (claim `sub`), para que un cambio de rol se aplique al momento.
- **Mateu crea la vista en cada petición**: los datos se cargan en `__init__`. Fuera de
  `Depends`, la sesión la abren funciones como `open_accounts_services`, que los tests sustituyen.
- **Una acción destructiva** (borrar, reencolar, descartar, vaciar fallidos) **pide
  confirmación** y, si es de `super_admin`, queda auditada.
- **Textos en castellano**, neutrales y descriptivos. Los errores de las reglas salen como aviso
  en castellano, no como el texto de la excepción.
- **Sin tokens ni datos sensibles** en la pantalla ni en los logs.

## Ayudamos a Mateu

El equipo colabora con Mateu (2026-11-26). **Todo fallo, carencia o mejora de Mateu Python**
(`mateu_ui`, también lo que `MateuTest` no detecta) **se apunta como hallazgo con `[MATEU]`** ([findings/](../notes/findings/README.md)):
qué pasa, cómo reproducirlo, cómo se rodeó aquí y qué propondríamos. El rodeo en el código es el
mínimo.

## Detalles de Mateu a tener en cuenta

- sus ficheros estáticos se sirven en `/assets/...` y la subida de ficheros en `/mateu/v3/upload`, en la raíz, sin prefijo;
- las rutas de la API siempre ganan a la página;
- el logo y el favicon se ponen en `mount.py` con `@logo` y `@favicon` de Mateu.
  El renderizador es Primer, con `HAMBURGER_MENU`: cabecera y menú a la izquierda (B-138). Una
  pantalla nueva va en su grupo del menú en `shell.py` (Contenido, Usuarios, Operación o Configuración);
- los botones y avisos que escribe Mateu («New», «Save», «Back to list», «Saved»…) salen en inglés: `translate_mateu_texts`
  en `mount.py` los pasa a castellano con una lista fija (`MATEU_TEXTS`, B-119). Uno nuevo se añade a esa lista. También
  pone en castellano el diálogo de una acción con `confirmation_required` (`CONFIRMATION_TEXTS`), que Primer escribe en
  inglés y `@list_toolbar_button` no deja cambiar;
- los títulos de los ajustes numéricos tienen 23 caracteres como mucho y el resto va a la ayuda (B-113, test en
  `tests/settings/test_module_sections.py`). Con Vaadin, el campo los cortaba; Primer los pasa de línea, pero se
  mantienen cortos;
- al arrancar avisa una vez de que «Mateu does not authenticate»: es informativo, la identidad la pone nuestro middleware;
- los campos son editables salvo que se marque la vista con `@read_only` o el campo con `Disabled()`;
- una tabla (`list[Fila]`) dentro de una vista editable sale con botones para añadir, quitar y editar filas, y ningún
  marcador de campo lo quita: las tablas de consulta van en una vista `@read_only` aparte (como el historial de configuración);
- los ids de acción viajan en camelCase (`select_change` → `selectChange`);
- `Navigate` y las rutas que devuelve una acción van sin `/backoffice` (`/users/42`): Primer añade él mismo el punto de
  montaje, y con el prefijo se llega a `/backoffice/backoffice/…` (B-118, comprobado 2026-11-30);
- el renderizador no aplica el `style` de un componente: una tarjeta de «Estado» que pide atención lleva `trend=down` y
  la etiqueta «Revisar», en rojo;
- `add_mateu(locale="es")` pone en castellano los textos del cliente (buscador, contador, confirmación de borrado), pero no los
  botones que genera el servidor de Python («New», «Edit», «Save», «Cancel», «Delete», «Back to list») ni el aviso «Saved» (B-119);
- el texto de una opción de un desplegable es el `__str__` del enum (si el enum lo define); si no, el nombre humanizado;
- un listado con `@list_toolbar_button` solo tiene casillas porque `enable_row_selection` de `mount.py` las activa: Mateu lo hace
  únicamente en los `Deletable`;
- en un formulario de edición de un listado, el `id` se oculta con `HiddenInEditor()` (`Hidden()` solo no basta);
## Tests

- **Con `mateu_ui.testing.MateuTest`** (identidad con `Identity(roles, name, claims)`) **o con la
  API de Mateu** (`POST /backoffice/mateu/v3/sync/<ruta>`): permisos (401 sin sesión y 403 para cada rol que no
  debe verla), estado inicial y cada acción.
- **Una pantalla nueva se prueba además en un navegador real** con `./run up`, y el informe lo
  dice. Lo que `MateuTest` no detecta es un hallazgo `[MATEU]`.
