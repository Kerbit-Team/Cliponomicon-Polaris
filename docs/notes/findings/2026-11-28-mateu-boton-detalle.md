# [MATEU] Un `view_toolbar_button` en el detalle de un `Listing` se dibuja pero no se ejecuta

**Tipo:** bug
**Dónde:** `mateu_ui/core/sync_handler/listing.py` (Mateu Python); visto en `UsersListing` de
`app/modules/accounts/entrypoints/backoffice.py`
**Encontrado:** 2026-11-28, en la rama `fases-v2/fase-1.9`

En una pantalla `Listing` + `Navigable`, un método con `@view_toolbar_button` sale como botón en el detalle.
Al pulsarlo, el manejador del listado no conoce `action-on-view-*` (solo lo despacha el de `Crud`) y
responde 403 «no such action». Por eso «Cerrar sesiones» del 1.9c está en la barra del listado de usuarios
y no en el detalle.

**Arreglarlo cuesta:** un aviso a Mateu. Cuando lo despache, mover el botón al detalle (un método y su test).
