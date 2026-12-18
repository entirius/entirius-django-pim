# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""
update_category(name_t9n=...) and the category url keys.

A rename regenerates the url key only for a language whose name changed and whose key was empty or derived from the
old name. The key of any other language, and a hand-set key, stay as they are; an explicit url_key_t9n wins.
"""

import pytest

from django_pim.models import ProductCategory
from django_pim.services.category_service import create_category, update_category
from tests.factories import ChannelFactory, ProductCategoryFactory


@pytest.fixture
def channel(db):
    return ChannelFactory(idx="urlkey-channel")


def make(channel, names, keys):
    return ProductCategoryFactory(shop=channel, idx="cat", name_t9n=names, url_key_t9n=keys, tree_deep=0)


def keys_of(channel):
    return ProductCategory.objects.get(shop=channel, idx="cat").url_key_t9n


def test_new_language_name_leaves_other_language_keys(channel):
    make(channel, {"en": "Ninebot accessories"}, {"en": "ninebot-accesories"})

    update_category(channel.idx, "cat", name_t9n={"en": "Ninebot accessories", "de": "Zubehör Ninebot"})

    assert keys_of(channel) == {"en": "ninebot-accesories", "de": "zubehor-ninebot"}


def test_partial_name_dict_keeps_key_of_omitted_language(channel):
    make(channel, {"en": "Tyres", "de": "Reifen"}, {"en": "tyres", "de": "reifen"})

    update_category(channel.idx, "cat", name_t9n={"de": "Reifen und Schlauch"})

    assert keys_of(channel) == {"en": "tyres", "de": "reifen-und-schlauch"}


def test_renamed_language_with_derived_key_is_regenerated(channel):
    # Pins the behaviour kept from before: renaming a language whose key came from its name follows the new name.
    make(channel, {"en": "E-scooters"}, {"en": "e-scooters"})

    update_category(channel.idx, "cat", name_t9n={"en": "Electric scooters"})

    assert keys_of(channel) == {"en": "electric-scooters"}


def test_renamed_language_with_empty_key_gets_one(channel):
    make(channel, {"en": "Tyres"}, {"en": ""})

    update_category(channel.idx, "cat", name_t9n={"en": "Tyres and tubes"})

    assert keys_of(channel) == {"en": "tyres-and-tubes"}


def test_renamed_language_with_hand_set_key_keeps_it(channel):
    make(channel, {"en": "Tyres"}, {"en": "tyres-and-inner-tubes"})

    update_category(channel.idx, "cat", name_t9n={"en": "Tyres and tubes"})

    assert keys_of(channel) == {"en": "tyres-and-inner-tubes"}


def test_unchanged_name_keeps_hand_set_key(channel):
    make(channel, {"en": "Tyres"}, {"en": "custom-key"})

    update_category(channel.idx, "cat", name_t9n={"en": "Tyres"})

    assert keys_of(channel) == {"en": "custom-key"}


def test_explicit_url_key_wins_over_rename(channel):
    make(channel, {"en": "Tyres", "de": "Reifen"}, {"en": "tyres", "de": "reifen"})

    update_category(
        channel.idx, "cat", name_t9n={"en": "Tyres and tubes", "de": "Reifen"}, url_key_t9n={"en": "tyres-tubes"}
    )

    assert keys_of(channel) == {"en": "tyres-tubes", "de": "reifen"}


def test_explicit_url_key_alone_sets_that_language(channel):
    make(channel, {"en": "Tyres", "de": "Reifen"}, {"en": "tyres", "de": "reifen"})

    update_category(channel.idx, "cat", url_key_t9n={"de": "reifen-neu"})

    assert keys_of(channel) == {"en": "tyres", "de": "reifen-neu"}


def test_create_category_still_derives_keys_from_names(channel):
    create_category(channel_idx=channel.idx, idx="new-cat", name_t9n={"en": "Tyres", "de": "Reifen"})

    assert ProductCategory.objects.get(shop=channel, idx="new-cat").url_key_t9n == {"en": "tyres", "de": "reifen"}
