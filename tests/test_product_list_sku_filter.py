# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""``sku__in`` on the v2 admin product list: one page for a known set of SKUs (e.g. a stock screen)."""

import pytest

from django_pim.models import Product
from tests.factories import ProductFactory, RealProductFactory, ShopFactory

V2 = "/api/pim/v2/admin"
CH = "sku-in-main"
OTHER = "sku-in-other"


@pytest.fixture
def channel(db):
    """Products A, B, C (C disabled) in the main channel; X only in another channel; S shared by both."""
    main = ShopFactory(idx=CH)
    other = ShopFactory(idx=OTHER)
    for sku, enabled in (("JAR-A", True), ("JAR-B", True), ("JAR-C", False)):
        ProductFactory(shop=main, is_enabled=enabled, real_product=RealProductFactory(sku=sku))
    ProductFactory(shop=other, real_product=RealProductFactory(sku="JAR-X"))
    shared = RealProductFactory(sku="JAR-S")
    ProductFactory(shop=main, real_product=shared)
    ProductFactory(shop=other, real_product=shared)
    return main


def _skus(client, query: str) -> list[str]:
    response = client.get(f"{V2}/{CH}/products/?{query}")
    assert response.status_code == 200, response.content
    return [p["sku"] for p in response.json()["results"]]


@pytest.mark.django_db
class TestSkuInFilter:
    def test_returns_exactly_the_asked_skus(self, authenticated_client, channel):
        assert _skus(authenticated_client, "sku__in=JAR-A,JAR-C") == ["JAR-A", "JAR-C"]

    def test_unknown_and_empty_items_are_ignored(self, authenticated_client, channel):
        assert _skus(authenticated_client, "sku__in=JAR-B,,NOPE, ,JAR-A") == ["JAR-A", "JAR-B"]

    def test_match_is_exact(self, authenticated_client, channel):
        assert _skus(authenticated_client, "sku__in=JAR") == []

    def test_match_is_case_sensitive(self, authenticated_client, channel):
        assert _skus(authenticated_client, "sku__in=jar-a") == []

    def test_padded_items_are_stripped(self, authenticated_client, channel):
        assert _skus(authenticated_client, "sku__in=%20JAR-A%20,JAR-B") == ["JAR-A", "JAR-B"]

    def test_combines_with_search(self, authenticated_client, channel):
        assert _skus(authenticated_client, "sku__in=JAR-A,JAR-B,JAR-S&search=JAR-") == ["JAR-A", "JAR-B", "JAR-S"]

    def test_keeps_the_ordering(self, authenticated_client, channel):
        assert _skus(authenticated_client, "sku__in=JAR-A,JAR-B,JAR-C&ordering=-sku") == ["JAR-C", "JAR-B", "JAR-A"]

    def test_blank_value_does_not_filter(self, authenticated_client, channel):
        assert len(_skus(authenticated_client, "sku__in=,")) == 4

    def test_combines_with_is_enabled(self, authenticated_client, channel):
        assert _skus(authenticated_client, "sku__in=JAR-A,JAR-C&is_enabled=false") == ["JAR-C"]

    def test_scoped_to_the_channel(self, authenticated_client, channel):
        response = authenticated_client.get(f"{V2}/{CH}/products/?sku__in=JAR-X,JAR-S")

        data = response.json()
        assert data["count"] == 1
        assert [(p["sku"], p["pk"]) for p in data["results"]] == [
            ("JAR-S", Product.objects.get(shop=channel, real_product__sku="JAR-S").pk)
        ]

    def test_keeps_pagination(self, authenticated_client, channel):
        response = authenticated_client.get(f"{V2}/{CH}/products/?sku__in=JAR-A,JAR-B,JAR-C&page_size=2")

        data = response.json()
        assert data["count"] == 3
        assert [p["sku"] for p in data["results"]] == ["JAR-A", "JAR-B"]
        assert data["next"] is not None

    def test_hundred_skus_are_accepted(self, authenticated_client, channel):
        query = ",".join(["JAR-A"] + [f"NOPE-{n}" for n in range(99)])

        assert _skus(authenticated_client, f"sku__in={query}") == ["JAR-A"]

    def test_repeats_do_not_count_toward_the_limit(self, authenticated_client, channel):
        assert _skus(authenticated_client, "sku__in=" + ",".join(["JAR-A"] * 150)) == ["JAR-A"]

    def test_more_than_hundred_skus_is_a_400_naming_the_parameter(self, authenticated_client, channel):
        query = ",".join(f"NOPE-{n}" for n in range(101))

        response = authenticated_client.get(f"{V2}/{CH}/products/?sku__in={query}")

        assert response.status_code == 400, response.content
        body = response.json()
        assert body["error"] == "VALIDATION_ERROR"
        assert [(d["field"], d["location"]) for d in body["details"]] == [("sku__in", "query")]
