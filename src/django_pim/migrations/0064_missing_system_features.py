# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

# The SEO and subname features are reserved SYSTEM features: the product detail and the CMS product form depend on
# them and the admin API refuses to create scope-1 features, yet 0001 seeds only canonical_url/og_image and the
# system fixture used to overwrite those rows by pk. Create the missing ones by idx. An existing row is left as it is:
# changing its type would orphan the values stored under the old type.
#
# Values are spelled out rather than imported: migrations must stay frozen against the code moving underneath.

from django.db import migrations

SCOPE_SYSTEM = 1
VARCHAR255 = 3
VARCHAR255_T9N = 4
TEXT_T9N = 6

SYSTEM_FEATURES = [
    ("meta_title", TEXT_T9N, True, {"en": "Meta Title", "pl": "Meta tytuł"}),
    ("meta_description", TEXT_T9N, True, {"en": "Meta Description", "pl": "Meta opis"}),
    ("canonical_url", VARCHAR255_T9N, True, {"en": "Canonical URL", "pl": "Canonical URL"}),
    ("og_image", VARCHAR255, True, {"en": "OG Image", "pl": "OG Image"}),
    ("subname", TEXT_T9N, False, {"en": "Subname", "pl": "Podtytuł"}),
    ("subname2", TEXT_T9N, False, {"en": "Subname 2", "pl": "Podtytuł 2"}),
]


def create_missing_system_features(apps, schema_editor):
    Feature = apps.get_model("django_pim", "Feature")
    for idx, feature_type, is_seo, name_t9n in SYSTEM_FEATURES:
        Feature.objects.get_or_create(
            idx=idx,
            defaults={
                "scope": SCOPE_SYSTEM,
                "feature_type": feature_type,
                "name_t9n": name_t9n,
                "is_required": False,
                "is_visible": False,
                "is_filterable": False,
                "is_searchable": False,
                "is_comparable": False,
                "is_for_customization": False,
                "exclude_from_inheritance": False,
                "has_visual_asset": False,
                "is_seo": is_seo,
                "display_order": 10,
            },
        )


class Migration(migrations.Migration):
    dependencies = [
        ("django_pim", "0063_feature_in_feature_set_is_required"),
    ]

    operations = [
        migrations.RunPython(create_missing_system_features, migrations.RunPython.noop),
    ]
