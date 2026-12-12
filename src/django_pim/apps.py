# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from django.apps import AppConfig
from django.db.models.signals import post_migrate


class DjangoPimConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "django_pim"
    verbose_name = "Product Information Management"
    is_volkanos = True
    # Copied 1:1 from entirius-django-access cf538d2 catalogue defaults;
    # the access defaults stay until this module's release.
    access_areas = [
        {"key": "pim.products", "label": "Products and media"},
        {"key": "pim.categories", "label": "Categories and positions"},
        {"key": "pim.schema", "label": "Features, attributes, sets and link types"},
        {"key": "pim.attribute_values", "label": "Attribute values"},
        {"key": "pim.quality", "label": "Quality gaps"},
        {
            "key": "pim.product_delete",
            "label": "Delete products (SKU)",
            "levels": ("write",),
            "sensitive": ("destructive",),
        },
    ]
    # Every admin view carries its access_area; no route needs a path rule.
    access_route_rules = []

    def ready(self):
        from django_pim import checks  # noqa: F401
        from django_pim.services.system_features import ensure_after_migrate
        from django_pim.signals import handlers  # noqa: F401

        post_migrate.connect(ensure_after_migrate, sender=self, dispatch_uid="django_pim.ensure_system_features")
