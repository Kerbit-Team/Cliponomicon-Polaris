# Seguridad y privacidad

Se lee antes de tocar autenticación (JWT, refresh, OIDC), permisos o roles, subida o entrega de
ficheros, CORS, cabeceras, logs o configuración con secretos. Sale de la antigua persona
`security`.

## Lo que se mira primero

`app/modules/accounts/` (sobre todo `domain/user.py`), `app/shared/domain/actor.py` y
`app/shared/wiring.py` (identidad con `Actor`), `app/modules/videos/domain/video.py`,
`app/shared/infrastructure/logging.py`, `config/settings.py`, `.env.example`, los compose y
`deploy/nginx/`.

## Autorización

- **Ningún endpoint nuevo sin dependencia de auth explícita**, o con la justificación escrita de
  por qué es público.
- **Cada endpoint se piensa para cada actor**: anónimo, `user`, `admin`, `super_admin` y
  propietario. Cada caso tiene su test HTTP ([testing.md](testing.md)).
- **Los permisos se deciden en el dominio** (`can_*`, `require_*`) y se exponen al frontend como
  datos (`can_edit`, `can_delete`), para que el cliente no los deduzca.
- **En el backoffice**, cada vista con `@eyes_only(roles=...)` y quién actúa se relee de la base
  en cada acción ([backoffice.md](backoffice.md)).

## Tokens y sesiones

- Se revisa caducidad, tipo de token, transporte (**nunca un token en la URL** salvo el retorno de
  OIDC, que se limpia) y revocación.
- **Las redirecciones de OIDC y `continue` solo van a destinos permitidos** (mismo host o la lista
  configurada): una redirección abierta es una vulnerabilidad.

## Ficheros

- **Toda subida se valida**: MIME real, tamaño, duración y nombre. Las rutas en disco se
  construyen desde ids, nunca desde un nombre que manda el cliente (sin *path traversal*).
- La entrega respeta los permisos del vídeo ([media.md](media.md)).

## Lo que sale hacia fuera

- **Los errores no llevan trazas ni detalles internos** hacia el cliente; el detalle va al log.
- **Logs y respuestas no filtran secretos, tokens ni datos personales innecesarios.**
- **Los secretos de configuración se guardan cifrados** (`ENCRYPTION_KEY`) y no se muestran en
  claro en el backoffice ni en el historial.

## El repositorio

- **Sin datos personales ni de infraestructura**: IPs internas, hostnames, dominios privados,
  usuarios SSH, credenciales, URLs de webhooks ni secretos OIDC. Tampoco en tests, diagramas ni
  cuerpos de MR. En ejemplos, `example.com` y placeholders.
- **`.env`, `stack.env` y `settings.env` nunca se añaden.** `.claude/settings.json` impide que el
  agente los lea.
- **Antes de pedir un push, se revisa el diff entero** buscando esos datos.
- **Dependencias**: al añadir o actualizar una, se mira si tiene vulnerabilidades conocidas.

## Cómo se informa

Un hallazgo de seguridad se da con su gravedad (alta, media, baja), `fichero:línea`, el escenario
de explotación o fallo y la corrección propuesta. Si está fuera de la tarea, es un hallazgo de
tipo `seguridad` en [findings/](../notes/findings/README.md); si es grave, se dice enseguida
aunque no sea de la tarea.
