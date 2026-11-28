"""HTTP/RBAC coverage for the DP-33 patient lifecycle endpoints."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership, User
from app.core.auth.service import create_access_token, hash_password
from app.modules.agenda.models import Appointment, AppointmentProfessionalEvent
from app.modules.billing.models import Invoice
from app.modules.budget.models import Budget
from app.modules.clinical_notes.models import ClinicalNote
from app.modules.media.models import Document, MediaAttachment, MediaPurgeOutbox
from app.modules.notifications.models import CommunicationMessage, NotificationPreference
from app.modules.odontogram.models import OdontogramHistory, ToothRecord, Treatment
from app.modules.odontogram.nts.models import NtsOdontogramRecord
from app.modules.patient_timeline.models import PatientTimeline
from app.modules.patients.models import Patient, PatientPermanentDeletionAudit
from app.modules.patients_clinical.models import (
    Allergy,
    EmergencyContact,
    LegalGuardian,
    MedicalContext,
    Medication,
    SurgicalHistory,
    SystemicDisease,
)
from app.modules.payments.models import PatientEarnedEntry, Payment
from app.modules.periodontogram.models import PeriodontogramSnapshot
from app.modules.prescriptions.models import Prescription
from app.modules.recalls.models import Recall
from app.modules.treatment_plan.models import TreatmentPlan


async def _headers(db: AsyncSession, clinic: Clinic, role: str) -> dict[str, str]:
    user = User(
        email=f"{role}-{uuid4()}@example.test",
        password_hash=hash_password("TestPass1234"),
        first_name=role,
        last_name="DP33",
    )
    db.add(user)
    await db.flush()
    db.add(ClinicMembership(id=uuid4(), user_id=user.id, clinic_id=clinic.id, role=role))
    await db.commit()
    return {
        "Authorization": f"Bearer {create_access_token(user.id, token_version=user.token_version)}"
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("role", "expected"),
    [
        ("admin", 204),
        ("dentist", 204),
        ("assistant", 403),
        ("receptionist", 403),
        ("hygienist", 403),
    ],
)
async def test_permanent_delete_rbac_http(
    client: AsyncClient,
    db_session: AsyncSession,
    test_clinic: Clinic,
    test_patient: Patient,
    role: str,
    expected: int,
) -> None:
    headers = await _headers(db_session, test_clinic, role)
    test_patient.status = "archived"
    await db_session.commit()
    response = await client.request(
        "DELETE",
        f"/api/v1/patients/{test_patient.id}/permanent",
        json={"confirmation": "ELIMINAR"},
        headers=headers,
    )
    assert response.status_code == expected
    if expected == 403:
        assert await db_session.get(Patient, test_patient.id) is not None


@pytest.mark.asyncio
async def test_active_patient_cannot_be_permanently_deleted_http(
    client: AsyncClient,
    db_session: AsyncSession,
    test_clinic: Clinic,
    test_patient: Patient,
) -> None:
    patient_id = test_patient.id
    headers = await _headers(db_session, test_clinic, "admin")
    response = await client.request(
        "DELETE",
        f"/api/v1/patients/{patient_id}/permanent",
        json={"confirmation": "ELIMINAR"},
        headers=headers,
    )
    assert response.status_code == 409
    message = "Archive the patient before permanently deleting their data."
    assert response.json()["message"] == message
    assert response.json()["errors"] == [message]
    assert (
        await db_session.scalar(select(Patient.status).where(Patient.id == patient_id)) == "active"
    )
    assert (
        await db_session.scalar(
            select(PatientPermanentDeletionAudit.id).where(
                PatientPermanentDeletionAudit.old_patient_id == patient_id
            )
        )
        is None
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("confirmation", ["eliminar", " ELIMINAR", "ELIMINAR ", ""])
async def test_permanent_delete_requires_exact_confirmation_http(
    client: AsyncClient,
    db_session: AsyncSession,
    test_clinic: Clinic,
    test_patient: Patient,
    confirmation: str,
) -> None:
    response = await client.request(
        "DELETE",
        f"/api/v1/patients/{test_patient.id}/permanent",
        json={"confirmation": confirmation},
        headers=await _headers(db_session, test_clinic, "admin"),
    )
    assert response.status_code == 422
    assert await db_session.get(Patient, test_patient.id) is not None


@pytest.mark.asyncio
async def test_restore_http_permissions_state_and_clinic_isolation(
    client: AsyncClient,
    db_session: AsyncSession,
    test_clinic: Clinic,
    test_patient: Patient,
) -> None:
    admin = await _headers(db_session, test_clinic, "admin")
    assert (
        await client.delete(f"/api/v1/patients/{test_patient.id}", headers=admin)
    ).status_code == 204
    assert (
        await client.post(f"/api/v1/patients/{test_patient.id}/restore", headers=admin)
    ).status_code == 200
    assert (
        await client.post(f"/api/v1/patients/{test_patient.id}/restore", headers=admin)
    ).status_code == 409

    test_patient.status = "archived"
    other = Clinic(id=uuid4(), name="Other", tax_id="B87654321", address={})
    db_session.add(other)
    await db_session.commit()
    other_admin = await _headers(db_session, other, "admin")
    assert (
        await client.post(f"/api/v1/patients/{test_patient.id}/restore", headers=other_admin)
    ).status_code == 404
    assert (
        await client.request(
            "DELETE",
            f"/api/v1/patients/{test_patient.id}/permanent",
            json={"confirmation": "ELIMINAR"},
            headers=other_admin,
        )
    ).status_code == 404
    assert (
        await db_session.scalar(select(Patient.id).where(Patient.id == test_patient.id)) is not None
    )


@pytest.mark.asyncio
async def test_archived_patient_detail_http_keeps_clinic_scope_and_related_rows(
    client: AsyncClient,
    db_session: AsyncSession,
    test_clinic: Clinic,
    test_patient: Patient,
) -> None:
    """Archived patients remain readable by ID for restore, never cross-clinic."""
    admin = await _headers(db_session, test_clinic, "admin")
    related = PatientTimeline(
        clinic_id=test_clinic.id,
        patient_id=test_patient.id,
        event_type="qa.related",
        event_category="clinical",
        source_table="qa",
        source_id=uuid4(),
        title="QA related row",
        description=None,
        event_data=None,
        occurred_at=datetime.now(UTC),
        created_by=None,
    )
    db_session.add(related)
    await db_session.commit()

    for suffix in ("", "/extended"):
        response = await client.get(f"/api/v1/patients/{test_patient.id}{suffix}", headers=admin)
        assert response.status_code == 200, response.text
        assert response.json()["data"]["status"] == "active"

    assert (
        await client.delete(f"/api/v1/patients/{test_patient.id}", headers=admin)
    ).status_code == 204
    for suffix in ("", "/extended"):
        response = await client.get(f"/api/v1/patients/{test_patient.id}{suffix}", headers=admin)
        assert response.status_code == 200, response.text
        assert response.json()["data"]["status"] == "archived"

    other = Clinic(id=uuid4(), name="Other detail", tax_id="B87654322", address={})
    db_session.add(other)
    await db_session.commit()
    other_admin = await _headers(db_session, other, "admin")
    for suffix in ("", "/extended"):
        assert (
            await client.get(f"/api/v1/patients/{test_patient.id}{suffix}", headers=other_admin)
        ).status_code == 404
    assert (await client.get(f"/api/v1/patients/{uuid4()}", headers=admin)).status_code == 404

    assert (
        await client.post(f"/api/v1/patients/{test_patient.id}/restore", headers=admin)
    ).status_code == 200
    assert await db_session.scalar(
        select(PatientTimeline.id).where(PatientTimeline.id == related.id)
    )
    restored = await client.get(f"/api/v1/patients/{test_patient.id}/extended", headers=admin)
    assert restored.status_code == 200
    assert restored.json()["data"]["status"] == "active"


@pytest.mark.asyncio
async def test_archived_patient_detail_preserves_dentist_creator_scope_http(
    client: AsyncClient, db_session: AsyncSession, test_clinic: Clinic
) -> None:
    dentist = User(
        email=f"detail-dentist-{uuid4()}@example.test",
        password_hash=hash_password("TestPass1234"),
        first_name="Detail",
        last_name="Dentist",
    )
    other_dentist = User(
        email=f"detail-other-dentist-{uuid4()}@example.test",
        password_hash=hash_password("TestPass1234"),
        first_name="Other",
        last_name="Dentist",
    )
    db_session.add_all([dentist, other_dentist])
    await db_session.flush()
    db_session.add_all(
        [
            ClinicMembership(
                id=uuid4(), user_id=dentist.id, clinic_id=test_clinic.id, role="dentist"
            ),
            ClinicMembership(
                id=uuid4(), user_id=other_dentist.id, clinic_id=test_clinic.id, role="dentist"
            ),
        ]
    )
    mine = Patient(
        clinic_id=test_clinic.id,
        first_name="Mine",
        last_name="Archived",
        status="archived",
        created_by_user_id=dentist.id,
    )
    someone_elses = Patient(
        clinic_id=test_clinic.id,
        first_name="Other",
        last_name="Archived",
        status="archived",
        created_by_user_id=other_dentist.id,
    )
    db_session.add_all([mine, someone_elses])
    await db_session.commit()
    dentist_headers = {
        "Authorization": f"Bearer {create_access_token(dentist.id, token_version=dentist.token_version)}"
    }

    for suffix in ("", "/extended"):
        assert (
            await client.get(f"/api/v1/patients/{mine.id}{suffix}", headers=dentist_headers)
        ).status_code == 200
        assert (
            await client.get(
                f"/api/v1/patients/{someone_elses.id}{suffix}", headers=dentist_headers
            )
        ).status_code == 404


@pytest.mark.asyncio
async def test_restore_without_patients_write_is_forbidden_http(
    client: AsyncClient,
    db_session: AsyncSession,
    test_clinic: Clinic,
    test_patient: Patient,
) -> None:
    test_patient.status = "archived"
    await db_session.commit()
    response = await client.post(
        f"/api/v1/patients/{test_patient.id}/restore",
        headers=await _headers(db_session, test_clinic, "hygienist"),
    )
    assert response.status_code == 403
    assert (
        await db_session.scalar(select(Patient.status).where(Patient.id == test_patient.id))
        == "archived"
    )


@pytest.mark.asyncio
async def test_permanent_delete_http_removes_integral_patient_rows(
    client: AsyncClient,
    db_session: AsyncSession,
    test_clinic: Clinic,
    test_patient: Patient,
) -> None:
    """HTTP path deletes representative owned rows and queues media purge."""
    headers = await _headers(db_session, test_clinic, "admin")
    user_id = await db_session.scalar(select(User.id).limit(1))
    now = datetime.now(UTC)
    appointment = Appointment(
        clinic_id=test_clinic.id,
        patient_id=test_patient.id,
        professional_id=user_id,
        start_time=now,
        end_time=now + timedelta(minutes=30),
        status="scheduled",
    )
    treatment = Treatment(
        clinic_id=test_clinic.id,
        patient_id=test_patient.id,
        clinical_type="caries",
        scope="global_mouth",
        status="planned",
        recorded_at=now,
    )
    document = Document(
        clinic_id=test_clinic.id,
        patient_id=test_patient.id,
        document_type="other",
        title="QA",
        original_filename="qa.pdf",
        storage_path=f"qa/{uuid4()}.pdf",
        mime_type="application/pdf",
        file_size=1,
        uploaded_by=user_id,
    )
    db_session.add_all([appointment, treatment, document])
    await db_session.commit()
    patient_id = test_patient.id
    test_patient.status = "archived"
    await db_session.commit()
    response = await client.request(
        "DELETE",
        f"/api/v1/patients/{patient_id}/permanent",
        json={"confirmation": "ELIMINAR"},
        headers=headers,
    )
    assert response.status_code == 204
    assert await db_session.scalar(select(Patient.id).where(Patient.id == patient_id)) is None
    assert (
        await db_session.scalar(select(Appointment.id).where(Appointment.id == appointment.id))
        is None
    )
    assert await db_session.scalar(select(Treatment.id).where(Treatment.id == treatment.id)) is None
    assert await db_session.scalar(select(Document.id).where(Document.id == document.id)) is None
    assert (
        await db_session.scalar(
            select(MediaPurgeOutbox.id).where(MediaPurgeOutbox.patient_id == patient_id)
        )
        is not None
    )


@pytest.mark.asyncio
async def test_permanent_delete_http_removes_fk_batch_one(
    client: AsyncClient, db_session: AsyncSession, test_clinic: Clinic, test_patient: Patient
) -> None:
    headers = await _headers(db_session, test_clinic, "admin")
    user_id = await db_session.scalar(select(User.id).limit(1))
    now = datetime.now(UTC)
    rows = [
        Appointment(
            clinic_id=test_clinic.id,
            patient_id=test_patient.id,
            professional_id=user_id,
            start_time=now,
            end_time=now + timedelta(minutes=30),
            status="scheduled",
        ),
        Budget(
            clinic_id=test_clinic.id,
            patient_id=test_patient.id,
            budget_number=f"QA-{uuid4()}",
            version=1,
            status="draft",
            valid_from=now.date(),
            created_by=user_id,
            subtotal=0,
            total_discount=0,
            total_tax=0,
            total=0,
        ),
        CommunicationMessage(
            clinic_id=test_clinic.id,
            patient_id=test_patient.id,
            to_address="qa@example.test",
            template_key="qa",
            status="pending",
        ),
        Document(
            clinic_id=test_clinic.id,
            patient_id=test_patient.id,
            document_type="other",
            title="QA",
            original_filename="qa.pdf",
            storage_path=f"qa/{uuid4()}.pdf",
            mime_type="application/pdf",
            file_size=1,
            uploaded_by=user_id,
        ),
        Invoice(
            clinic_id=test_clinic.id, patient_id=test_patient.id, status="draft", created_by=user_id
        ),
        NotificationPreference(clinic_id=test_clinic.id, patient_id=test_patient.id),
    ]
    db_session.add_all(rows)
    await db_session.commit()
    patient_id = test_patient.id
    models = (Appointment, Budget, CommunicationMessage, Document, Invoice, NotificationPreference)
    for model in models:
        assert await db_session.scalar(select(model.id).where(model.patient_id == patient_id))
    test_patient.status = "archived"
    await db_session.commit()
    response = await client.request(
        "DELETE",
        f"/api/v1/patients/{patient_id}/permanent",
        json={"confirmation": "ELIMINAR"},
        headers=headers,
    )
    assert response.status_code == 204
    for model in models:
        assert (
            await db_session.scalar(select(model.id).where(model.patient_id == patient_id)) is None
        )


@pytest.mark.asyncio
async def test_permanent_delete_http_removes_fk_batch_two(
    client: AsyncClient, db_session: AsyncSession, test_clinic: Clinic, test_patient: Patient
) -> None:
    headers = await _headers(db_session, test_clinic, "admin")
    user_id = await db_session.scalar(select(User.id).limit(1))
    now = datetime.now(UTC)
    treatment_id = uuid4()
    rows = [
        OdontogramHistory(
            clinic_id=test_clinic.id,
            patient_id=test_patient.id,
            tooth_number=11,
            change_type="qa",
            changed_by=user_id,
            changed_at=now,
        ),
        PatientEarnedEntry(
            clinic_id=test_clinic.id,
            patient_id=test_patient.id,
            treatment_id=treatment_id,
            amount=1,
            performed_at=now,
            source_event="qa",
        ),
        PatientTimeline(
            clinic_id=test_clinic.id,
            patient_id=test_patient.id,
            event_type="qa",
            event_category="qa",
            source_table="qa",
            source_id=uuid4(),
            title="QA",
            occurred_at=now,
        ),
        Allergy(clinic_id=test_clinic.id, patient_id=test_patient.id, name="QA"),
        EmergencyContact(
            clinic_id=test_clinic.id, patient_id=test_patient.id, name="QA", phone="+34000000000"
        ),
        LegalGuardian(
            clinic_id=test_clinic.id,
            patient_id=test_patient.id,
            name="QA",
            relationship="parent",
            phone="+34000000001",
        ),
    ]
    db_session.add_all(rows)
    await db_session.commit()
    patient_id = test_patient.id
    models = (
        OdontogramHistory,
        PatientEarnedEntry,
        PatientTimeline,
        Allergy,
        EmergencyContact,
        LegalGuardian,
    )
    for model in models:
        assert await db_session.scalar(
            select(model.patient_id).where(model.patient_id == patient_id)
        )
    test_patient.status = "archived"
    await db_session.commit()
    response = await client.request(
        "DELETE",
        f"/api/v1/patients/{patient_id}/permanent",
        json={"confirmation": "ELIMINAR"},
        headers=headers,
    )
    assert response.status_code == 204
    for model in models:
        assert (
            await db_session.scalar(select(model.patient_id).where(model.patient_id == patient_id))
            is None
        )


@pytest.mark.asyncio
async def test_permanent_delete_http_removes_fk_batch_three(
    client: AsyncClient, db_session: AsyncSession, test_clinic: Clinic, test_patient: Patient
) -> None:
    headers = await _headers(db_session, test_clinic, "admin")
    user_id = await db_session.scalar(select(User.id).limit(1))
    now = datetime.now(UTC)
    rows = [
        MedicalContext(clinic_id=test_clinic.id, patient_id=test_patient.id),
        Medication(clinic_id=test_clinic.id, patient_id=test_patient.id, name="QA"),
        SurgicalHistory(clinic_id=test_clinic.id, patient_id=test_patient.id, procedure="QA"),
        SystemicDisease(clinic_id=test_clinic.id, patient_id=test_patient.id, name="QA"),
        Payment(
            clinic_id=test_clinic.id,
            patient_id=test_patient.id,
            amount=1,
            currency="EUR",
            method="cash",
            payment_date=now.date(),
            recorded_by=user_id,
        ),
        PeriodontogramSnapshot(
            clinic_id=test_clinic.id,
            patient_id=test_patient.id,
            status="draft",
            recorded_at=now,
            recorded_by=user_id,
        ),
    ]
    db_session.add_all(rows)
    await db_session.commit()
    patient_id = test_patient.id
    models = (
        MedicalContext,
        Medication,
        SurgicalHistory,
        SystemicDisease,
        Payment,
        PeriodontogramSnapshot,
    )
    for model in models:
        assert await db_session.scalar(
            select(model.patient_id).where(model.patient_id == patient_id)
        )
    test_patient.status = "archived"
    await db_session.commit()
    response = await client.request(
        "DELETE",
        f"/api/v1/patients/{patient_id}/permanent",
        json={"confirmation": "ELIMINAR"},
        headers=headers,
    )
    assert response.status_code == 204
    for model in models:
        assert (
            await db_session.scalar(select(model.patient_id).where(model.patient_id == patient_id))
            is None
        )


@pytest.mark.asyncio
async def test_permanent_delete_http_removes_fk_batch_four(
    client: AsyncClient, db_session: AsyncSession, test_clinic: Clinic, test_patient: Patient
) -> None:
    headers = await _headers(db_session, test_clinic, "admin")
    user_id = await db_session.scalar(select(User.id).limit(1))
    now = datetime.now(UTC)
    rows = [
        Recall(
            clinic_id=test_clinic.id,
            patient_id=test_patient.id,
            due_month=now.date().replace(day=1),
            reason="checkup",
        ),
        ToothRecord(
            clinic_id=test_clinic.id,
            patient_id=test_patient.id,
            tooth_number=11,
            tooth_type="permanent",
        ),
        TreatmentPlan(
            clinic_id=test_clinic.id,
            patient_id=test_patient.id,
            plan_number=f"QA-{uuid4()}",
            status="draft",
            created_by=user_id,
        ),
        Treatment(
            clinic_id=test_clinic.id,
            patient_id=test_patient.id,
            clinical_type="caries",
            scope="global_mouth",
            status="planned",
            recorded_at=now,
        ),
    ]
    db_session.add_all(rows)
    await db_session.commit()
    patient_id = test_patient.id
    models = (Recall, ToothRecord, TreatmentPlan, Treatment)
    for model in models:
        assert await db_session.scalar(
            select(model.patient_id).where(model.patient_id == patient_id)
        )
    test_patient.status = "archived"
    await db_session.commit()
    response = await client.request(
        "DELETE",
        f"/api/v1/patients/{patient_id}/permanent",
        json={"confirmation": "ELIMINAR"},
        headers=headers,
    )
    assert response.status_code == 204
    for model in models:
        assert (
            await db_session.scalar(select(model.patient_id).where(model.patient_id == patient_id))
            is None
        )


@pytest.mark.asyncio
async def test_permanent_delete_http_removes_polymorphic_owners(
    client: AsyncClient, db_session: AsyncSession, test_clinic: Clinic, test_patient: Patient
) -> None:
    headers = await _headers(db_session, test_clinic, "admin")
    user_id = await db_session.scalar(select(User.id).limit(1))
    now = datetime.now(UTC)
    appointment = Appointment(
        clinic_id=test_clinic.id,
        patient_id=test_patient.id,
        professional_id=user_id,
        start_time=now,
        end_time=now + timedelta(minutes=30),
        status="scheduled",
    )
    treatment = Treatment(
        clinic_id=test_clinic.id,
        patient_id=test_patient.id,
        clinical_type="caries",
        scope="global_mouth",
        status="planned",
        recorded_at=now,
    )
    plan = TreatmentPlan(
        clinic_id=test_clinic.id,
        patient_id=test_patient.id,
        plan_number=f"QA-{uuid4()}",
        status="draft",
        created_by=user_id,
    )
    document = Document(
        clinic_id=test_clinic.id,
        patient_id=test_patient.id,
        document_type="other",
        title="QA",
        original_filename="qa.pdf",
        storage_path=f"qa/{uuid4()}.pdf",
        mime_type="application/pdf",
        file_size=1,
        uploaded_by=user_id,
    )
    db_session.add_all([appointment, treatment, plan, document])
    await db_session.flush()
    notes = [
        ClinicalNote(
            clinic_id=test_clinic.id,
            note_type="administrative",
            owner_type="patient",
            owner_id=test_patient.id,
            body="qa",
            author_id=user_id,
        ),
        ClinicalNote(
            clinic_id=test_clinic.id,
            note_type="appointment_clinical",
            owner_type="appointment",
            owner_id=appointment.id,
            body="qa",
            author_id=user_id,
        ),
        ClinicalNote(
            clinic_id=test_clinic.id,
            note_type="treatment",
            owner_type="treatment",
            owner_id=treatment.id,
            body="qa",
            author_id=user_id,
        ),
        ClinicalNote(
            clinic_id=test_clinic.id,
            note_type="treatment_plan",
            owner_type="plan",
            owner_id=plan.id,
            body="qa",
            author_id=user_id,
        ),
    ]
    attachment = MediaAttachment(
        clinic_id=test_clinic.id,
        document_id=document.id,
        owner_type="patient",
        owner_id=test_patient.id,
    )
    db_session.add_all([*notes, attachment])
    await db_session.commit()
    owner_ids = (test_patient.id, appointment.id, treatment.id, plan.id)
    assert await db_session.scalar(
        select(ClinicalNote.id).where(ClinicalNote.owner_id.in_(owner_ids))
    )
    assert await db_session.scalar(
        select(MediaAttachment.id).where(MediaAttachment.document_id == document.id)
    )
    test_patient.status = "archived"
    await db_session.commit()
    response = await client.request(
        "DELETE",
        f"/api/v1/patients/{test_patient.id}/permanent",
        json={"confirmation": "ELIMINAR"},
        headers=headers,
    )
    assert response.status_code == 204
    assert (
        await db_session.scalar(select(ClinicalNote.id).where(ClinicalNote.owner_id.in_(owner_ids)))
        is None
    )
    assert (
        await db_session.scalar(
            select(MediaAttachment.id).where(MediaAttachment.document_id == document.id)
        )
        is None
    )


@pytest.mark.asyncio
async def test_cross_clinic_lifecycle_attempts_leave_related_rows_intact(
    client: AsyncClient, db_session: AsyncSession, test_clinic: Clinic, test_patient: Patient
) -> None:
    other = Clinic(id=uuid4(), name="Other QA", tax_id="B87654321", address={})
    db_session.add(other)
    await db_session.commit()
    headers = await _headers(db_session, test_clinic, "admin")
    user_id = await db_session.scalar(select(User.id).limit(1))
    patient = Patient(clinic_id=other.id, first_name="Other", last_name="Patient")
    db_session.add(patient)
    await db_session.flush()
    now = datetime.now(UTC)
    appointment = Appointment(
        clinic_id=other.id,
        patient_id=patient.id,
        professional_id=user_id,
        start_time=now,
        end_time=now + timedelta(minutes=30),
        status="scheduled",
    )
    treatment = Treatment(
        clinic_id=other.id,
        patient_id=patient.id,
        clinical_type="caries",
        scope="global_mouth",
        status="planned",
        recorded_at=now,
    )
    plan = TreatmentPlan(
        clinic_id=other.id,
        patient_id=patient.id,
        plan_number=f"QA-{uuid4()}",
        status="draft",
        created_by=user_id,
    )
    recall = Recall(
        clinic_id=other.id,
        patient_id=patient.id,
        due_month=now.date().replace(day=1),
        reason="checkup",
    )
    document = Document(
        clinic_id=other.id,
        patient_id=patient.id,
        document_type="other",
        title="QA",
        original_filename="qa.pdf",
        storage_path=f"qa/{uuid4()}.pdf",
        mime_type="application/pdf",
        file_size=1,
        uploaded_by=user_id,
    )
    db_session.add_all([appointment, treatment, plan, recall, document])
    await db_session.flush()
    attachment = MediaAttachment(
        clinic_id=other.id, document_id=document.id, owner_type="patient", owner_id=patient.id
    )
    note = ClinicalNote(
        clinic_id=other.id,
        note_type="administrative",
        owner_type="patient",
        owner_id=patient.id,
        body="qa",
        author_id=user_id,
    )
    db_session.add_all([attachment, note])
    await db_session.commit()
    models = (
        Patient,
        Appointment,
        Treatment,
        TreatmentPlan,
        Recall,
        Document,
        MediaAttachment,
        ClinicalNote,
    )
    before = [
        await db_session.scalar(select(model.id).where(model.id == row_id))
        for model, row_id in zip(
            models,
            (
                patient.id,
                appointment.id,
                treatment.id,
                plan.id,
                recall.id,
                document.id,
                attachment.id,
                note.id,
            ),
            strict=True,
        )
    ]
    assert all(before)
    assert (
        await client.post(f"/api/v1/patients/{patient.id}/restore", headers=headers)
    ).status_code == 404
    assert (
        await client.request(
            "DELETE",
            f"/api/v1/patients/{patient.id}/permanent",
            json={"confirmation": "ELIMINAR"},
            headers=headers,
        )
    ).status_code == 404
    after = [
        await db_session.scalar(select(model.id).where(model.id == row_id))
        for model, row_id in zip(
            models,
            (
                patient.id,
                appointment.id,
                treatment.id,
                plan.id,
                recall.id,
                document.id,
                attachment.id,
                note.id,
            ),
            strict=True,
        )
    ]
    assert before == after
    assert (
        await db_session.scalar(
            select(MediaPurgeOutbox.id).where(MediaPurgeOutbox.patient_id == patient.id)
        )
        is None
    )

@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["draft", "finalized", "discarded", "issued", "voided", "agenda"])
async def test_protected_records_block_permanent_deletion(
    client: AsyncClient, db_session: AsyncSession, test_clinic: Clinic, test_patient: Patient
) -> None:
    headers = await _headers(db_session, test_clinic, "admin")
    actor = await db_session.scalar(select(User.id).limit(1))
    now = datetime.now(UTC)
    patient_id = test_patient.id
    clinic_id = test_clinic.id
    appointment = Appointment(
        clinic_id=clinic_id,
        patient_id=patient_id,
        professional_id=actor,
        start_time=now,
        end_time=now + timedelta(minutes=30),
        status="scheduled",
    )
    db_session.add(appointment)
    await db_session.flush()
    appointment_id = appointment.id
    if kind == "agenda":
        record = AppointmentProfessionalEvent(
            clinic_id=clinic_id,
            appointment_id=appointment_id,
            previous_professional_id=actor,
            new_professional_id=actor,
            changed_by_user_id=actor,
        )
        message = "El paciente tiene historial protegido de reasignación profesional."
    elif kind in {"issued", "voided"}:
        record = Prescription(
            clinic_id=clinic_id,
            patient_id=patient_id,
            prescriber_user_id=actor,
            number="RX-QA-1",
            sequence=1,
            year=now.year,
            issued_at=now,
            issue_date=now.date(),
            valid_until=now.date(),
            item_count=1,
            status="issued",
            patient_name_snapshot="QA",
            patient_date_of_birth_snapshot=now.date(),
            prescriber_name_snapshot="QA",
            prescriber_professional_id_snapshot="COP-QA",
            clinic_name_snapshot="QA",
            clinic_tax_id_snapshot="QA",
        )
        message = "El paciente tiene recetas médicas protegidas."
    else:
        record = NtsOdontogramRecord(
            clinic_id=clinic_id,
            patient_id=patient_id,
            norm_version="pe_nts_188_2022",
            stage="diagnosis",
            status=kind,
            version=1,
            recorded_at=now,
            recorded_by=actor,
        )
        if kind == "finalized":
            record.finalized_at = now
            record.finalized_by = actor
            record.content_hash = "a" * 64
            record.hash_algorithm = "sha256"
            record.canonicalization_version = 1
        elif kind == "discarded":
            record.discarded_at = now
            record.discarded_by = actor
            record.discard_reason = "QA"
        message = "El paciente tiene registros de odontograma NTS protegidos."
    db_session.add(record)
    await db_session.flush()
    if kind == "voided":
        record.status = "voided"
        record.voided_at = now
        record.voided_by = actor
        record.void_reason = "QA"
    test_patient.status = "archived"
    await db_session.commit()
    record_id = record.id
    model = type(record)
    response = await client.request(
        "DELETE",
        f"/api/v1/patients/{patient_id}/permanent",
        json={"confirmation": "ELIMINAR"},
        headers=headers,
    )
    assert response.status_code == 409, response.text
    assert response.json()["message"] == message
    assert await db_session.scalar(select(model.id).where(model.id == record_id)) == record_id
    assert (
        await db_session.scalar(select(Patient.status).where(Patient.id == patient_id)) == "archived"
    )
    assert (
        await db_session.scalar(select(Appointment.id).where(Appointment.id == appointment_id))
        == appointment_id
    )
    assert (
        await db_session.scalar(
            select(PatientPermanentDeletionAudit.id).where(
                PatientPermanentDeletionAudit.old_patient_id == patient_id
            )
        )
        is None
    )
