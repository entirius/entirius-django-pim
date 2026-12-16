# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""``search`` on the v2 admin product list: name in the channel's languages, SKU or EAN; one COUNT per request."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from django_pim.models import FeatureScopeEnum, FeatureTypeEnum, ProductAttribute
from django_pim.settings import SYSTEM_FEATURE_NAME_IDX
from tests.factories import (
    FeatureFactory,
    LanguageFactory,
    ProductFactory,
    RealProductFactory,
    ShopFactory,
)

V2 = "/api/pim/v2/admin"
CH = "search-main"


@pytest.fixture
def channel(db):
    """Channel in en + de; four products with names, one more without a name attribute."""
    en = LanguageFactory(iso2="EN", iso3="ENG")
    de = LanguageFactory(iso2="DE", iso3="DEU")
    main = ShopFactory(idx=CH, default_language=en)
    main.languages.add(en, de)
    name = FeatureFactory(
        idx=SYSTEM_FEATURE_NAME_IDX,
        feature_type=int(FeatureTypeEnum.TEXT_T9N),
        scope=int(FeatureScopeEnum.SYSTEM),
    )
    desc = FeatureFactory(idx="search-test-notes", feature_type=int(FeatureTypeEnum.TEXT_T9N))
    rows = (
        ("SC-001", "5901111000011", {"en": "Kaabo Mantis scooter", "de": "Kaabo Mantis Roller"}),
        ("SC-002", "5901111000028", {"en": "Brake pad", "de": "Bremsbelag"}),
        ("SC-003", "5901111000035", {"en": "Tyre", "de": "Kaabo Reifen"}),
        ("SC-004", "5901111000042", {"fr": "Kaabo pneu"}),
    )
    for sku, ean, names in rows:
        product = ProductFactory(shop=main, real_product=RealProductFactory(sku=sku, ean=ean))
        ProductAttribute.objects.create(product=product, feature=name, value_txt_t9n=names)
        ProductAttribute.objects.create(product=product, feature=desc, value_txt_t9n={"en": "kaabo in the notes"})
    ProductFactory(shop=main, real_product=RealProductFactory(sku="SC-005", ean="5901111000059"))
    return main


def _search(client, term: str) -> dict:
    response = client.get(f"{V2}/{CH}/products/", {"search": term})
    assert response.status_code == 200, response.content
    return response.json()


@pytest.mark.django_db
class TestProductListSearch:
    def test_matches_name_in_any_channel_language_once(self, authenticated_client, channel):
        data = _search(authenticated_client, "kaabo")
        assert [p["sku"] for p in data["results"]] == ["SC-001", "SC-003"]
        assert data["count"] == 2

    def test_name_is_case_insensitive(self, authenticated_client, channel):
        assert [p["sku"] for p in _search(authenticated_client, "BREMS")["results"]] == ["SC-002"]

    def test_other_attributes_do_not_match(self, authenticated_client, channel):
        assert _search(authenticated_client, "notes")["count"] == 0

    def test_matches_sku_and_ean_fragments(self, authenticated_client, channel):
        assert [p["sku"] for p in _search(authenticated_client, "sc-00")["results"]] == [
            "SC-001",
            "SC-002",
            "SC-003",
            "SC-004",
            "SC-005",
        ]
        assert [p["sku"] for p in _search(authenticated_client, "000042")["results"]] == ["SC-004"]

    def test_counts_once_per_request(self, authenticated_client, channel):
        with CaptureQueriesContext(connection) as ctx:
            _search(authenticated_client, "kaabo")
        counts = [q["sql"] for q in ctx.captured_queries if q["sql"].lstrip().upper().startswith("SELECT COUNT")]
        assert len(counts) == 1, counts
        assert "DISTINCT" not in counts[0].upper()
