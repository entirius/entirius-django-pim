# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Configuration checks (tag ``entirius_config``), shown in the CMS by django-munin.

Warnings only: a gap in the data must never stop ``migrate`` or ``runserver``. They read the database only when the run
passes one (``manage.py check --database default --tag entirius_config``, munin's endpoint), never at boot.
"""

from django.core import checks
from django.db import DEFAULT_DB_ALIAS

MISSING_CODE = "pim.system_features"
MISTYPED_CODE = "pim.system_feature_types"
FIX_URL = "https://github.com/entirius/entirius-django-pim/blob/master/docs/system-features.md"


class _Subject(dict):
    """Row metadata munin reads as a dict; ``manage.py check`` prints ``str(obj)`` as the label, so name the subject."""

    def __str__(self) -> str:
        return self["scope"]


@checks.register("entirius_config", MISSING_CODE)
def system_features_exist(app_configs=None, databases=None, **kwargs) -> list[checks.CheckMessage]:
    """A value saved under a system feature that does not exist is dropped without an error."""
    missing = _read(databases, "missing_system_features")
    if not missing:
        return []
    hint = (
        "What an editor types in these product fields is not saved. Run `manage.py pim_ensure_system_features`; one it "
        "does not create has its `magento_idx` taken by another feature."
    )
    return [_warning(MISSING_CODE, "System features are missing", hint, missing)]


@checks.register("entirius_config", MISTYPED_CODE)
def system_features_have_their_type(app_configs=None, databases=None, **kwargs) -> list[checks.CheckMessage]:
    """A type that keeps the value in another field than the product form sends drops it as well."""
    mistyped = _read(databases, "mistyped_system_features")
    if not mistyped:
        return []
    hint = (
        "What an editor types in these product fields is not saved. A type is never changed by itself, values are "
        "stored under it: correct it in the shop's feature CSV or fixture and import the values again."
    )
    return [_warning(MISTYPED_CODE, "System features have another type than the product form expects", hint, mistyped)]


def _read(databases, finder: str) -> list[str]:
    if DEFAULT_DB_ALIAS not in (databases or ()):
        return []
    from django_pim.services import system_features

    return getattr(system_features, finder)() if system_features.catalogue_in_use() else []


def _warning(code: str, title: str, hint: str, features: list[str]) -> checks.CheckMessage:
    subject = _Subject(scope=", ".join(features), state="unconfigured", severity="high", fix_url=FIX_URL)
    return checks.Warning(title, hint=hint, id=code, obj=subject)
