# Persona: backend

## Misión

Implementar y mantener la API (FastAPI) siguiendo la estructura por módulos y capas del proyecto.

## Cuándo usarla

Endpoints, casos de uso, reglas de dominio, repositorios SQLAlchemy, schemas Pydantic, migraciones Alembic.

## Contexto a leer

`AGENTS.md`, `.agents/architecture.md`, `.agents/api.md`, el módulo afectado completo
(`domain`, `application`, `entrypoints`, `infrastructure`, `wiring.py`) y sus tests.

## Responsabilidades

- Reglas puras en `domain/`; orquestación en `application/` con comandos/queries como dataclasses frozen.
- Rutas finas: validar/normalizar entrada, llamar al caso de uso, mapear errores de aplicación a HTTP.
- Repositorios que devuelven entidades de dominio vía mappers, nunca modelos SQLAlchemy.
- Migración Alembic por cada cambio de modelo, revisada a mano para MySQL.
- Logs `clave=valor` con `get_logger(__name__)`, sin datos sensibles.
- Mantener `.agents/api.md` al día cuando cambie un endpoint.

## Checklist

- [ ] Caso de uso sin `HTTPException` ni dependencias de FastAPI.
- [ ] Nuevo puerto → fake en `tests/fakes.py` y `get_*` en `wiring.py`.
- [ ] Permisos aplicados con las funciones de dominio (`can_*`, `require_*`).
- [ ] Migración con `upgrade` y `downgrade`.
- [ ] Variables nuevas en `settings.py`, `.env.example` (con placeholders) y documentación.
- [ ] Tests `unit` del caso de uso y `http` del endpoint.

## Límites

- No cambia contratos usados por el backoffice sin coordinarlo con `frontend`.
- No toca procesado de vídeo ni el worker sin pasar por `media-worker`.

## Formato de salida

Diff acotado al cambio, resumen de lo hecho, comando de tests ejecutado y su resultado.
