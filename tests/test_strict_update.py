# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Strict product update: unknown features and options, and values under the wrong key, are refused or dropped."""

import pytest

from django_pim.exceptions import UnresolvedAttributesError
from django_pim.models import FeatureTypeEnum, ProductAttribute
from django_pim.services import enrichment_adapter, product_service
from django_pim.services.system_features import ensure_system_features

from .factories import AttributeFactory, ChannelFactory, FeatureFactory, FeatureSetFactory

T = FeatureTypeEnum
BASE = "/api/pim/admin"


@pytest.fixture
def product(db):
    ensure_system_features()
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
            ({"feature_idx": "canonical_url", "value_txt": "https://example.com"}, "canonical_url"),
            ({"feature_idx": "noindex", "value_txt": "true"}, "noindex"),
        ],
        ids=["unknown_feature", "unknown_option", "foreign_option", "translated_as_plain", "bool_as_text"],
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

    def test_empty_values_of_every_kind_are_not_misplaced(self, strict_update, product):
        _update(
            attributes=[
                {
                    "feature_idx": "meta_title",
                    "value_txt": "",
                    "value_json": {},
                    "attribute_idxs": [],
                    "value_bool": None,
                }
            ]
        )

        assert not ProductAttribute.objects.filter(product=product).exists()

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
                    {"feature_idx": "noindex", "value_bool": True},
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
        assert body["noindex"] is True


@pytest.mark.django_db
class TestEnrichmentAdapterUpdate:
    def test_unknown_feature_is_a_value_error_whatever_the_setting(self, product):
        with pytest.raises(ValueError, match="ghost"):
            enrichment_adapter._update_attribute("shop", "SEO-1", {"feature_idx": "ghost", "value_txt": "x"})

        assert not ProductAttribute.objects.filter(product=product).exists()
