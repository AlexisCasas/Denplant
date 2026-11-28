# DenPlant DP-33-FIX.2 — reconciliación de migraciones

## Evidencia y alcance (2026-11-28)

PROD-AUDIT-01, informe de Claude Code: backend activo verificado por contenido
en `9eb5320`; la base productiva registra `0007` y `ag_0008`, ausentes
del código en main. El frontend compilado no tiene procedencia verificable.
El PR #31 (FIX.1), commit `fc39c864`, obtuvo 10/10 checks en la ejecución
[46190185031](https://github.com/AlexisCasas/Denplant/actions/runs/46190185031).
Este incremento se apila sobre ese commit, sin merge ni despliegue.

## Recuperación selectiva

Fuente histórica: commit
[4f29cfb](https://github.com/AlexisCasas/Denplant/commit/4f29cfb0c189b2f4ec0b47300a141808247ca9bc).
Se recuperan solo las dos revisiones, conservando IDs, ascendencia, depends_on,
columnas, índices, defaults, FKs y downgrade. El formato Python se adapta
sin cambiar las operaciones DDL. No se recupera el resto de la rama.

| Revisión | Padre | Tabla | Consideración |
| --- | --- | --- | --- |
| 0007 | 0006 | clinical_audit_events | depends_on pat_0001; patient_id no es FK |
| ag_0008 | ag_0007 | appointment_professional_events | appointment_id FK RESTRICT |

Las tablas históricas no tienen modelos ORM ni productores en la rama fuente
revisada. FIX.2 restaura el grafo, no activa funcionalidades ni añade
manejadores de borrado. La auditoría clínica no adquiere una nueva garantía
de inmutabilidad por esta recuperación: el DDL original no declara triggers.
La FK restrictiva de agenda queda para el tratamiento explícito en FIX.3.

## Validación y gate de producción

- CI: resolver cabezas y objetivos de arranque; crear las tablas en una BD
  desechable, verificar columnas, ejecutar current y un segundo upgrade heads,
  y conservar la regresión de reconstrucción.
- Antes de cualquier deploy: Claude Code debe cotejar el esquema físico de
  ambas tablas, constraints, índices, defaults y revisiones aplicadas con
  las recuperadas. No basta con que los IDs coincidan.
- Ensayar sobre una copia aislada y anonimizada; verificar current y plan
  de upgrade por módulos instalados sin reinstalar Copilot, Verifactu ni
  WhatsApp Kapso. Nunca ejecutar upgrade heads sobre producción.
- core_module.applied_revision sigue desfasado según PROD-AUDIT-01.
  Conciliar solo tras identificar el contrato de ese campo y comparar
  instalación, historial, esquema y heads; no editarlo manualmente aquí.
- Mantener RUN_MIGRATIONS=0 en producción. No stamp, downgrade,
  upgrade, cambios de estado de módulos, ni escrituras en la BD productiva.
- Conservar imágenes y respaldos y exigir autorización independiente de deploy.

FIX.3: resolver NTS, recetas y dependencias restrictivas de agenda con
política de retención aprobada, mensajes específicos y pruebas de atomicidad.

Estado: implementación de repositorio; CI y auditoría física de staging
pendientes. No equivale a homologación operativa de la VPS.
