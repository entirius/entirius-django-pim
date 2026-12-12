# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

# `noindex` became a reserved system feature idx in 3.12.0. `Feature.save()` asserts that a reserved idx is only used at
# SYSTEM scope, so a catalogue that already has its own `noindex` would raise AssertionError on every save of that row.
# This only aligns an existing row; a missing one is created by `services/system_features.py`, never by a migration.
#
# The idx is spelled out rather than imported: migrations must stay frozen against the code moving underneath them.

from django.db import migrations

NOINDEX_IDX = "noindex"
SCOPE_SYSTEM = 1


def promote_noindex_to_system(apps, schema_editor):
    Feature = apps.get_model("django_pim", "Feature")
    Feature.objects.using(schema_editor.connection.alias).filter(idx=NOINDEX_IDX).exclude(scope=SCOPE_SYSTEM).update(
        scope=SCOPE_SYSTEM
    )


class Migration(migrations.Migration):
    dependencies = [
        ("django_pim", "0063_feature_in_feature_set_is_required"),
    ]

    operations = [
        # Irreversible by design: the original scope is not recoverable.
        migrations.RunPython(promote_noindex_to_system, migrations.RunPython.noop),
    ]
