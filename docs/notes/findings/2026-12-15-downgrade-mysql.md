# `alembic downgrade` hasta el principio falla en MySQL y MariaDB

**Tipo:** bug
**Dónde:** `downgrade` de `e9fbcae40717_create_flows_and_flow_steps.py`, y la misma forma en `a6d4e8f1b2c3`,
`c1e5a7b9d2f4` y `d8f3a6b2c4e1` (`migrations/versions/`)
**Encontrado:** 2026-12-15, en la rama `motores-bd/fase-a`, al probar las migraciones en los tres motores

Borran los índices antes que la tabla, y MySQL no deja borrar uno que usa una clave foránea: `(1553, "Cannot drop index
'ix_flow_steps_flow_id': needed in a foreign key constraint")`. Además queda a medias, porque MySQL no deshace los cambios de
tablas. En PostgreSQL funciona. Solo afecta a quien baje tantas versiones; `upgrade` no cambia.

**Propuesta:** quitar esos `drop_index`: los índices se van con su tabla. Probado así, los tres motores bajan hasta el principio y
vuelven a subir.

**Arreglarlo cuesta:** una rama `fix/` pequeña, pero reescribe migraciones que ya están en `develop`
([code.md](../../rules/code.md)): lo decide el usuario. Después, `test_the_migrations_go_down_and_up_again` puede bajar a `base`
en los tres motores.
