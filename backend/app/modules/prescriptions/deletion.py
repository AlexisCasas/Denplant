"""Preserve immutable prescriptions during patient deletion."""

from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import Prescription


async def on_patient_permanent_delete(data: dict, *, db: AsyncSession) -> None:
    if data.get("phase") != "preflight":
        return
    protected = await db.scalar(
        select(Prescription.id)
        .where(
            Prescription.clinic_id == UUID(data["clinic_id"]),
            Prescription.patient_id == UUID(data["patient_id"]),
        )
        .limit(1)
    )
    if protected is not None:
        raise HTTPException(409, detail="El paciente tiene recetas médicas protegidas.")
