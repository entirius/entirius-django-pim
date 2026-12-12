# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Required system features: one list, created where missing by `migrate` and the command, reported by the check."""

import importlib

import pytest
from django.apps import apps
from django.core import checks
from django.core.management import call_command
from django.db import connection

from django_pim import settings as pim_settings
from django_pim.checks import MISSING_CODE, MISTYPED_CODE, system_features_exist, system_features_have_their_type
from django_pim.models import Feature, FeatureScopeEnum, FeatureTypeEnum, ProductAttribute
from django_pim.services import enrichment_adapter, product_service, system_features

from .factories import ChannelFactory, FeatureFactory, FeatureInFeatureSetFactory, FeatureSetFactory

T = FeatureTypeEnum
BASE = "/api/pim/admin"
DEFAULT_DATABASES = ("default",)
TYPES = {
    "name": T.TEXT_T9N,
    "short_description": T.TEXT_T9N,
    "description": T.TEXT_T9N,
    "url_key": T.TEXT_T9N,
    "size_table": T.JSON,
    "rich_content": T.JSON,
    "subname": T.TEXT_T9N,
    "subname2": T.TEXT_T9N,
    "meta_title": T.TEXT_T9N,
    "meta_description": T.TEXT_T9N,
    "canonical_url": T.VARCHAR255_T9N,
    "og_image": T.VARCHAR255,
    "noindex": T.BOOL,
}
FIXTURE_FIELDS = (
    "scope",
    "magento_idx",
    "name_t9n",
    "is_required",
    "is_visible",
    "is_filterable",
    "is_searchable",
    "is_comparable",
    "feature_type",
    "frontend_input_type",
    "display_order",
)

pytestmark = pytest.mark.django_db


def _stored_types() -> dict[str, int]:
    return dict(Feature.objects.filter(idx__in=TYPES).values_list("idx", "feature_type"))


def _post_migrate() -> None:
    system_features.ensure_after_migrate(sender=apps.get_app_config("django_pim"), using="default")


class TestDefinitions:
    def test_types_are_pinned(self):
        assert {f.idx: f.feature_type for f in system_features.REQUIRED_SYSTEM_FEATURES} == TYPES

    def test_every_one_is_a_reserved_idx(self):
        assert set(TYPES) <= set(pim_settings.SYSTEM_FEATURES_IDXS)

    def test_every_system_value_of_the_product_detail_is_required(self):
        """A field the product form shows without its feature is a field whose value is dropped on save."""
        t9n, plain = product_service._build_system_values([])

        assert {*t9n, *plain} <= set(TYPES)

    def test_the_fixture_creates_the_same_rows(self):
        Feature.objects.all().delete()
        call_command("loaddata", "pim-features-system", verbosity=0)
        from_fixture = {row["idx"]: row for row in Feature.objects.values("idx", *FIXTURE_FIELDS)}
        Feature.objects.all().delete()

        system_features.ensure_system_features()

        created = {row["idx"]: row for row in Feature.objects.values("idx", *FIXTURE_FIELDS)}
        assert len(from_fixture) == 6
        assert {idx: created[idx] for idx in from_fixture} == from_fixture


class TestEnsure:
    def test_creates_what_is_missing_once(self):
        before = set(_stored_types())

        created = system_features.ensure_system_features()

        assert set(created) == set(TYPES) - before
        assert _stored_types() == TYPES
        assert set(Feature.objects.filter(idx__in=TYPES).values_list("scope", flat=True)) == {FeatureScopeEnum.SYSTEM}
        assert set(Feature.objects.filter(is_seo=True).values_list("idx", flat=True)) == pim_settings.SEO_FEATURE_IDXS
        assert system_features.ensure_system_features() == []

    def test_an_existing_row_stays_as_it_is(self):
        Feature.objects.filter(idx="og_image").update(feature_type=T.VARCHAR255_T9N, is_seo=False)
        before = Feature.objects.filter(idx="og_image").values().get()

        system_features.ensure_system_features()

        assert Feature.objects.filter(idx="og_image").values().get() == before

    def test_a_taken_magento_idx_does_not_stop_the_rest(self):
        FeatureFactory(idx="robots", magento_idx="noindex", feature_type=T.BOOL)

        created = system_features.ensure_system_features()

        assert "noindex" not in created
        assert set(_stored_types()) == set(TYPES) - {"noindex"}

    def test_the_created_rows_can_be_saved(self):
        system_features.ensure_system_features()

        for feature in Feature.objects.filter(idx__in=TYPES):
            feature.save()

    def test_command(self, capsys):
        call_command("pim_ensure_system_features")
        call_command("pim_ensure_system_features")

        first, second = capsys.readouterr().out.strip().splitlines()
        assert first.startswith("Created: ") and "noindex" in first
        assert second == "Nothing to create."


class TestAfterMigrate:
    def test_is_connected_to_migrate(self):
        ChannelFactory(idx="shop")

        call_command("migrate", verbosity=0)

        assert _stored_types() == TYPES

    def test_a_database_without_a_channel_is_left_alone(self):
        """Its own fixtures load next, and they may pin the pks of these features."""
        before = Feature.objects.count()

        _post_migrate()

        assert Feature.objects.count() == before

    def test_waits_for_pending_migrations(self):
        """`migrate django_pim <older>` fires the signal as well, on tables the models no longer match."""
        ChannelFactory(idx="shop")
        before = Feature.objects.count()
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM django_migrations WHERE app = 'django_pim' AND name LIKE '0064%'")

        _post_migrate()

        assert Feature.objects.count() == before


class TestCheck:
    def _run(self) -> list[checks.CheckMessage]:
        return [
            *system_features_exist(databases=DEFAULT_DATABASES),
            *system_features_have_their_type(databases=DEFAULT_DATABASES),
        ]

    def test_quiet_when_complete(self):
        ChannelFactory(idx="shop")
        system_features.ensure_system_features()

        assert self._run() == []

    def test_quiet_without_a_channel_or_a_database(self):
        assert self._run() == []
        ChannelFactory(idx="shop")
        assert system_features_exist(databases=None) == system_features_have_their_type(databases=None) == []

    def test_names_the_missing_ones(self):
        ChannelFactory(idx="shop")
        system_features.ensure_system_features()
        Feature.objects.filter(idx__in=["noindex", "subname"]).delete()

        (message,) = self._run()

        assert (message.id, message.level) == (MISSING_CODE, checks.WARNING)
        assert message.obj["scope"] == "subname, noindex"
        assert message.obj["severity"] == "high" and message.obj["fix_url"]

    def test_names_a_type_that_keeps_the_value_elsewhere(self):
        ChannelFactory(idx="shop")
        system_features.ensure_system_features()
        Feature.objects.filter(idx="canonical_url").update(feature_type=T.VARCHAR255)
        Feature.objects.filter(idx="url_key").update(feature_type=T.VARCHAR255_T9N)  # same value field, no problem
        Feature.objects.filter(idx="og_image").update(feature_type=T.VARCHAR255_T9N)  # read in both forms, no problem

        (message,) = self._run()

        assert (message.id, message.obj["scope"]) == (
            MISTYPED_CODE,
            "canonical_url (VARCHAR255, expected VARCHAR255_T9N)",
        )

    def test_is_found_by_the_configuration_tag(self):
        ChannelFactory(idx="shop")
        Feature.objects.filter(idx="og_image").delete()

        messages = checks.run_checks(tags=["entirius_config"], databases=DEFAULT_DATABASES)

        assert MISSING_CODE in {message.id for message in messages}


class TestNoindexMigration:
    def test_a_shops_own_noindex_can_still_be_saved(self):
        Feature.objects.bulk_create([Feature(idx="noindex", scope=FeatureScopeEnum.BUSINESS_UNIT, display_order=110)])
        migration = importlib.import_module("django_pim.migrations.0064_noindex_system_scope")

        with connection.schema_editor() as editor:
            migration.promote_noindex_to_system(apps, editor)

        feature = Feature.objects.get(idx="noindex")
        assert feature.scope == FeatureScopeEnum.SYSTEM
        feature.save()


class TestSystemFixture:
    def test_natural_key_is_idx(self):
        feature = Feature.objects.get(idx="canonical_url")

        assert feature.natural_key() == ("canonical_url",)
        assert Feature.objects.get_by_natural_key("canonical_url") == feature

    def test_loaddata_keeps_the_rows_migrations_created(self):
        before = dict(Feature.objects.values_list("pk", "idx"))

        call_command("loaddata", "pim-features-system", verbosity=0)

        assert {pk: idx for pk, idx in Feature.objects.values_list("pk", "idx") if pk in before} == before

    def test_loaddata_keeps_feature_set_membership(self):
        call_command("loaddata", "pim-features-system", verbosity=0)
        membership = FeatureInFeatureSetFactory(
            feature_set=FeatureSetFactory(idx="battery"), feature=Feature.objects.get(idx="name"), position=42
        )

        call_command("loaddata", "pim-features-system", verbosity=0)

        membership.refresh_from_db()  # DoesNotExist if loaddata cleared the M2M
        assert membership.position == 42

    def test_reload_updates_by_idx(self):
        call_command("loaddata", "pim-features-system", verbosity=0)
        Feature.objects.filter(idx="name").update(name_t9n={"en": "Changed"})
        before = Feature.objects.count()

        call_command("loaddata", "pim-features-system", verbosity=0)

        assert Feature.objects.count() == before
        assert Feature.objects.get(idx="name").name_t9n == {"en": "Name", "pl": "Nazwa"}


class TestProductDetail:
    @pytest.fixture
    def product(self):
        ChannelFactory(idx="shop")
        FeatureSetFactory(idx="battery")
        system_features.ensure_system_features()
        return product_service.create_product(channel_idx="shop", sku="SEO-1", feature_set_idx="battery")

    def _patch(self, client, attribute: dict) -> dict:
        response = client.patch(f"{BASE}/shop/products/SEO-1/", {"attributes": [attribute]}, format="json")
        assert response.status_code == 200
        return response.json()

    def test_noindex_is_off_until_set_and_can_be_switched_off_again(self, authenticated_client, product):
        assert authenticated_client.get(f"{BASE}/shop/products/SEO-1/").json()["noindex"] is False
        assert self._patch(authenticated_client, {"feature_idx": "noindex", "value_bool": True})["noindex"] is True
        assert self._patch(authenticated_client, {"feature_idx": "noindex", "value_bool": False})["noindex"] is False

    def test_a_translated_og_image_is_shown(self, authenticated_client, product):
        Feature.objects.filter(idx="og_image").update(feature_type=T.VARCHAR255_T9N)
        ProductAttribute.objects.create(
            product=product,
            feature=Feature.objects.get(idx="og_image"),
            value_txt_t9n={"en": "", "pl": "https://example.com/og.jpg"},
        )

        body = authenticated_client.get(f"{BASE}/shop/products/SEO-1/").json()

        assert body["og_image"] == "https://example.com/og.jpg"

    def test_ai_may_not_write_noindex(self, product):
        with pytest.raises(ValueError, match="noindex"):
            enrichment_adapter._reject_non_writable({"channel": "shop", "language": "en", "feature_idx": "noindex"})
