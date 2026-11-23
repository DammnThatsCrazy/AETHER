"""Suggested import mappings and the one-step accept.

The import panel proposes a mapping from the analyzer's column profile — a
saved tenant template for the same headers first, else the best-fitting starter
(contacts, orders, products, events) — and the visitor accepts it in one step.
These pin that every starter yields a mapping the validator accepts, that
unclaimed columns stay unmapped rather than guessed, that constant rules carry
the values a file never holds, and that accept saves the template, validates,
and only approves for a caller who may.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[2] / "services" / "api"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
os.environ.setdefault("AETHER_ENV", "local")

from ingestion.imports import service as svc  # noqa: E402
from ingestion.imports.contracts import FieldMapping, validate_field_mapping  # noqa: E402
from ingestion.imports.mapping import validate_mapping_fields  # noqa: E402
from ingestion.imports.suggest import STARTER_TEMPLATES, starter_mapping, suggest_mapping  # noqa: E402


def _cols(*spec: tuple[str, str]) -> list[dict]:
    return [{"name": n, "inferred_type": t, "sensitivity": "none"} for n, t in spec]


CONTACTS = _cols(("email", "email"), ("full_name", "string"), ("plan", "string"))
ORDERS = _cols(("order_id", "string"), ("total", "float"), ("created_at", "datetime"),
               ("customer_email", "email"), ("currency", "string"))
PRODUCTS = _cols(("sku", "string"), ("title", "string"), ("price", "float"))
EVENTS = _cols(("event", "string"), ("timestamp", "datetime"), ("user_id", "string"))


@pytest.mark.parametrize(("columns", "template"), [
    (CONTACTS, "starter:contacts"),
    (ORDERS, "starter:orders"),
    (PRODUCTS, "starter:products"),
    (EVENTS, "starter:events"),
])
def test_each_starter_is_picked_for_its_file_and_validates(columns, template):
    suggestion = suggest_mapping(columns)
    assert suggestion["source"] == "starter"
    assert suggestion["template"]["id"] == template
    fields = [FieldMapping(**f) for f in suggestion["fields"]]
    assert validate_mapping_fields(fields) == []
    assert {t["id"] for t in suggestion["starter_templates"]} == {t.template_id for t in STARTER_TEMPLATES}


def test_unclaimed_columns_stay_unmapped_and_unknown_files_get_no_guess():
    assert suggest_mapping(CONTACTS)["unmapped"] == ["plan"]
    blank = suggest_mapping(_cols(("foo", "string"), ("bar", "integer")))
    assert blank["source"] == "none" and blank["fields"] == []
    assert blank["unmapped"] == ["foo", "bar"]


def test_contacts_constants_type_the_entity_and_identifier():
    fields = suggest_mapping(CONTACTS)["fields"]
    constants = {(f["primitive"], f["target_field"]): f["constant"] for f in fields if f.get("constant")}
    assert constants == {("entity", "entity_type"): "person", ("identifier", "identifier_type"): "email"}
    by_target = {(f["primitive"], f["target_field"]): f["source_column"] for f in fields if not f.get("constant")}
    # Without a person id, the email keys the person and links its identifier.
    assert by_target[("entity", "external_id")] == "email"
    assert by_target[("identifier", "entity_ref")] == "email"


def test_an_exact_typed_name_is_high_confidence_a_suffix_match_medium():
    columns = {c["column"]: c["confidence"] for c in suggest_mapping(CONTACTS)["columns"]}
    assert columns["email"] == "high"
    assert columns["full_name"] == "high"
    suffix = {c["column"]: c["confidence"]
              for c in suggest_mapping(_cols(("email", "email"), ("billing_phone", "phone")))["columns"]}
    assert suffix["billing_phone"] == "medium"


def test_a_saved_template_wins_and_a_chosen_starter_overrides():
    saved = {"id": "tpl-1", "name": "Mine", "fields": [
        {"source_column": "email", "primitive": "identifier", "target_field": "value"}]}
    suggestion = suggest_mapping(CONTACTS, saved_template=saved)
    assert suggestion["source"] == "saved" and suggestion["template"]["id"] == "tpl-1"
    assert starter_mapping("starter:events", CONTACTS)["template"]["id"] == "starter:events"
    with pytest.raises(KeyError):
        starter_mapping("starter:nope", CONTACTS)


def test_a_constant_rule_cannot_also_name_a_column_or_be_empty():
    ok = FieldMapping(primitive="entity", target_field="entity_type", constant="person")
    assert ok.is_constant and validate_field_mapping(ok) is None
    both = FieldMapping(source_column="kind", primitive="entity", target_field="entity_type", constant="person")
    assert validate_field_mapping(both)
    assert validate_field_mapping(FieldMapping(primitive="entity", target_field="entity_type", constant=""))


# ── service: suggested + accept ──────────────────────────────────────────────

TENANT = "tenant-import-suggest"
CSV = b"email,full_name,plan\nAda@Example.com,Ada L,pro\nbob@example.com,Bob K,free\n"


@pytest.fixture()
def clean(monkeypatch):
    from repositories.import_files import get_import_file_repository
    from repositories.imports_repo import get_imports_repository

    r = get_imports_repository()
    for attr in ("sessions", "schemas", "mappings", "templates", "validations", "row_errors"):
        getattr(r, attr)._store.clear()
    get_import_file_repository()._store.clear()
    monkeypatch.setattr(svc, "get_imports_repository", lambda: r)
    return r


async def _analyzed() -> str:
    session = await svc.create_import(TENANT, created_by="u1")
    await svc.store_file(TENANT, session["id"], filename="c.csv", content=CSV, content_type="text/csv")
    await svc.analyze_import(TENANT, session["id"])
    return session["id"]


async def test_a_new_import_gets_the_tenant_file_imports_source(clean):
    session = await svc.create_import(TENANT, created_by="u1")
    assert session.get("source_id") == svc.file_import_source_id(TENANT)


async def test_suggested_then_accept_saves_one_template_and_awaits_approval_for_writers(clean):
    import_id = await _analyzed()
    suggestion = await svc.suggested_mapping(TENANT, import_id)
    assert suggestion["template"]["id"] == "starter:contacts"
    result = await svc.accept_mapping(
        TENANT, import_id, suggestion["fields"], save_template=True, template_name="Customers",
        approver="u1", can_approve=False,
    )
    assert result["status"] == "awaiting_approval" and result["template_id"]

    # The same headers next time: the saved template is proposed, not re-created.
    again = await _analyzed()
    assert (await svc.suggested_mapping(TENANT, again))["source"] == "saved"
    second = await svc.accept_mapping(
        TENANT, again, suggestion["fields"], save_template=True, template_name=None,
        approver="u1", can_approve=True,
    )
    assert second["status"] == "approved" and second["template_id"] == result["template_id"]
    assert len(await clean.list_templates(TENANT)) == 1


async def test_accept_reports_an_invalid_mapping_without_approving(clean):
    import_id = await _analyzed()
    result = await svc.accept_mapping(
        TENANT, import_id,
        [{"source_column": "email", "primitive": "identifier", "target_field": "value", "required": True},
         {"source_column": "missing", "primitive": "entity", "target_field": "display_name", "required": True}],
        save_template=False, template_name=None, approver="u1", can_approve=True,
    )
    assert result["status"] in {"invalid"} and "session" not in result
