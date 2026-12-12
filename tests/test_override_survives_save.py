# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""An override of an inherited value: it survives a save, works before the default channel has a value, can be taken back."""

import pytest

from django_pim.models import FeatureScopeEnum, FeatureTypeEnum, ProductAttribute
from django_pim.services import create_product, update_product
from django_pim.services.inheritance_service import toggle_language_override
from tests.factories import (
    AttributeFactory,
    ChannelFactory,
    FeatureFactory,
    FeatureInFeatureSetFactory,
    FeatureSetFactory,
    LanguageFactory,
)

pytestmark = pytest.mark.django_db
SKU = "OVR-1"


@pytest.fixture
def channels(db):
    english = LanguageFactory(iso2="EN")
    default = ChannelFactory(idx="ovr-default", default_language=english, is_default=True, inheritance_enabled=True)
    second = ChannelFactory(idx="ovr-second", default_language=english, inheritance_enabled=True)
    return default, second


@pytest.fixture
def features(db):
    feature_set = FeatureSetFactory(idx="ovr-set")
    FeatureFactory(idx="noindex", feature_type=FeatureTypeEnum.BOOL, scope=FeatureScopeEnum.SYSTEM)
    FeatureFactory(idx="meta_title", feature_type=FeatureTypeEnum.VARCHAR255_T9N, scope=FeatureScopeEnum.SYSTEM)
    select = FeatureFactory(idx="ovr-select", feature_type=FeatureTypeEnum.SELECT)
    multi = FeatureFactory(idx="ovr-multi", feature_type=FeatureTypeEnum.MULTISELECT)
    for feature in (select, multi):
        FeatureInFeatureSetFactory(feature_set=feature_set, feature=feature)
        for idx in ("a", "b"):
            AttributeFactory(feature=feature, idx=f"{feature.idx}-{idx}")
    return feature_set


@pytest.fixture
def product(channels, features):
    """The same SKU on both channels, the second inherits; returns the second."""
    for channel in channels:
        created = create_product(channel_idx=channel.idx, sku=SKU, feature_set_idx="ovr-set")
    update_product("ovr-second", SKU, inherit_attributes=True, inherit_descriptions=True)
    created.refresh_from_db()
    return created


def _save(channel: str, feature_idx: str, **value) -> None:
    update_product(channel, SKU, attributes=[{"feature_idx": feature_idx, **value}])


def _rows(product, feature_idx: str) -> list[ProductAttribute]:
    return list(ProductAttribute.objects.filter(product=product, feature__idx=feature_idx))


def test_an_overridden_text_survives_a_save_and_the_next_change_of_the_default(product):
    _save("ovr-default", "meta_title", value_txt_t9n={"en": "Default"})
    _save("ovr-second", "meta_title", value_txt_t9n={"en": "Default"})
    toggle_language_override(product, "meta_title", "en", override=True)

    _save("ovr-second", "meta_title", value_txt_t9n={"en": "Mine"})
    _save("ovr-default", "meta_title", value_txt_t9n={"en": "Default 2"})

    (row,) = _rows(product, "meta_title")
    assert (row.value_txt_t9n["en"], row.overridden_langs) == ("Mine", ["en"])


def test_an_overridden_multiselect_survives_a_save(product):
    _save("ovr-default", "ovr-multi", attribute_idxs=["ovr-multi-a"])
    toggle_language_override(product, "ovr-multi", "en", override=True)

    _save("ovr-second", "ovr-multi", attribute_idxs=["ovr-multi-a", "ovr-multi-b"])
    _save("ovr-default", "ovr-multi", attribute_idxs=["ovr-multi-b"])

    assert {row.attribute.idx for row in _rows(product, "ovr-multi")} == {"ovr-multi-a", "ovr-multi-b"}


def test_a_save_without_an_override_keeps_inheriting(product):
    _save("ovr-default", "meta_title", value_txt_t9n={"en": "Default"})
    _save("ovr-second", "meta_title", value_txt_t9n={"en": "Default"})

    _save("ovr-default", "meta_title", value_txt_t9n={"en": "Default 2"})

    (row,) = _rows(product, "meta_title")
    assert (row.value_txt_t9n["en"], row.overridden_langs) == ("Default 2", [])


@pytest.mark.parametrize(
    ("feature_idx", "value", "stored"),
    [("noindex", {"value_bool": True}, True), ("meta_title", {"value_txt_t9n": {"en": "Mine"}}, "Mine")],
)
def test_a_field_the_default_channel_never_filled_can_be_overridden(product, feature_idx, value, stored):
    toggle_language_override(product, feature_idx, "en", override=True)
    _save("ovr-second", feature_idx, **value)

    (row,) = _rows(product, feature_idx)
    assert (row.get_value(), row.overridden_langs) == (stored, ["en"])


def test_an_option_the_default_channel_never_chose_cannot_be_overridden_empty(product):
    with pytest.raises(ValueError, match="not found on product"):
        toggle_language_override(product, "ovr-select", "en", override=True)


@pytest.mark.parametrize("marker", ["en", "*"])
def test_inheriting_again_takes_the_value_of_the_default_at_once(product, marker):
    _save("ovr-default", "noindex", value_bool=False)
    _save("ovr-second", "noindex", value_bool=True)
    ProductAttribute.objects.filter(product=product, feature__idx="noindex").update(overridden_langs=[marker])

    toggle_language_override(product, "noindex", "en", override=False)

    (row,) = _rows(product, "noindex")
    assert (row.value_bool, row.overridden_langs) == (False, [])


def test_inheriting_again_from_a_default_without_a_value_leaves_none(product):
    toggle_language_override(product, "noindex", "en", override=True)
    _save("ovr-second", "noindex", value_bool=True)

    toggle_language_override(product, "noindex", "en", override=False)

    assert _rows(product, "noindex") == []
