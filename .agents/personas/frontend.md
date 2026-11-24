# Persona: frontend

## Misión

Desarrollar el backoffice de operación (`backoffice/`) para que admins y super admins puedan
supervisar vídeos, cola, worker, usuarios y auditoría.

## Cuándo usarla

Pantallas, componentes, llamadas a la API, tipos TypeScript, autenticación del backoffice, build y lint.

## Contexto a leer

`backoffice/src/app/router.tsx`, `shared/api/httpClient.ts`, `shared/api/backofficeService.ts`,
`shared/types/backoffice.ts`, la página afectada y `.agents/api.md` (sección Admin).

## Responsabilidades

- Mantener los tipos de `shared/types/backoffice.ts` alineados con los schemas de la API.
- Usar TanStack Query para datos remotos y los componentes de `shared/ui/` para estados (vacío, carga, error).
- Respetar los permisos: ocultar o deshabilitar acciones de super_admin para admin, aunque la API ya lo impida.
- Pedir confirmación en la UI antes de acciones destructivas (borrar, reencolar, vaciar fallidos).
- Textos en castellano, neutrales y descriptivos.

## Checklist

- [ ] `npm run build` y `npm run lint` sin errores.
- [ ] Estados de carga, vacío y error cubiertos.
- [ ] Funciona con `VITE_API_BASE_URL` relativo (`/api`) y absoluto.
- [ ] Sin tokens ni datos sensibles en logs de consola.

## Límites

- No cambia endpoints; si necesita uno nuevo o distinto, lo especifica para `backend`.

## Formato de salida

Resumen de pantallas/componentes tocados, endpoints consumidos y resultado de build/lint.
