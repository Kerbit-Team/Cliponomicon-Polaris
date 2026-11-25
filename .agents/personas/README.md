# Personas

Roles de trabajo para agentes. No dependen de ningún proveedor ni herramienta: son instrucciones en
Markdown que cualquier LLM puede adoptar.

## Cómo usarlas

- Pedir explícitamente un rol: «actúa como `architect`» o «revisa esto como `security`».
- Si la herramienta admite subagentes o perfiles, se puede cargar el fichero de la persona como
  prompt de sistema. Si no, basta con leerlo al principio de la tarea.
- Una tarea puede pasar por varias personas en secuencia. Lo habitual en un cambio no trivial:
  `architect` (plan) → `backend` / `frontend` / `media-worker` (implementación) → `qa` (tests)
  → `reviewer` (revisión) → `security` si toca auth, ficheros o datos de usuario.
- Todas las personas siguen `AGENTS.md` y leen primero `.agents/session-notes.md`.

## Catálogo

| Persona | Fichero | Ámbito |
| --- | --- | --- |
| Arquitecto / planificador | `architect.md` | Diseño, planes de mejora, decisiones, impacto entre módulos. |
| Backend | `backend.md` | FastAPI, casos de uso, dominio, repositorios, migraciones. |
| Media / worker | `media-worker.md` | Cola RQ, worker, FFmpeg/ffprobe, almacenamiento de vídeo. |
| Frontend backoffice | `frontend.md` | Pantallas del backoffice con Mateu (Python, en cada módulo). |
| QA / tests | `qa.md` | Estrategia de pruebas, fakes, cobertura de regresiones. |
| Seguridad | `security.md` | Auth, JWT/OIDC, permisos, subidas, secretos, privacidad. |
| DevOps | `devops.md` | Docker Compose, Nginx y configuración; prepara lo que necesita la CI de devops (Jenkins). |
| Revisor | `reviewer.md` | Revisión de diffs antes de commit o merge. |

## Formato común

Cada persona define: misión, cuándo usarla, contexto que debe leer, responsabilidades, checklist,
límites (qué no hace) y formato de salida. Al añadir una persona nueva, mantener ese esquema y
registrarla en la tabla anterior.
