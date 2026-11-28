"""DP-33 cleanup for appointment-owned patient data."""

from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import (
    Appointment,
    AppointmentCabinetEvent,
    AppointmentProfessionalEvent,
    AppointmentStatusEvent,
    AppointmentTreatment,
)


async def on_patient_permanent_delete(data: dict, *, db: AsyncSession) -> None:
    phase = data.get("phase")
    if phase not in {"preflight", "appointments"}:
        return
    clinic_id, patient_id = UUID(data["clinic_id"]), UUID(data["patient_id"])
    ids = select(Appointment.id).where(
        Appointment.clinic_id == clinic_id, Appointment.patient_id == patient_id
    )
    if phase == "preflight":
        # Lock appointments before inspecting dependent history, preventing
        # new FK references until the patient transaction finishes.
        await db.execute(ids.order_by(Appointment.id).with_for_update())
        protected = await db.scalar(
            select(AppointmentProfessionalEvent.id)
            .where(AppointmentProfessionalEvent.appointment_id.in_(ids))
            .limit(1)
        )
        if protected is not None:
            raise HTTPException(
                409, detail="El paciente tiene historial protegido de reasignación profesional."
            )
        return
    await db.execute(
        delete(AppointmentTreatment).where(AppointmentTreatment.appointment_id.in_(ids))
    )
    await db.execute(
        delete(AppointmentStatusEvent).where(AppointmentStatusEvent.appointment_id.in_(ids))
    )
    await db.execute(
        delete(AppointmentCabinetEvent).where(AppointmentCabinetEvent.appointment_id.in_(ids))
    )
    await db.execute(delete(Appointment).where(Appointment.id.in_(ids)))
