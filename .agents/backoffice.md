# Backoffice: diseño

El diseño del backoffice (pantallas, vistas, navegación y contrato de metadatos) se piensa aparte de la lógica del backend.

- `architecture.md` decide **qué datos y qué acciones** expone el backend para operar y configurar el sistema.
- Este documento decide **cómo se presentan** en el backoffice.

Estado: **pendiente de diseño**. No se ha empezado.

## Ya decidido

- El router `admin` actual desaparece.
- El backoffice pasa a ser una SPA genérica *metadata-driven*: el backend describe vistas, formularios y acciones como
  metadatos, y la SPA los pinta.
- **Framework: [Mateu](https://github.com/miguelperezcolom/mateu)**, en lugar de React. Todavía no se instala nada.
  - Lo construye el equipo de backend.
  - Mateu define la interfaz como un modelo, en YAML o en código (Java, C# o Python), y la interfaz se deriva de él.
  - Tiene un contrato JSON documentado entre el backend y el renderizador, la *wire specification* (`POST {baseUrl}/mateu/v3/…`).
  - Ofrece un servidor para Python/FastAPI, que encaja con nuestro backend.
  - A tener en cuenta (según su documentación a fecha 2026-11-24, que hay que revisar al empezar):
    - la versión estable es la 3.0.0, pero el servidor de Python figura como *preview*, «con huecos documentados»;
    - varias APIs de la 3.0 están marcadas como experimentales;
    - está pensado sobre todo para backoffices y aplicaciones CRUD. Las pantallas muy visuales necesitan componentes propios.
  - Licencia Apache-2.0.
- **Alcance:** el backoffice es solo para administración. No es la web pública de usuarios, que sigue siendo el frontend del otro equipo.
  - Además de las funciones de administración, incluye las funciones comunes (ver clips, subir, comentar, reaccionar…).
  - Así un admin puede usar y comprobar todo sin depender del diseño del frontend.
  - Esas pantallas comunes son funcionales, no de diseño cuidado.
- Primero, una prueba de concepto con el servidor Python de Mateu y una vista sencilla (p. ej. la configuración), antes de comprometer el diseño.
- El backoffice es la fuente para editar la configuración interna (ver `architecture.md` › Configuración orientada al
  backoffice).

## Fases

Encajan en el plan general (`architecture.md` › Plan de fases hacia V2).

1. **Fase 0:** nada de Mateu. El diseño de este documento puede avanzar en paralelo, sin código.
2. **Inicio de la fase 1 (paso 1.2):**
   - prueba de concepto con el servidor Python de Mateu y una vista sencilla;
   - si funciona, la base del backoffice nuevo:
     - en el backend, el sistema de metadatos, con las vistas declaradas por cada módulo;
     - en la interfaz, listas, detalles y formularios genéricos.
3. **Fase 1, paso 1.3:** la primera pantalla real, la configuración, a partir de las secciones Pydantic de cada módulo.
4. **Fase 1, con el orquestador (1.6–1.8):** la vista de control (flujos, muertos, colas y tareas programadas).
5. **Final de la fase 1 (1.10):** cuando el nuevo cubra usuarios, cola y configuración, se retiran el router `admin` y el backoffice viejo (`backoffice/`, en React).
6. **Fase 2:** cada funcionalidad trae sus vistas de administración y su versión funcional de las pantallas comunes (reglas de acceso, backups, fusión de cuentas, comentarios…).

## Cosas a decidir

1. **Contrato de metadatos.** El formato lo da Mateu (modelo UIDL y *wire specification*). Queda por decidir cómo se integra:
   - Cómo se expresan en Mateu las vistas de lista y detalle, formularios, acciones, validaciones y permisos por rol.
   - Si cada módulo declara sus vistas de administración en su `public.py`, lo que encaja con la propiedad estricta de tablas.
   - Versionado del contrato.
   - Cómo se migra desde el backoffice actual y qué pasa con los elementos del backlog que dependen de `/admin`.
2. **Vista de control de operación.** Cómo se presentan los datos y acciones de la decisión 23 de `architecture.md`: flujos en curso, muertos, estado de colas y tareas programadas.
3. **Pantallas de funciones comunes.** Reproductor de vídeo, carrusel, listados de clips y perfil de clipeador, en versión funcional para admins. En Mateu pueden necesitar componentes propios (p. ej. el reproductor).
4. **Edición de la configuración.** Cómo se presentan y validan los parámetros configurables. Incluye un editor sencillo de programaciones ("cada día a las…", "cada N horas") que genere cron sin escribirlo a mano (decisión 21).

Cuando en `architecture.md` aparezca una cuestión de pantallas o de presentación, se apunta aquí.
