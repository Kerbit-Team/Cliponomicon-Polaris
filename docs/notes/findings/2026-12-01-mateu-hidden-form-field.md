# [MATEU] `Hidden()` sin expresión no oculta un campo de formulario

**Tipo:** doc
**Dónde:** `mateu_ui/uidl/markers.py` (`Hidden`, Mateu Python 3.0.11) con el renderizador Primer; rodeo en
`MergeAccounts.compared_pair` de `app/modules/accounts/entrypoints/backoffice.py`
**Encontrado:** 2026-12-01, en la rama `fusion-cuentas/fase-c`

La guía del skill `mateu-python` dice que `Hidden()` oculta siempre y `Hidden("expr")` oculta según una condición. En
un formulario, `Hidden()` manda una expresión vacía, que el cliente lee como falsa, y el campo se ve («Compared
pair» salió en la pantalla «Fusionar cuentas»). En las columnas de un listado sí funciona, porque el mapeador quita
la columna cuando no hay expresión. `MateuTest` no lo detecta: el campo aparece en `screen.fields` igual que sin el
marcador.

Visto en la misma prueba en el navegador:

- **El diálogo de confirmación de una acción no tiene rol `dialog`** ni `alertdialog`, así que un lector de pantalla
  no lo anuncia y Playwright no lo encuentra con `get_by_role("dialog")`. Los textos de `@action_options(confirmation_*)`
  sí se aplican.
- **`MateuTest` no expone las opciones de una acción** (si pide confirmación y con qué textos). El test lo lee de un
  atributo privado: `screen._top.action(button.action_id)`.

**Rodeo:** `Hidden("true")`.

**Propuesta para Mateu:** que `Hidden()` sin expresión oculte siempre también en formularios (como dice la guía y
como hace en listados), que el diálogo de confirmación lleve `role="alertdialog"` y que el `Button` de `MateuTest`
dé `confirmation_required` y los textos.

**Arreglarlo cuesta:** un aviso a Mateu. Cuando lo tenga, volver a `Hidden()` y cambiar el test para usar la API
pública.
