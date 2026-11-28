---
module: patients
last_verified_commit: 9c3d135
---

# Pacientes

El módulo de pacientes gestiona los registros de identidad de las
personas que atiende tu clínica: nombre, datos de contacto, demografía
y estado del ciclo de vida. Casi todos los demás módulos de DentalPin
enlazan con un paciente.

## Pantallas

- [Listado de pacientes](./screens/list.md) — buscar, navegar y crear
  pacientes.
- [Ficha del paciente](./screens/detail.md) — vista de un único
  paciente: tarjeta de identidad, datos extendidos y acciones que
  aportan otros módulos (recalls, fotos, planes de tratamiento, …).

## Referencia rápida

| Acción | Permiso requerido |
|--------|-------------------|
| Navegar pacientes | `patients.read` |
| Crear o editar un paciente | `patients.write` |
| Archivar un paciente (borrado lógico) | `patients.write` |
| Desarchivar un paciente | `patients.write` |
| Eliminar definitivamente un paciente archivado | `patients.delete_permanent` |

Archivar oculta al paciente del listado y la búsqueda por defecto, sin
borrar sus datos. Desde la ficha archivada puede desarchivarse. La
eliminación definitiva solo está disponible tras archivar, requiere una
confirmación explícita y borra los datos relacionados que sea seguro
eliminar. Los documentos fiscales y facturas emitidas no se eliminan:
si existen, el sistema rechaza la operación y conserva el paciente
archivado.

## Módulos relacionados

- **Recalls** — programa la próxima fecha de contacto del paciente.
  Activa el botón "Programar recall" en la ficha.
- **Planes de tratamiento** — vincula planes y presupuestos al
  paciente.
- **Multimedia / fotos** — adjunta archivos y fotografía clínica al
  paciente (o a entidades que pertenecen al paciente).
- **Agenda** — agenda citas para el paciente.

Para instrucciones paso a paso, sigue las guías por pantalla.
