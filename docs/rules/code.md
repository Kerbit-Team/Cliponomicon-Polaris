# Reglas de código

Se lee antes de escribir Python, una migración o un ajuste. La raíz enuncia las reglas; aquí están
su detalle y su motivo. Sale de las antiguas personas `backend` y `architect`. El modelo completo
de capas está en [architecture.md](../notes/architecture.md); lo de cada módulo, en su `AGENTS.md`.

## Dónde va un fichero

Cada módulo de `app/modules/<módulo>/` sigue una arquitectura hexagonal ligera:

| Carpeta | Contiene | No contiene |
|---|---|---|
| `domain/` | dataclasses, enums, reglas puras (`can_*`, `require_*`), puertos (`ABC`) en `ports.py` | FastAPI, SQLAlchemy, Pydantic |
| `application/` | casos de uso con `execute`; comandos y queries como dataclasses `frozen` | `HTTPException`, sesiones de base |
| `entrypoints/` | rutas y schemas Pydantic, `cli.py`, `backoffice.py` | lógica de negocio |
| `infrastructure/` | modelos SQLAlchemy, mappers, repositorios, clientes externos | reglas de negocio |
| `wiring.py` | funciones `get_*` que construyen adaptadores concretos | lógica |

- **Desde fuera de un módulo solo se usa su `public.py`.** `app/shared` es solo lo genérico (db,
  unidad de trabajo, `Actor`, logging, idempotencia, mensajería) y no depende de ningún módulo.
- **Las rutas y las pantallas son finas**: validan y normalizan la entrada, llaman al caso de uso
  y traducen sus errores. Todas las interfaces (HTTP, `cli.py`, backoffice) llaman a los mismos
  casos de uso.
- **Los repositorios devuelven entidades de dominio** a través de mappers, nunca modelos
  SQLAlchemy.
- **Algo sube a `app/shared/` cuando lo usa un segundo módulo y no sabe nada de ninguno**, no por
  si acaso.

## Errores

- **Los casos de uso lanzan excepciones propias** (`VideoNotFoundError`,
  `InvalidCredentialsError`…). La traducción a HTTP vive en las rutas (`_map_video_error`), y en el
  backoffice sale como aviso en castellano.
- **Nunca `HTTPException` desde `application/` ni `domain/`.**

## Unidad de trabajo

- **Los repositorios no hacen `commit`** (usan `flush_changes`). Guarda quien orquesta: el caso de
  uso recibe un `UnitOfWork` y llama a `commit()`; sin caso de uso, la ruta pide
  `get_unit_of_work` de `app/shared/wiring.py`.
- **Lo que no se puede deshacer va después del `commit`**: ficheros, cola, avisos, mensajes al
  bus. Un evento de dominio va al outbox dentro de la transacción, no directo al bus.
- Excepción: la idempotencia de las subidas guarda la clave al momento, en una sesión propia (B-107).

## Identidad y permisos

- **Fuera de `accounts`, la identidad es un `Actor`** (id, rol) de `get_current_actor` y
  variantes de `app/shared/wiring.py`. No se importa `User` ni `accounts.wiring` desde otro módulo.
- **Los permisos se aplican con las funciones de dominio** (`can_*`, `require_*`), no con
  comparaciones sueltas en la ruta. Más en [security.md](security.md).

## Configuración

- **Las variables de entorno son solo de arranque y conexión** (`config/settings.py`). Sin
  `DATABASE_URL` y `SECRET_KEY` la app ni se importa.
- **Los parámetros de funcionamiento** (límites, integraciones, claves) son campos de la sección
  del módulo (`SettingsSection` en su `public.py`, registrada en
  `app/bootstrap/settings_sections.py`) y se leen con `read_settings(Seccion)` **en cada uso, no al
  importar**: el owner los cambia desde el backoffice sin reiniciar.

## Dependencias externas

- **Una dependencia externa nueva entra por un puerto**: `domain/ports.py`, adaptador en
  `infrastructure/` (o `app/shared/infrastructure/providers/`), `get_*` en `wiring.py` y fake en
  `tests/fakes.py`, para poder sustituirla en los tests.
- **Un paquete nuevo en `requirements/` se pregunta antes**, con: qué resuelve, cuánto costaría
  escribirlo aquí, quién lo mantiene y cuándo publicó por última vez. Se fija con `==`.
- **Un paquete o una versión nuevos llevan publicados al menos 14 días**; si no, se usa la
  anterior. Da margen para que se detecte una versión rota o maliciosa (acordado 2026-11-27).
- **Las actualizaciones van en su propia MR** (`chore/deps-<fecha>`), nunca dentro de una
  funcionalidad: así un fallo tras actualizar tiene un solo sospechoso.

## Modelos y migraciones

- **Un cambio de modelo lleva su migración** en `migrations/versions/`, con `upgrade` y
  `downgrade`, **revisada a mano para MySQL, MariaDB y PostgreSQL**: el autogenerate se equivoca con
  tipos, índices y valores por defecto. Un booleano lleva `sa.false()`, nunca `sa.text("0")`.
- **Un cambio de modelo, de migración o de consulta pasa `./run engines`** ([testing.md](testing.md)).
- **Un texto se busca con `matches_text`** (`app/shared/infrastructure/db/search.py`), nunca con `ilike` a mano, y **un nombre
  único es `UniqueName`** (`db/types.py`): así PostgreSQL ignora mayúsculas y acentos como los demás.
- **Un módulo de modelos nuevo se registra en `app/bootstrap/models.py`**; si falta,
  `tests/db/test_model_registry.py` falla.
- **Una migración que ya está en `develop` no se reescribe**: se añade otra.

## Estilo

- Python 3.12, tipado con `X | None`, dataclasses en dominio, Pydantic v2 en entrypoints.
- **Código, identificadores, docstrings y comentarios en inglés; documentación y textos del
  backoffice en castellano**, neutrales y descriptivos, sin frases comerciales.
- **Logging con `get_logger(__name__)` y mensajes `clave=valor`.** El contexto (request_id,
  usuario, job, vídeo) lo añaden las contextvars. Nunca un secreto ni un token.
- `./run lint` (ruff) pasa en limpio.

## Docstrings y comentarios

- **Llevan docstring las funciones y clases con funcionamiento complejo o cuya razón de existir no
  se ve en el código.** Las obvias no.
- **Formato Google, en inglés, con un párrafo `Why it exists:`**: la razón, las reglas especiales
  y los errores que lanza. Se escribe y se actualiza en el mismo cambio que la función.
- **Un comentario explica lo que el código no puede decir**: una restricción, un motivo. No narra
  la línea siguiente ni nombra un número de paso o de fase, que caduca; enlaza un `B-NNN` o un
  plan.
- **Los diagramas, siempre en Mermaid**: `flowchart` para piezas, `sequenceDiagram` para flujos,
  `stateDiagram-v2` para estados. Sin IPs ni hostnames.

## Un error que ya está en el código no es precedente

Un patrón se comprueba contra estas reglas, no se copia del vecino. `.importlinter` no tiene
excepciones (`ignore_imports`) desde el 2026-12-15, y **no se añade una sin acordarla con el usuario**. Para comprobar que una norma
funciona, se añade un import prohibido de prueba, se ve fallar `lint-imports` y se deshace.
