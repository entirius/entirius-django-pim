---
title: System Features
description: The features every catalogue must have, how they are created, and how to add one.
---

Product fields such as the name, the URL key and the SEO fields are stored as values of **system features**
(`Feature` rows with `scope=SYSTEM`). The admin API and the CMS product form address them by idx. When the row is
missing, a value sent for it is dropped and the save still answers 200, so the rows have to be there.

## The Required Ones

| idx | Type | What it is |
|---|---|---|
| `name` | TEXT_T9N | Product name, required |
| `short_description`, `description` | TEXT_T9N | Descriptions |
| `url_key` | TEXT_T9N | Product page address |
| `size_table`, `rich_content` | JSON | Size chart, rich content blocks |
| `subname`, `subname2` | TEXT_T9N | Subtitles |
| `meta_title`, `meta_description` | TEXT_T9N | Title and description for search engines |
| `canonical_url` | VARCHAR255_T9N | Canonical address, when it is not the page's own |
| `og_image` | VARCHAR255 | Picture for social sharing, one for all languages |
| `noindex` | BOOL | `true` = search engines are asked not to index the product page |

The list is `REQUIRED_SYSTEM_FEATURES` in `services/system_features.py`. The other idxs of
`settings.SYSTEM_FEATURES_IDXS` (`badge`, `brand`, `volume`, the bundle limits …) are reserved but optional: a shop
creates them when it uses them, often with a type of its own.

## How They Get There

1. **`migrate`** creates the missing ones after every run, once the database has a channel.
2. **`manage.py pim_ensure_system_features`** does the same on demand. Run it in a first setup, after the first channel
   is created.
3. **Two configuration checks** tell when that was not enough: `pim.system_features` names the missing ones,
   `pim.system_feature_types` those whose type keeps the value in another field. The CMS shows both under Configuration
   Health; on the command line it is `manage.py check --database default --tag entirius_config`.

Rows are only created. An existing one keeps its type and flags, whoever set them.

A database without a channel is left alone on purpose: a shop's own fixtures load after `migrate`, some pin the primary
keys of their features, and rows created earlier would clash with them.

## Add a System Feature

1. Add the idx constant and the entry in `SYSTEM_FEATURES_IDXS` (`settings.py`); an SEO one also goes to
   `SEO_FEATURE_IDXS`.
2. Add it to `REQUIRED_SYSTEM_FEATURES`. Every installation gets it with its next `migrate`.
3. A newly reserved idx may already exist in a shop at another scope, and `Feature.save()` refuses that. Add a migration
   that moves such a row to SYSTEM scope, like `0064_noindex_system_scope`.
4. Return it in the product detail when the product form needs it (`_build_system_values`,
   `ProductDetailResponse`). A test fails when a field returned there is not on the required list.
5. Decide whether AI may write it: an address or a switch goes to `_NON_WRITABLE_IDXS` of the enrichment adapter.

Never create the row in a migration, and never only in a fixture. A migration runs before a shop's fixtures and clashes
with them; a fixture reaches only the installations that load it.

## The Fixture `pim-features-system`

It creates or updates `name` … `rich_content` by idx and stays for the installations that load it. A test keeps it equal
to the list. Reference a feature by idx in your own fixtures (`feature: [meta_title]`) and leave the `pk` out;
`dumpdata --natural-foreign --natural-primary` writes them this way.

## When the Type Is Wrong

A feature CSV sets the type of every feature it lists, the system ones included. A value sent under the key of the listed
type in the table above is then dropped. Correct the type in the CSV, import the features, and import the values again.
`og_image` is the exception: listed as a translated text it is read in that form too, and the check does not name it.
With `PIM_STRICT_UPDATE` on, a write under the wrong key answers 400 instead (see [Required Features](./required-features/)).
