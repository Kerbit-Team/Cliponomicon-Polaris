# Errores ya cometidos

Se lee antes de mover, renombrar o partir algo. Aquí va cada trampa que ya costó una sesión o dejó
pasar un defecto en silencio, para que nadie la pague dos veces. **Una trampa entra en la misma
sesión en que se encuentra.**

No son los [hallazgos](../notes/findings/README.md): allí va lo que está mal y hay que arreglar;
aquí, lo que no se ve venir aunque todo esté bien. Las trampas propias de Mateu están en [backoffice.md](backoffice.md).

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

## Mover un bloque de código puede dejar métodos anidados

**Qué pasó** (paso 0.5): al sacar `get_video_model` quedó en mitad de un repositorio y los métodos
de detrás quedaron dentro de él.
**Por qué no avisa:** los tests usan fakes y no llaman a esos métodos; lo vio una prueba con SQLite.
**Qué hacer:** tras mover código, comprueba con un script que no se ha perdido ningún método
respecto al commit anterior y que ninguno quedó anidado; los tests `db` cubren el repositorio real.

## Una migración con procesos viejos vivos rompe sus escrituras

**Qué pasó** (1.5d, B-125): `worker_events.created_at` dejó de tener valor por defecto en la base;
el worker con el código viejo, aún vivo, no pudo escribir su evento de apagado.
**Por qué no avisa:** `record_worker_event_safely` atrapa el error y los tests usan el código nuevo.
**Qué hacer:** si una migración quita un valor por defecto o una columna que el código viejo usa,
migrar y reiniciar todos los procesos a la vez, y decirlo en
[release-v2.md](../notes/release-v2.md).

## Los contextvars de una dependencia síncrona no llegan a la ruta

**Qué pasó** (1.5a, B-126): lo que una dependencia síncrona de FastAPI pone en un contextvar no se
ve en la ruta, porque se ejecutan en otro hilo con una copia del contexto. Los logs salían con
`user_id=-`.
**Por qué no avisa:** dentro de la dependencia el valor está; los tests HTTP no miran los logs.
**Qué hacer:** lo que se comparte por petición va en un objeto abierto por el middleware
(`RequestUser`, `open_request_user`), no en un contextvar suelto.

## Un script de limpieza puede borrar datos reales

**Qué pasó** (1.7a): al limpiar los datos de una prueba en Docker se borró también el flujo real de
la purga programada, que se había lanzado ese día.
**Por qué no avisa:** el stack de desarrollo mezcla datos reales y de prueba en las mismas tablas.
**Qué hacer:** un script de limpieza borra solo lo que la prueba creó (por id o por los clips de
prueba), nunca «todo lo de hoy» ni tablas enteras.

## Un clip de prueba de 1 segundo siempre falla

**Qué pasó** (1.5d, B-128): la miniatura se saca en el segundo 1, así que un clip de 1 s falla
siempre en el procesado.
**Por qué no avisa:** el error parece del código que se está probando.
**Qué hacer:** para probar el procesado, usa clips de 3 s o más.

## `MateuTest` no ve lo que falla en el navegador

**Qué pasó** (1.3c-2, B-121): las acciones de barra se perdían en el navegador con Mateu 3.0.6, y
los tests con `MateuTest` pasaban.
**Por qué no avisa:** `MateuTest` habla con la API de Mateu, no con el renderizador.
**Qué hacer:** una pantalla nueva se prueba además en un navegador real
([backoffice.md](backoffice.md)).

## La longitud avisa de que hay que mirar, no de que hay que partir

**Qué hacer:** pasado de unas 300 líneas, cuenta cuántas responsabilidades nombra el fichero y
parte por esa respuesta, o déjalo como está a propósito. Partir por tamaño reparte una
responsabilidad en dos ficheros.
