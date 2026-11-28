"""Prescriptions — the module contract: manifest, permissions, tools, routes."""

import pytest

from app.core.auth.permissions import has_permission
from app.core.events import EventType
from app.core.plugins.loader import discover_modules
from app.modules.prescriptions import PrescriptionsModule
from app.modules.prescriptions.router import router


@pytest.fixture(scope="module")
def module() -> PrescriptionsModule:
    found = {m.name: m for m in discover_modules()}
    assert "prescriptions" in found, "the module is not discovered"
    return found["prescriptions"]  # type: ignore[return-value]


def test_the_manifest_is_valid_and_deliberate(module) -> None:
    manifest = module.get_manifest()
    assert manifest.name == "prescriptions"
    assert manifest.category.value == "official"
    assert manifest.depends == ("patients",)
    # Installed by default, and never removable: uninstalling would destroy
    # legal clinical documents.
    assert manifest.installable is True
    assert manifest.auto_install is True
    assert manifest.removable is False
    assert manifest.role_permissions


def test_it_ships_a_read_only_frontend_layer_with_no_navigation(module) -> None:
    # Phase C: a layer that fills the Clinical tab's slot, not a top-level page.
    frontend = module.get_manifest().frontend
    assert frontend == {"layer_path": "frontend", "navigation": []}


def test_it_declares_exactly_three_permissions(module) -> None:
    assert module.get_permissions() == ["read", "prescribe", "void"]


def test_only_a_dentist_is_granted_anything(module) -> None:
    grants = module.get_manifest().role_permissions
    assert set(grants) == {"admin", "dentist"}
    assert set(grants["dentist"]) == {"read", "prescribe", "void"}
    for role in ("hygienist", "assistant", "receptionist"):
        assert role not in grants
        for permission in ("read", "prescribe", "void"):
            assert not has_permission(role, f"prescriptions.{permission}"), (role, permission)


def test_the_dentist_holds_all_three_permissions() -> None:
    for permission in ("read", "prescribe", "void"):
        assert has_permission("dentist", f"prescriptions.{permission}")


def test_the_admin_wildcard_matches_prescribe_which_is_why_the_service_checks_the_role() -> None:
    # The core role table grants admin "*". The permission therefore cannot say
    # "not an admin": PrescriptionService.require_eligible_prescriber does.
    assert has_permission("admin", "prescriptions.prescribe")


def test_it_exposes_no_ai_tools_and_only_deletion_preflight(module) -> None:
    assert module.get_tools() == []
    assert set(module.get_event_handlers()) == {EventType.PATIENT_PERMANENT_DELETE_REQUESTED}


def test_the_router_only_deletes_private_favorite_shortcuts() -> None:
    routes = [
        (path, method)
        for route in router.routes
        for path in [route.path]
        for method in getattr(route, "methods", set())
    ]
    assert all(method not in {"PUT", "PATCH"} for _, method in routes)
    assert [(path, method) for path, method in routes if method == "DELETE"] == [
        ("/medication-favorites/{favorite_id}", "DELETE")
    ]


def test_the_models_are_prescription_tables_only(module) -> None:
    assert {m.__tablename__ for m in module.get_models()} == {
        "prescriptions",
        "prescription_items",
        "prescription_counters",
        "prescription_medications",
        "prescription_medication_favorites",
    }
