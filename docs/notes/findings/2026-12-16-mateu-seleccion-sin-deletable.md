# [MATEU] Un `Listing` con `@list_toolbar_button` no tiene casillas si no es `Deletable`

**Tipo:** bug
**Dónde:** `mateu_ui/core/mapper/crud.py` (`rows_selection_enabled=deletable`, Mateu Python 3.0.25); rodeo en
`enable_row_selection` de `app/bootstrap/backoffice/mount.py`
**Encontrado:** 2026-12-01, en la rama `backups/fase-a`; causa localizada el 2026-12-16

`@list_toolbar_button` actúa sobre las filas seleccionadas y su botón lleva `rowsSelectedRequired: true`, pero el mapeador solo
activa `rowsSelectionEnabled` si el listado es `Deletable`. En los demás, Primer no dibuja las casillas y el botón queda
desactivado para siempre. Pasaba en «Tareas programadas», «Flujos», «Flujos muertos», «Sesiones», «Comentarios» y «Enlaces
temporales». `MateuTest` no lo detecta: selecciona la fila aunque el listado no lo permita.

**Rodeo:** el middleware activa `rowsSelectionEnabled` cuando un botón de la barra necesita filas.

**Propuesta para Mateu:** activar la selección si el listado es `Deletable` **o** tiene algún `@list_toolbar_button`, y que
`MateuTest` falle al seleccionar una fila de un listado sin selección.

**Arreglarlo cuesta:** un aviso a Mateu. Cuando lo tenga, quitar `enable_row_selection`.
