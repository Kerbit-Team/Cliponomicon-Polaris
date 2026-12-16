# Tras entrar en el backoffice se vuelve a la pantalla de inicio de sesión

**Tipo:** bug
**Dónde:** `/backoffice/login` sin `?continue=`, con usuario y contraseña correctos
**Encontrado:** 2026-12-15, en la rama `feat/espacio-ocupado`, al abrir las pantallas con Chromium. Pasa igual con el código de `develop`

El `POST` responde 303 a `/backoffice/`, esa página carga y, sin pedir nada a `/mateu/v3/sync`, el navegador va a
`/backoffice/login?continue=…/backoffice/`. La sesión es válida: abrir `/backoffice/` otra vez enseña «Estado». Parece que lo hace
el cliente web de Mateu en la primera carga; falta confirmar la causa y probarlo en un navegador de escritorio.

**Rodeo:** abrir `/backoffice/` de nuevo.

**Arreglarlo cuesta:** encontrar qué mira el cliente para decidir que no hay sesión; si es suyo, es un hallazgo `[MATEU]`.
