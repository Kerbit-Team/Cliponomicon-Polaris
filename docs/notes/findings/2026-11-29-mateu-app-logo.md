# [MATEU] El `@app` de Python no permite poner logo ni favicon, y el color de marca no se aplica

**Tipo:** práctica
**Dónde:** `mateu_ui/core/mapper/app.py` y `mateu_ui/uidl/class_decorators.py` (Mateu Python 3.0.6); rodeo en
`add_brand` de `app/bootstrap/backoffice/mount.py`
**Encontrado:** 2026-11-29, en la rama `backoffice-visual/fase-a`

El protocolo sí lleva el logo y el favicon: el `App` de la respuesta de sincronización tiene `logo` y `favicon`, y el
renderizador los pinta. En Java se ponen con `@Logo` y `@FavIcon`, y en YAML con `logo:` y `favicon:` del `AppShell`.
En Python, `@app(...)` no tiene parámetros para ellos y el mapeador los deja vacíos. Además, solo hay un logo, así que
no puede cambiar entre una versión clara y una oscura cuando el usuario activa el modo oscuro.

Probado en el navegador, con el renderizador Vaadin 3.0.6 (2026-11-29):

- **`accent_color` llega en la respuesta (`accentColor`), pero el renderizador no lo usa**: todo sigue en el azul de
  Lumo (`#006af5`).
- **El `style` del `App` sí se aplica**, pero solo en algunas disposiciones: en `HAMBURGER_MENU` sí, en
  `HAMBURGER_SECTIONS` no, aunque la respuesta lo lleva.
- **El logo no se pinta en todas las disposiciones con cabecera**: sí en `HAMBURGER_SECTIONS` y `MENU_ON_TOP`, no en
  `HAMBURGER_MENU`. `MENU_ON_LEFT` y `RAIL` no tienen cabecera, ni título ni interruptor de tema.

Con el renderizador Primer y Mateu 3.0.11 (2026-11-30):

- `@app` sigue sin logo ni favicon.
- `accentColor` se aplica, pero solo en modo claro y solo a la raya del menú seleccionado y a algunos bordes; los
  enlaces y el botón principal siguen los colores de Primer.
- Ni el `style` del `App` ni el de un componente (una `MetricCard`) se aplican.
- Primer pone él mismo `/backoffice` delante de las rutas de `NavigateTo`: el rodeo `prefix_navigations` (B-118)
  daba `/backoffice/backoffice/…` y se quitó.
- El campo numérico ocupa todo el ancho y el título largo pasa de línea: lo de B-113 no ocurre.

**Rodeo:** `add_brand` rellena `logo` y `favicon` en las respuestas de `/backoffice/mateu/v3/sync`. Respeta los valores que Mateu ponga. Con Vaadin también ponía el color
como `style`; con Primer no sirve y se quitó.

- **El campo numérico tiene un ancho fijo** (unos 190 px) y corta los títulos de más de 23 caracteres. `Colspan` y
  `Style("width: 100%")` ensanchan el hueco del campo, no el control (2026-11-30). Rodeo: títulos cortos (B-113).
- **Los textos del servidor salen en inglés** («New», «Save», «Back to list», «Saved»…) aunque se use `locale="es"`
  (B-119). Rodeo: `translate_mateu_texts` en `mount.py`.

**Propuesta para Mateu:** `@app(logo=..., favicon=...)`, quizá un `logo_dark` para el modo oscuro, que `accentColor`
cambie el color primario (con un valor para el modo oscuro) que el logo y el `style` se pinten en todas las
disposiciones, que el campo numérico siga el ancho de su columna y que los textos del servidor usen el `locale`.

**Arreglarlo cuesta:** un aviso a Mateu. Cuando lo tenga, pasar los valores a `@app` y borrar `add_brand` con sus
tests.
