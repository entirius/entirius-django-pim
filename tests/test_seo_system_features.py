# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""SEO system features: seeded by migration 0064, kept by the system fixture, required by product update."""

import importlib

import pytest
from django.apps import apps
from django.core.management import call_command

from django_pim.exceptions import UnresolvedAttributesError
from django_pim.models import Feature, FeatureScopeEnum, FeatureTypeEnum, ProductAttribute
from django_pim.services import product_service

from .factories import ChannelFactory, FeatureSetFactory

T = FeatureTypeEnum
SEO_TYPES = {
    "meta_title": T.TEXT_T9N,
    "meta_description": T.TEXT_T9N,
    "canonical_url": T.VARCHAR255_T9N,
    "og_image": T.VARCHAR255,
}
SUBNAME_TYPES = {
    "subname": T.TEXT_T9N,
    "subname2": T.TEXT_T9N,
}
FIXTURE_TYPES = {
    "name": T.TEXT_T9N,
    "short_description": T.TEXT_T9N,
    "description": T.TEXT_T9N,
    "url_key": T.TEXT_T9N,
    "size_table": T.JSON,
    "rich_content": T.JSON,
}
BASE = "/api/pim/admin"

migration_0064 = importlib.import_module("django_pim.migrations.0064_missing_system_features")


def _run_migration():
    migration_0064.create_missing_system_features(apps, None)


def _assert_seo_features():
    expected = {idx: (t, True) for idx, t in SEO_TYPES.items()} | {idx: (t, False) for idx, t in SUBNAME_TYPES.items()}
    for idx, (feature_type, is_seo) in expected.items():
        feature = Feature.objects.get(idx=idx)
        assert (feature.feature_type, feature.scope, feature.is_seo, feature.is_visible) == (
            feature_type,
            FeatureScopeEnum.SYSTEM,
            is_seo,
            False,
        ), idx


@pytest.mark.django_db
class TestMigration:
    def test_migrate_creates_seo_features(self):
        _assert_seo_features()

    def test_recreates_missing_feature(self):
        Feature.objects.filter(idx="meta_title").delete()

        _run_migration()

        _assert_seo_features()

    def test_rerun_is_idempotent(self):
        before = Feature.objects.count()

        _run_migration()

        assert Feature.objects.count() == before

    def test_existing_row_with_another_type_is_left_untouched(self):
        Feature.objects.filter(idx="og_image").update(feature_type=T.VARCHAR255_T9N, is_seo=False)
        og_image_pk = Feature.objects.get(idx="og_image").pk

        _run_migration()

        og_image = Feature.objects.get(idx="og_image")
        assert (og_image.pk, og_image.feature_type, og_image.is_seo) == (og_image_pk, T.VARCHAR255_T9N, False)
        assert Feature.objects.filter(idx="og_image").count() == 1


@pytest.mark.django_db
class TestSystemFixture:
    def test_natural_key_is_idx(self):
        feature = Feature.objects.get(idx="canonical_url")

        assert feature.natural_key() == ("canonical_url",)
        assert Feature.objects.get_by_natural_key("canonical_url") == feature

    def test_loaddata_keeps_seo_features(self):
        seo_pks = dict(Feature.objects.filter(idx__in=SEO_TYPES).values_list("idx", "pk"))

        call_command("loaddata", "pim-features-system", verbosity=0)

        _assert_seo_features()
        assert dict(Feature.objects.filter(idx__in=SEO_TYPES).values_list("idx", "pk")) == seo_pks
        for idx, feature_type in FIXTURE_TYPES.items():
            feature = Feature.objects.get(idx=idx)
            assert (feature.feature_type, feature.scope) == (feature_type, FeatureScopeEnum.SYSTEM), idx

    def test_reload_updates_by_idx(self):
        call_command("loaddata", "pim-features-system", verbosity=0)
        Feature.objects.filter(idx="name").update(name_t9n={"en": "Changed"})
        before = Feature.objects.count()

        call_command("loaddata", "pim-features-system", verbosity=0)

        assert Feature.objects.count() == before
        assert Feature.objects.get(idx="name").name_t9n == {"en": "Name", "pl": "Nazwa"}


@pytest.fixture
def product(db):
    ChannelFactory(idx="shop")
    FeatureSetFactory(idx="battery")
    return product_service.create_product(channel_idx="shop", sku="SEO-1", feature_set_idx="battery")


@pytest.mark.django_db
class TestUpdateRefusesUnknownFeatures:
    def test_service_raises_and_writes_nothing(self, product):
        with pytest.raises(UnresolvedAttributesError) as exc:
            product_service.update_product(
                "shop",
                "SEO-1",
                visibility=2,
                attributes=[
                    {"feature_idx": "ghost", "value_txt": "x"},
                    {"feature_idx": "meta_title", "value_txt_t9n": {"en": "T"}},
                ],
            )

        assert exc.value.unresolved_attributes == ["ghost"]
        product.refresh_from_db()
        assert product.visibility != 2
        assert not ProductAttribute.objects.filter(product=product).exists()

    def test_api_returns_400_for_unknown_feature(self, authenticated_client, product):
        response = authenticated_client.patch(
            f"{BASE}/shop/products/SEO-1/",
            {"attributes": [{"feature_idx": "ghost", "value_txt_t9n": {"en": "x"}}]},
            format="json",
        )

        assert response.status_code == 400
        body = response.json()
        assert body["error"] == "VALIDATION_ERROR"
        assert [(d["field"], d["issue"]) for d in body["details"]] == [("attributes.ghost", "UNRESOLVED_ATTRIBUTE")]

    def test_api_returns_200_and_saves_seo_tab(self, authenticated_client, product):
        response = authenticated_client.patch(
            f"{BASE}/shop/products/SEO-1/",
            {
                "attributes": [
                    {"feature_idx": "meta_title", "value_txt_t9n": {"en": "Title"}},
                    {"feature_idx": "meta_description", "value_txt_t9n": {"en": "Desc"}},
                    {"feature_idx": "canonical_url", "value_txt_t9n": {"en": "https://example.com/p"}},
                    {"feature_idx": "og_image", "value_txt": "https://example.com/p.jpg"},
                ]
            },
            format="json",
        )

        assert response.status_code == 200
        body = response.json()
        assert body["meta_title_t9n"] == {"en": "Title"}
        assert body["meta_description_t9n"] == {"en": "Desc"}
        assert body["canonical_url_t9n"] == {"en": "https://example.com/p"}
        assert body["og_image"] == "https://example.com/p.jpg"
