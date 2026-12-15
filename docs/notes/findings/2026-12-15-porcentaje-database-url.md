# Las migraciones fallan si `DATABASE_URL` lleva un `%`

**Tipo:** bug
**Dónde:** `config.set_main_option("sqlalchemy.url", …)` en `migrations/env.py`
**Encontrado:** 2026-12-15, en la rama `motores-bd/fase-a`, al elegir la contraseña de las bases de prueba

Una contraseña con `@` o `/` se escribe codificada en la URL (`%40`, `%2F`), y Alembic lee el `%` como una variable de su
fichero: `ValueError: invalid interpolation syntax`. La API no llega a arrancar, porque migra al empezar.

**Rodeo:** una contraseña sin caracteres que haya que codificar.

**Propuesta:** quitar esa línea, porque `run_migrations_online` ya pone la URL después, o doblar los `%`.

**Arreglarlo cuesta:** una rama `fix/` de una línea con su test.
