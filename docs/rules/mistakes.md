# Errores ya cometidos

Se lee antes de mover, renombrar o partir algo. Aquí va cada trampa que ya costó una sesión o dejó
pasar un defecto en silencio, para que nadie la pague dos veces. **Una trampa entra en la misma
sesión en que se encuentra.**

No es el backlog: allí va lo que está mal y hay que arreglar; aquí, lo que no se ve venir aunque
todo esté bien. Las trampas propias de Mateu están en [backoffice.md](backoffice.md).

## Formato de una entrada

```markdown
## <La trampa, como afirmación>

**Qué pasó** (fecha, MR o paso): en dos líneas.
**Por qué no avisa:** qué hace que pase los tests o import-linter.
**Qué hacer:** la comprobación concreta antes de repetir el gesto.
```

## Generales

## Cuenta quién lo usa; no te fíes de «su único uso»

**Qué hacer:** antes de mover, renombrar o cambiar la firma de algo exportado, busca todos sus
usos en `app/`, `tests/`, `migrations/` y `docs/`, incluidos los nombres escritos como cadena:
rutas del backoffice, nombres de eventos (`cliponomicon.events.*`), órdenes del comando `app` y
claves de ajustes.

## Una carpeta sin `__init__.py` no existe para import-linter

**Qué pasó:** las normas se comprueban sobre paquetes; una carpeta nueva de `app/` sin
`__init__.py` queda fuera de todas.
**Por qué no avisa:** `lint-imports` pasa, porque no ve los imports de esa carpeta.
**Qué hacer:** al crear una carpeta en `app/`, crea su `__init__.py` en el mismo commit.

## La longitud avisa de que hay que mirar, no de que hay que partir

**Qué hacer:** pasado de unas 300 líneas, cuenta cuántas responsabilidades nombra el fichero y
parte por esa respuesta, o déjalo como está a propósito. Partir por tamaño reparte una
responsabilidad en dos ficheros.
