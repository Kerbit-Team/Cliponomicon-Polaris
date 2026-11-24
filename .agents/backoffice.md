# Backoffice: diseño

El diseño del backoffice (pantallas, vistas, navegación y contrato de metadatos) se piensa aparte de la lógica del backend.

- `architecture.md` decide **qué datos y qué acciones** expone el backend para operar y configurar el sistema.
- Este documento decide **cómo se presentan** en el backoffice.

Estado: **pendiente de diseño**. No se ha empezado.

## Ya decidido

- El router `admin` actual desaparece.
- El backoffice pasa a ser una SPA genérica *metadata-driven*, al estilo de Mateu: el backend describe vistas, formularios
  y acciones como metadatos, y la SPA los pinta.
- El backoffice es la fuente para editar la configuración interna (ver `architecture.md` › Configuración orientada al
  backoffice).

## Cosas a decidir

1. **Contrato de metadatos.**
   - Formato de los metadatos: vistas de lista y detalle, formularios, acciones, validaciones y permisos por rol.
   - Si cada módulo declara sus vistas de administración en su `public.py`, lo que encaja con la propiedad estricta de tablas.
   - SPA: desarrollo propio o adaptar una existente.
   - Versionado del contrato.
   - Cómo se migra desde el backoffice actual y qué pasa con los elementos del backlog que dependen de `/admin`.
2. **Vista de control de operación.** Cómo se presentan los datos y acciones de la decisión 23 de `architecture.md`: flujos en curso, muertos, estado de colas y tareas programadas.
3. **Edición de la configuración.** Cómo se presentan y validan los parámetros configurables. Incluye un editor sencillo de programaciones ("cada día a las…", "cada N horas") que genere cron sin escribirlo a mano (decisión 21).

Cuando en `architecture.md` aparezca una cuestión de pantallas o de presentación, se apunta aquí.
