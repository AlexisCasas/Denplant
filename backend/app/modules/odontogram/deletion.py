"""DP-33 cleanup for odontogram-owned rows."""

from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import OdontogramHistory, ToothRecord, Treatment, TreatmentTooth
from .nts.models import NtsOdontogramRecord


async def on_patient_permanent_delete(data: dict, *, db: AsyncSession) -> None:
    phase = data.get("phase")
    if phase not in {"preflight", "odontogram"}:
        return
    clinic_id, patient_id = UUID(data["clinic_id"]), UUID(data["patient_id"])
    if phase == "preflight":
        protected = await db.scalar(
            select(NtsOdontogramRecord.id)
            .where(
                NtsOdontogramRecord.clinic_id == clinic_id,
                NtsOdontogramRecord.patient_id == patient_id,
            )
            .limit(1)
        )
        if protected is not None:
            raise HTTPException(
                409, detail="El paciente tiene registros de odontograma NTS protegidos."
            )
        return
    treatments = select(Treatment.id).where(
        Treatment.clinic_id == clinic_id, Treatment.patient_id == patient_id
    )
    await db.execute(delete(TreatmentTooth).where(TreatmentTooth.treatment_id.in_(treatments)))
    await db.execute(delete(Treatment).where(Treatment.id.in_(treatments)))
    await db.execute(
        delete(ToothRecord).where(
            ToothRecord.clinic_id == clinic_id, ToothRecord.patient_id == patient_id
        )
    )
    await db.execute(
        delete(OdontogramHistory).where(
            OdontogramHistory.clinic_id == clinic_id, OdontogramHistory.patient_id == patient_id
        )
    )
