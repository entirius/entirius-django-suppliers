# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Unit tests for audit_service: log_change / log_changes_bulk / prune_older_than."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth.models import User
from django.utils import timezone

from django_suppliers.enums import ChangeLogSource
from django_suppliers.models import SupplierProductChangeLog
from django_suppliers.services import audit_service
from tests.factories import SupplierProductFactory

pytestmark = pytest.mark.django_db


def test_log_change_creates_row_with_user_and_decimal_after():
    sp = SupplierProductFactory()
    user = User.objects.create_user(username="u", password="p")
    entry = audit_service.log_change(
        supplier_product=sp,
        source=ChangeLogSource.OPERATOR_SP_EDIT.value,
        field_path="cost",
        before=Decimal("10.00"),
        after=Decimal("12.50"),
        triggered_by=user,
    )
    assert entry.pk is not None
    assert entry.source == "operator_sp_edit"
    assert entry.field_path == "cost"
    assert entry.triggered_by == user
    assert entry.applied_to_pim is False


def test_log_change_invalid_source_raises():
    sp = SupplierProductFactory()
    with pytest.raises(ValueError, match="not in whitelist"):
        audit_service.log_change(supplier_product=sp, source="bogus_source", field_path="cost", before=None, after=None)


def test_log_change_empty_field_path_raises():
    sp = SupplierProductFactory()
    with pytest.raises(ValueError, match="field_path is required"):
        audit_service.log_change(
            supplier_product=sp, source=ChangeLogSource.FULL_SYNC.value, field_path="", before=1, after=2
        )


def test_log_change_applied_to_pim_stamps_timestamp():
    sp = SupplierProductFactory()
    entry = audit_service.log_change(
        supplier_product=sp,
        source=ChangeLogSource.FORCE_REPUSH.value,
        field_path="attribute.color",
        applied_to_pim=True,
    )
    assert entry.applied_to_pim_at is not None


def test_log_changes_bulk_single_query(django_assert_num_queries):
    sp = SupplierProductFactory()
    drafts = [
        {
            "supplier_product": sp,
            "source": ChangeLogSource.FULL_SYNC.value,
            "field_path": f"data.field_{i}",
            "before": i,
            "after": i + 1,
        }
        for i in range(5)
    ]
    with django_assert_num_queries(1):
        count = audit_service.log_changes_bulk(drafts)
    assert count == 5
    assert SupplierProductChangeLog.objects.count() == 5


def test_log_changes_bulk_invalid_draft_raises_with_index():
    sp = SupplierProductFactory()
    drafts = [
        {"supplier_product": sp, "source": ChangeLogSource.FULL_SYNC.value, "field_path": "cost"},
        {"supplier_product": sp, "source": "bogus", "field_path": "stock"},
    ]
    with pytest.raises(ValueError, match=r"drafts\[1\]"):
        audit_service.log_changes_bulk(drafts)
    assert SupplierProductChangeLog.objects.count() == 0


def test_prune_older_than_deletes_old_keeps_recent():
    sp = SupplierProductFactory()
    old = audit_service.log_change(
        supplier_product=sp, source=ChangeLogSource.FULL_SYNC.value, field_path="cost", before=1, after=2
    )
    recent = audit_service.log_change(
        supplier_product=sp, source=ChangeLogSource.FULL_SYNC.value, field_path="stock", before=5, after=6
    )
    SupplierProductChangeLog.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=120))
    deleted = audit_service.prune_older_than(90)
    assert deleted == 1
    assert SupplierProductChangeLog.objects.filter(pk=recent.pk).exists()


@pytest.mark.parametrize("days", [0, -1])
def test_prune_older_than_non_positive_keeps_everything(days):
    sp = SupplierProductFactory()
    entry = audit_service.log_change(
        supplier_product=sp, source=ChangeLogSource.FULL_SYNC.value, field_path="cost", before=1, after=2
    )
    SupplierProductChangeLog.objects.filter(pk=entry.pk).update(created_at=timezone.now() - timedelta(days=400))
    assert audit_service.prune_older_than(days) == 0
    assert SupplierProductChangeLog.objects.filter(pk=entry.pk).exists()


@pytest.mark.parametrize(
    "source",
    [
        ChangeLogSource.COST_SIGNAL_RECEIVED.value,
        ChangeLogSource.COST_IGNORED_NON_PREFERRED.value,
        ChangeLogSource.COST_IGNORED_NO_LINK.value,
        ChangeLogSource.COST_SKIPPED_ADMIN_OVERRIDE.value,
        ChangeLogSource.COST_SKIPPED_RESOLUTION_FAILED.value,
    ],
)
def test_log_change_accepts_cost_subscriber_sources(source):
    """Pricemanager subscriber writes audit rows with these source codes."""
    sp = SupplierProductFactory()
    entry = audit_service.log_change(
        supplier_product=sp, source=source, field_path="current_price.net_value[channel=x]", before=None, after="0.13"
    )
    assert entry.source == source
