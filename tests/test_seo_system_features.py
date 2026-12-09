# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""SEO system features: seeded by migration 0064, kept by the system fixture, required by product update."""

import importlib
from pathlib import Path

import pytest
from django.apps import apps
from django.core.management import call_command

from django_pim.exceptions import UnresolvedAttributesError
from django_pim.models import Feature, FeatureScopeEnum, FeatureTypeEnum, ProductAttribute
from django_pim.services import enrichment_adapter, product_service

from .factories import AttributeFactory, ChannelFactory, FeatureFactory, FeatureInFeatureSetFactory, FeatureSetFactory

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
GOLDEN_FIXTURE = Path(__file__).parent / "fixtures" / "gaps_golden.yaml"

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

    def test_loaddata_keeps_feature_set_membership(self):
        call_command("loaddata", "pim-features-system", verbosity=0)
        membership = FeatureInFeatureSetFactory(
            feature_set=FeatureSetFactory(idx="battery"), feature=Feature.objects.get(idx="name"), position=42
        )

        call_command("loaddata", "pim-features-system", verbosity=0)

        membership.refresh_from_db()  # DoesNotExist if loaddata cleared the M2M
        assert membership.position == 42

    def test_golden_fixture_leaves_seeded_features_alone(self):
        seeded = dict(Feature.objects.values_list("pk", "idx"))

        call_command("loaddata", "--format=yaml", GOLDEN_FIXTURE, verbosity=0)

        _assert_seo_features()
        assert {pk: idx for pk, idx in Feature.objects.values_list("pk", "idx") if pk in seeded} == seeded
        golden_desc = ProductAttribute.objects.filter(feature__idx="golden-desc")
        assert golden_desc.exists()
        assert not ProductAttribute.objects.filter(
            product__shop__idx__startswith="golden-", feature__idx__in=seeded.values()
        ).exists()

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


@pytest.fixture
def strict_update(settings):
    settings.PIM_STRICT_UPDATE = True


@pytest.fixture
def colour():
    feature = FeatureFactory(idx="test-colour", feature_type=T.SELECT)
    AttributeFactory(feature=feature, idx="red")
    AttributeFactory(feature=FeatureFactory(idx="test-size", feature_type=T.SELECT), idx="large")
    return feature


def _update(**fields):
    return product_service.update_product("shop", "SEO-1", **fields)


@pytest.mark.django_db
class TestStrictUpdate:
    @pytest.mark.parametrize(
        ("attribute", "unresolved"),
        [
            ({"feature_idx": "ghost", "value_txt": "x"}, "ghost"),
            ({"feature_idx": "test-colour", "attribute_idx": "missing"}, "test-colour"),
            ({"feature_idx": "test-colour", "attribute_idx": "large"}, "test-colour"),  # option of another feature
        ],
        ids=["unknown_feature", "unknown_option", "foreign_option"],
    )
    def test_refuses_and_writes_nothing(self, strict_update, product, colour, attribute, unresolved):
        ean = product.real_product.ean

        with pytest.raises(UnresolvedAttributesError) as exc:
            _update(
                visibility=2,
                ean="5900000000001",
                attributes=[attribute, {"feature_idx": "meta_title", "value_txt_t9n": {"en": "T"}}],
            )

        assert exc.value.unresolved_attributes == [unresolved]
        product.refresh_from_db()
        product.real_product.refresh_from_db()
        assert (product.visibility, product.real_product.ean) != (2, "5900000000001")
        assert product.real_product.ean == ean
        assert not ProductAttribute.objects.filter(product=product).exists()

    def test_known_option_is_saved(self, strict_update, product, colour):
        _update(attributes=[{"feature_idx": "test-colour", "attribute_idx": "red"}])

        assert ProductAttribute.objects.get(product=product, feature=colour).attribute.idx == "red"

    def test_explicit_false_wins_over_the_setting(self, strict_update, product):
        _update(strict=False, attributes=[{"feature_idx": "ghost", "value_txt": "x"}])

        assert not ProductAttribute.objects.filter(product=product).exists()


@pytest.mark.django_db
class TestDefaultUpdateDropsUnknown:
    def test_unknown_feature_and_option_are_dropped(self, product, colour):
        _update(
            visibility=2,
            attributes=[
                {"feature_idx": "ghost", "value_txt": "x"},
                {"feature_idx": "test-colour", "attribute_idx": "large"},
                {"feature_idx": "meta_title", "value_txt_t9n": {"en": "T"}},
            ],
        )

        product.refresh_from_db()
        assert product.visibility == 2
        stored = ProductAttribute.objects.filter(product=product).values_list("feature__idx", flat=True)
        assert list(stored) == ["meta_title"]

    def test_api_returns_200(self, authenticated_client, product):
        response = authenticated_client.patch(
            f"{BASE}/shop/products/SEO-1/",
            {"attributes": [{"feature_idx": "ghost", "value_txt_t9n": {"en": "x"}}]},
            format="json",
        )

        assert response.status_code == 200


@pytest.mark.django_db
class TestUpdateApi:
    def test_returns_400_for_unknown_feature_when_strict(self, authenticated_client, strict_update, product):
        response = authenticated_client.patch(
            f"{BASE}/shop/products/SEO-1/",
            {"attributes": [{"feature_idx": "ghost", "value_txt_t9n": {"en": "x"}}]},
            format="json",
        )

        assert response.status_code == 400
        body = response.json()
        assert body["error"] == "VALIDATION_ERROR"
        assert [(d["field"], d["issue"]) for d in body["details"]] == [("attributes.ghost", "UNRESOLVED_ATTRIBUTE")]
        assert "dropped" not in body["details"][0]["description"]

    def test_returns_200_and_saves_seo_tab(self, authenticated_client, strict_update, product):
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


@pytest.mark.django_db
class TestEnrichmentAdapterUpdate:
    def test_unknown_feature_is_a_value_error_whatever_the_setting(self, product):
        with pytest.raises(ValueError, match="ghost"):
            enrichment_adapter._update_attribute("shop", "SEO-1", {"feature_idx": "ghost", "value_txt": "x"})

        assert not ProductAttribute.objects.filter(product=product).exists()
