# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Create the system features the product form relies on where they are missing.

``migrate`` does the same once the database has a channel, so this is for the first setup: a channel created after
``migrate``. A second run finds nothing. Existing rows are never changed.

Usage:
  python manage.py pim_ensure_system_features
"""

from django.core.management.base import BaseCommand

from django_pim.services.system_features import ensure_system_features


class Command(BaseCommand):
    help = "Create the missing system features (name, url_key, meta_title, noindex …); never changes existing ones."

    def handle(self, *args, **options):
        created = ensure_system_features()
        self.stdout.write(f"Created: {', '.join(created)}" if created else "Nothing to create.")
