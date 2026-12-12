# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""The system features pim and the CMS product form rely on: one list, created where a row is missing.

A feature the code writes or reads by idx belongs on ``REQUIRED_SYSTEM_FEATURES``, not in a migration (a fresh database
loads a shop's own fixtures after ``migrate`` and a seeded row clashes with them) and not only in a fixture (an
installation that does not load it stays without the feature, and a value saved under it is dropped). The list is
applied by three callers, so a new entry needs nothing else:

- ``post_migrate`` (``ensure_after_migrate``), once the database has a channel;
- ``manage.py pim_ensure_system_features``, for a database whose first channel came after ``migrate``;
- the configuration checks in ``django_pim.checks``, which name what is still missing or has another type.

Rows are only created. One that exists keeps its type and flags, the shop may have changed them.
"""

import logging
from dataclasses import dataclass

from django.db import DEFAULT_DB_ALIAS, connections, router
from django.db.migrations.executor import MigrationExecutor

from .. import settings
from ..models import Channel, Feature, FeatureScopeEnum, FeatureTypeEnum, ProductAttribute

logger = logging.getLogger("process")

APP_LABEL = "django_pim"


@dataclass(frozen=True)
class SystemFeature:
    """What a missing row is created with; everything not listed takes the model default."""

    idx: str
    feature_type: FeatureTypeEnum
    name_t9n: dict[str, str]
    display_order: int = 10
    is_required: bool = False
    is_visible: bool = False
    is_searchable: bool = False

    def build(self) -> Feature:
        return Feature(
            idx=self.idx,
            magento_idx=Feature.generate_magento_idx(self.idx),
            scope=FeatureScopeEnum.SYSTEM,
            feature_type=self.feature_type,
            name_t9n=dict(self.name_t9n),
            display_order=self.display_order,
            is_required=self.is_required,
            is_visible=self.is_visible,
            is_searchable=self.is_searchable,
            is_seo=self.idx in settings.SEO_FEATURE_IDXS,
        )


_T = FeatureTypeEnum

REQUIRED_SYSTEM_FEATURES = (
    SystemFeature(
        settings.SYSTEM_FEATURE_NAME_IDX,
        _T.TEXT_T9N,
        {"en": "Name", "pl": "Nazwa"},
        display_order=1,
        is_required=True,
        is_visible=True,
        is_searchable=True,
    ),
    SystemFeature(
        settings.SYSTEM_FEATURE_SHORT_DESCRIPTION_IDX,
        _T.TEXT_T9N,
        {"en": "Description Short", "pl": "Opis skrócony"},
        display_order=2,
        is_visible=True,
        is_searchable=True,
    ),
    SystemFeature(
        settings.SYSTEM_FEATURE_DESCRIPTION_IDX,
        _T.TEXT_T9N,
        {"en": "Description", "pl": "Opis"},
        display_order=3,
        is_visible=True,
        is_searchable=True,
    ),
    SystemFeature(
        settings.SYSTEM_FEATURE_URL_KEY_IDX,
        _T.TEXT_T9N,
        {"en": "Url key", "pl": "Url key"},
        display_order=4,
        is_searchable=True,
    ),
    SystemFeature(
        settings.SYSTEM_FEATURE_SIZE_TABLE_IDX,
        _T.JSON,
        {"en": "Size table", "pl": "Rozmiarówka"},
        display_order=5,
        is_searchable=True,
    ),
    SystemFeature(
        settings.SYSTEM_FEATURE_RICH_CONTENT_IDX,
        _T.JSON,
        {"en": "Rich Content", "pl": "Rich Content"},
        display_order=6,
    ),
    SystemFeature(settings.SYSTEM_FEATURE_SUBNAME_IDX, _T.TEXT_T9N, {"en": "Subname", "pl": "Podtytuł"}),
    SystemFeature(settings.SYSTEM_FEATURE_SUBNAME2_IDX, _T.TEXT_T9N, {"en": "Subname 2", "pl": "Podtytuł 2"}),
    SystemFeature(settings.SYSTEM_FEATURE_META_TITLE_IDX, _T.TEXT_T9N, {"en": "Meta Title", "pl": "Meta tytuł"}),
    SystemFeature(
        settings.SYSTEM_FEATURE_META_DESCRIPTION_IDX, _T.TEXT_T9N, {"en": "Meta Description", "pl": "Meta opis"}
    ),
    SystemFeature(
        settings.SYSTEM_FEATURE_CANONICAL_URL_IDX, _T.VARCHAR255_T9N, {"en": "Canonical URL", "pl": "Canonical URL"}
    ),
    SystemFeature(settings.SYSTEM_FEATURE_OG_IMAGE_IDX, _T.VARCHAR255, {"en": "OG Image", "pl": "OG Image"}),
    SystemFeature(settings.SYSTEM_FEATURE_NOINDEX_IDX, _T.BOOL, {"en": "No index", "pl": "Nie indeksuj"}),
)


def ensure_system_features(using: str = DEFAULT_DB_ALIAS) -> list[str]:
    """Create the missing rows and return their idxs.

    No signals: a feature created here is in no feature set and has no values yet. A row another process created in the
    meantime, or one whose ``magento_idx`` a shop's own feature already has, is skipped; the check names the latter.
    """
    missing = missing_system_features(using)
    if not missing:
        return []
    rows = [feature.build() for feature in REQUIRED_SYSTEM_FEATURES if feature.idx in missing]
    Feature.objects.using(using).bulk_create(rows, ignore_conflicts=True)
    still_missing = missing_system_features(using)
    return [idx for idx in missing if idx not in still_missing]


def missing_system_features(using: str = DEFAULT_DB_ALIAS) -> list[str]:
    stored = _stored_types(using)
    return [feature.idx for feature in REQUIRED_SYSTEM_FEATURES if feature.idx not in stored]


def mistyped_system_features(using: str = DEFAULT_DB_ALIAS) -> list[str]:
    """Stored rows whose type keeps the value in another field than the product form sends it in.

    TEXT_T9N against VARCHAR255_T9N is no difference: both keep ``value_txt_t9n``. A translated ``og_image`` is none
    either: the product detail, the CMS (by the stored type) and Matrix read both forms.
    """
    stored = _stored_types(using)
    field_of = ProductAttribute.get_value_name_by_feature_type
    return [
        f"{feature.idx} ({FeatureTypeEnum(stored[feature.idx]).name}, expected {feature.feature_type.name})"
        for feature in REQUIRED_SYSTEM_FEATURES
        if feature.idx in stored
        and field_of(stored[feature.idx]) != field_of(feature.feature_type)
        and not (
            feature.idx == settings.SYSTEM_FEATURE_OG_IMAGE_IDX and field_of(stored[feature.idx]) == "value_txt_t9n"
        )
    ]


def _stored_types(using: str) -> dict[str, int]:
    idxs = [feature.idx for feature in REQUIRED_SYSTEM_FEATURES]
    return dict(Feature.objects.using(using).filter(idx__in=idxs).values_list("idx", "feature_type"))


def catalogue_in_use(using: str = DEFAULT_DB_ALIAS) -> bool:
    """A channel exists and every pim migration is applied, so the models can be read.

    Without a channel nothing is created: the shop's own fixtures load next, and they may pin the feature pks.
    The order matters, the migration plan is the expensive question and every ``flush`` in a test asks it.
    """
    if Channel._meta.db_table not in connections[using].introspection.table_names():
        return False
    if not Channel.objects.using(using).exists():
        return False
    executor = MigrationExecutor(connections[using])
    return not executor.migration_plan(executor.loader.graph.leaf_nodes(APP_LABEL))


def ensure_after_migrate(sender, using: str = DEFAULT_DB_ALIAS, **kwargs) -> None:
    """``post_migrate`` receiver."""
    if not router.allow_migrate_model(using, Feature) or not catalogue_in_use(using):
        return
    if created := ensure_system_features(using):
        logger.info("pim: created missing system features: %s", ", ".join(created))
