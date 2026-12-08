# [MATEU] Un `Listing` sin filas que se abren enseña el id y no pinta `@subtitle`

**Tipo:** bug
**Dónde:** `mateu_ui/core/mapper/crud.py` (columnas de un `Listing`, Mateu Python 3.0.11) con el renderizador Primer;
rodeo en `CopiesListing` de `app/modules/backups/entrypoints/backoffice.py`
**Encontrado:** 2026-12-08, en la rama `backups/fase-c`, al probar «Copias de seguridad» en el navegador

- **El id sale como columna.** Mateu solo quita el campo `id` de las columnas cuando las filas se abren con un clic
  (`Navigable` o `Editable`, regla W-V-TABLE-ID). En un listado que solo es `Deletable`, ni `Hidden()` ni
  `HiddenInList()` lo quitan: el mapeador de `Listing` no mira esos marcadores. Sin el campo `id`, el borrado no sabe
  qué filas se seleccionaron. «Comentarios» tiene la misma columna.
- **`@subtitle` no se pinta en un listado.** Solo lo usa una vista de formulario; en un `Listing`, el texto solo llega
  con `SmartSearchPage.page_subtitle()`. No hay otro sitio para una línea de ayuda bajo el título.
- **El diálogo de confirmación del borrado es el mismo para todo el listado** («¿Borrar los elementos
  seleccionados?»): no se puede avisar de que borrar una copia completa de vídeos se lleva su cadena.

`MateuTest` enseña la columna «Id» en `column_labels`, así que el test lo refleja, pero no avisa de lo demás.

**Rodeo:** la columna «Id» se queda. La ayuda va en el nombre de la columna («Para restaurar (en el worker)») y la
regla de las cadenas, en el mensaje de error que sale al intentar borrar una incremental del medio.

**Propuesta para Mateu:** que `Hidden()` y `HiddenInList()` quiten la columna también en un `Listing`, guardando el
valor en los datos de la fila; que `@subtitle` se pinte bajo el título de cualquier página; y que un `Deletable` pueda
dar sus propios textos de confirmación.

**Arreglarlo cuesta:** un aviso a Mateu. Cuando lo tenga, marcar el id con `HiddenInList()`, poner la ayuda en
`@subtitle` y cambiar el test de columnas.
