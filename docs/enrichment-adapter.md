---
title: Enrichment Adapter
description: How PIM implements the enrichment adapter contract.
---

`src/django_pim/services/enrichment_adapter.py` is PIM's read/write boundary for the
[django-enrichment](../../django-enrichment/AGENTS.md) bus — the **referential** adapter (decision
D1: the adapter lives in the source module, not in the bus).

The bus never imports PIM. It loads this adapter lazily by dotted **module** path from the host
service's settings:

```python
ENRICHMENT_ADAPTERS = {"pim": "django_pim.services.enrichment_adapter"}
```

and calls five module-level functions (duck-typed against `django_enrichment.adapters.base`).
This file imports nothing from `django-enrichment` — the dependency points one way: bus → contract.

## Contract

| Function | Direction | Purpose |
|----------|-----------|---------|
| `resolve_targets(scope_spec, page=1)` | READ | A scope → a page of SKUs (lazy, channel-scoped) |
| `find_gaps(check, params, scope)` | READ | Quality-gap candidates from materialised `GapFinding` rows — see below |
| `read_current(*, subject_ref, target_kind, target_locator)` | READ | Authoritative current value → drift / diff / undo snapshot |
| `apply(proposal)` | WRITE | Write `proposed_value` into PIM (the only enrichment→PIM write site) |
| `revert(proposal)` | WRITE | Restore `current_snapshot` (single-level undo) |
| `build_context(*, subject_ref, channel, language)` | READ, optional | Compact prompt context — see below |
| `main_picture(*, subject_ref, channel)` | READ, optional | `(bytes, mime)` of the main picture; `ValueError` if none |
| `list_pictures(*, subject_ref, channel)` | READ, optional | `[{ref, label, url, is_main}]` of the product's pictures, main first then by position; `ref` = product-picture link pk, label = alt in the channel main language, else the file name |
| `picture(*, subject_ref, channel, picture_ref)` | READ, optional | `(bytes, mime)` of one picture by `list_pictures` ref; `LookupError` when it is not this product's |
| `main_pictures(*, channel, page=1)` | READ, optional | A page of the channel's main pictures `[{subject_ref, picture_ref, sha1, width, height}]` by product pk, database only (no file opened); products without a main picture are not listed, `sha1` is `""` when the picture has none; an empty page is the end |
| `pictures_by_sha1(*, sha1s)` | READ, optional | `{sha1: url}` of the stored pictures with these sha1s, missing ones left out: the thumbnails of the files the `comfy` kind checked, even after the product got another picture |
| `apply_modes(*, target_kind, target_locator)` | READ, optional | `["add", "replace"]` for a derived picture (locator has `source_picture_ref`), `[]` otherwise (video: add only) |
| `describe_fields(*, channel, language="")` | READ, optional | Field catalog — see below |
| `channel_languages(*, channel)` | READ, optional | Lowercase iso2 languages of the channel, main first |
| `make_locator(*, field_key, channel, language)` | READ, optional | `attribute_value` locator for a catalog field |
| `field_key(*, locator)` | READ, optional | Inverse of `make_locator`: the catalog key (`feature_idx`) of a locator |
| `category_of(subject_ref, *, channel=None)` | READ, optional | Memory ref `category:<idx>` of the first category by `(position, pk)`; None without one |

## Locator / value convention

The bus treats these as opaque — only this adapter reads them.

- `subject_ref` = product SKU
- `target_kind` = `"attribute_value"` (text) | `"picture"` (media) | `"feature_set"`
  (classification) | `"picture_alt"` (alt texts) | `"video"` (media)

| target_kind | `target_locator` | `proposed_value` | `current_snapshot` |
|-------------|------------------|------------------|--------------------|
| `attribute_value` | `{"channel", "language", "feature_idx"}` | `{"text": <value for that language>}` | `{"text": <raw stored value, "" if absent>}` |
| `attribute_value` (DECIMAL, BOOL) | `{"channel", "language", "feature_idx"}` | `{"value": "12.5"}` / `{"value": true}` | `{"value": <stored value in plain digits, or null>}` |
| `attribute_value` (LENGTH) | `{"channel", "language", "feature_idx"}` | `{"value": "6.5", "unit": "inch"}`; no `unit` means `DEFAULT_LENGTH_UNIT` | `{"value": <stored value in DEFAULT_LENGTH_UNIT, or null>}` |
| `attribute_value` (TEXT, VARCHAR255) | `{"channel", "language", "feature_idx"}` | `{"text": <value>}` | `{"text": <stored value, "" when none>}` |
| `attribute_value` (select) | `{"channel", "language": null, "feature_idx"}` | `{"option": <idx>}` / `{"options": [<idx>, ...]}` | `{"option": <idx, "" if none>}` / `{"options": [<sorted idxs>]}` |
| `picture` | `{"channel"}` | `{"op": "replace_main", "alt_t9n": {...}}` | `{"sha1", "role", "position", "alt_t9n", "url"}` of the old main, `{}` if none |
| `picture` (derived) | `{"channel", "source_picture_ref", "operation", "variant"}` | `{"op": "derived", "operation", "preset", "variant", "of"}` | `{"ref", "sha1", "position", "alt_t9n", "url"}` of the source picture, `{}` if gone |
| `feature_set` | `{"channel"}` | `{"featureset_idx": <idx of an existing FeatureSet>}` | `{"featureset_idx": <current idx, "" if product missing>}` |
| `picture_alt` | `{"channel", "language"}` | `{"alts": {"<picture_pk>": <alt for that language>}}` | `{"alts": {"<picture_pk>": <stored alt, "" if absent>}}` of ALL pictures, `{"alts": {}}` if product missing |
| `video` | `{"channel"}` | — (binary staged in the bus) | `{"files": [<stored names of linked VIDEO files>]}`, `{"files": []}` if product missing |

Scalar values (DECIMAL, BOOL, LENGTH, VARCHAR255, TEXT) are language-neutral: one row, `language` is ignored. A value
of the wrong type (`"fast"` for a decimal, a string for a bool, a number for text) or an unknown LENGTH unit raises
`ValueError` before anything is written. **apply** refuses an empty value; only **revert** may restore "held nothing",
and it does so through `product_service.clear_product_attribute` (the same change signal as any attribute write), not a
direct delete. The field catalog (`describe_fields`) does not list these types yet: the conformance kit's catalog
contract knows `text`, `html`, `select` and `multiselect` only.

Scope specs (`resolve_targets` / `find_gaps`):

```jsonc
{"mode": "list",   "module": "pim", "channel": "<idx>", "refs": ["SKU-1", "SKU-2"]}
{"mode": "filter", "module": "pim", "channel": "<idx>", "filters": {"is_enabled": true, "category_idx": "..."}}
{"mode": "gap",    "module": "pim", "check": "<GapDefinition.key>", "scope": {"channel": "<idx>", "language": "<iso2>"?}}
```

Only a whitelist of `list_products` kwargs is honoured in `filters`
(`search`, `is_enabled`, `visibility`, `product_class`, `category_idx`, `has_media`, `attribute_filters`) — anything
else is ignored, so a worker can't inject arbitrary query kwargs. `attribute_filters` is `{feature_idx: attribute_idx}`
(a select option, ANDed, as the product grid's `attr_*` filters); any other shape raises `ValueError`.

## Two gotchas the adapter owns (the bus stays dumb)

**1. Read-merge-write.** PIM's write path (`product_service.update_product` →
`_set_product_attributes`) deletes and recreates the whole attribute row per feature. Writing a
single language would wipe the others, so `apply`/`revert` read the current `value_txt_t9n`, merge
the one proposed language in, and write the full dict back.

**2. Inheritance override.** A write on a **secondary** (non-default) channel whose product inherits
the relevant feature would be clobbered by the next materialisation. So after writing, the language
is marked in `ProductAttribute.overridden_langs` — but **only** when inheritance is actually enabled
for that flag (`inherit_descriptions` for `DESCRIPTION_FEATURE_IDXS`, else `inherit_attributes`) on a
non-default channel. Default-channel writes set no override (the default channel is the inheritance
source). The attribute exists post-write, so the adapter sets `overridden_langs` directly rather than
going through `toggle_language_override` (which raises unless inheritance is enabled and the
attribute already exists).

`read_current` reads the **raw** `value_txt_t9n[language]`, never `ProductAttribute.get_value`
(which falls back across languages) — a fallback would make drift comparisons and undo restore the
wrong string.

## Classification writes (`target_kind=feature_set`)

The first **classification gap**: the AI resolves it by picking an existing PIM entity (a
`FeatureSet` idx, grounded by `GET feature-sets/` which returns idx/name/desc/is_default), not by
writing free text. Language-neutral — the locator carries no language, and the matching
`feature_set_default` findings are written with `language=NULL`.

`apply`/`revert` resolve `featureset_idx` (unknown or empty → `ValueError`, fail loud) and write via
`product.save(update_fields=["feature_set"])` — deliberately **not** a silent `.update()` (decision
PO 2026-06-10). The `post_save` signals must fire: the gap handler enqueues a recompute that clears
the structural finding and surfaces the now-applicable attribute gaps (the cascade), and Matrix
re-syncs set membership. No signal loop — the silent-`.update()` rule covers only the rollup columns
written *inside* detection.

## Alt-text writes (`target_kind=picture_alt`)

One proposal covers **all pictures of the product for one language** — the same granularity as the
`picture_alt_present` finding (one sparse row per `(product, language)`, all roles). Picture pks
travel as **string** keys: `proposed_value`/`current_snapshot` are JSON columns on the proposal and
JSON object keys are always strings; the adapter parses them back to ints (non-numeric →
`ValueError`).

Apply is a per-picture **read-merge-write** on `alt_text_t9n`: the proposed language is merged into
each picture's existing dict — sibling languages and pictures absent from the map are never touched.
All-or-nothing: every pk is validated against the product **before** any write and the batch runs in
one `transaction.atomic()`, so an unknown/foreign pk raises `ValueError` with zero partial writes.
Writes go through `pp.save(update_fields=["alt_text_t9n"])` so `post_save` fires the gap recompute
(the finding clears) and the Matrix sync (the read model picks the new alt up).

Empty-state semantics differ from `feature_set`: an apply with an empty `alts` map — or any
empty/whitespace alt string — is worker misuse (`ValueError`; an applied `""` would never clear
the finding and the enrichment loop would respawn the candidate forever). A **revert**, by
contrast, may restore `""` (a snapshotted empty state) and treats an empty snapshot
(`{"alts": {}}` — no pictures at intake) as a no-op.

## Derived picture writes (`op=derived`)

The image worker's outputs are processed copies of one product picture (`source_picture_ref` = the
product-picture link pk). The bus stores the operator's choice in `proposal.apply_mode`:

- `add` (default, and every bulk accept): upload the staged file, link it as a `general` picture after the
  product's last position, with the source's alt texts; `apply` returns `{"ref": <link pk>}` (the bus keeps it in
  `result_ref`) and `revert` deletes that link.
- `replace`: swap the file of the source link in place (role, position, alt texts stay); the old `Picture` stays
  in the pool as the undo anchor (`current_snapshot.sha1`), `revert` puts it back, `release_undo_anchor` GCs it
  once retention expires. A source removed before apply → `ValueError` (add instead).

## Video writes (`target_kind=video`)

`apply` reads the staged binary via `proposal.open_staged_file()`, uploads it through
`product_file_service.upload_file` (type VIDEO, SHA1 dedup, label = product name in the channel's
main language) and links it with `link_file_to_product`. The bus drops the staged copy after
apply, so `revert` unlinks the files listed in `applied_snapshot` but not in `current_snapshot`.
The `Files` row stays; only the link goes. An empty diff raises `ValueError` — apply always adds
one link, so a silent no-op would mark the proposal reverted while the video stays live. Apply
raises too when SHA1 dedup returns an existing non-VIDEO row (it would never show up in the
snapshots, so revert could not unlink it).

## Field catalog (`describe_fields`)

The AI studio builds its field pickers, prompts and response schemas from this catalog:

```jsonc
{"key": "<feature idx>", "label": "<name in language>", "type": "text|html|select|multiselect",
 "max_length": 255 | null, "translatable": true | false,
 "options": [{"value": "<attribute idx>", "label": "<name>"}], "options_truncated": false}  // selects only
```

- Fields = every feature of type VARCHAR255_T9N (`text`, `max_length` 255), TEXT_T9N (`html` — the CMS edits it
  with the wysiwyg editor) and SELECT / MULTISELECT. PIM features are global, so all channels see the same list;
  the channel only picks the label language. Scalar, JSON and datetime features are not writable here.
- SEO text (`is_seo` or `meta_title` / `meta_description`) is `text` with `max_length` 255 whatever its storage
  type — it lands in meta tags, so no markup and a cap. `url_key`, `canonical_url`, `og_image` and `noindex` drive
  routes and SEO, not content: they are never listed, `make_locator` rejects them, and `apply` refuses any
  `attribute_value` proposal that names them (`ValueError`, nothing written), whoever built the locator; `revert`
  may still restore a snapshot.
- Labels in `language`, then the channel's main language, then the idx. `language=""` = main language.
- Options ordered by `display_order`, `idx`; at most 200 per field (a window function caps them in SQL) with
  `options_truncated`. Three queries whatever the catalogue holds: channel, features, options.
- `make_locator` returns `{channel, language, feature_idx}` — `language` lowercased for text, `None` for selects;
  unknown or non-writable field, or a text field without a language → `ValueError`.
- `field_key(locator=...)` returns `locator.get("feature_idx")` — None for `picture_alt` and `video` locators,
  which carry no catalog field (the bus then revises without catalog meta). Without it the bus falls back to
  `locator["field"]`, which PIM locators never carry, so corrections would run without the field's catalog entry.
- `category_of` lets category-scoped memory (SEO briefs) be shared by the products of one category. The ref is
  `category:<idx>` so it cannot collide with a SKU under the same `subject_module`; `channel` picks that channel's
  product, without it the first link across channels carrying the SKU wins.
- Conformance: `tests/test_enrichment_conformance.py` runs the enrichment adapter conformance kit for text, select,
  multiselect and video targets (video through a small bus stand-in that stages the binary and records
  `applied_snapshot`, as `apply_service` does). Until the kit ships in an enrichment release the module skips
  unless the kit is installed by hand: `uv pip install -e ../entirius-django-enrichment`.

## Select writes (`attribute_value` on SELECT / MULTISELECT)

`read_current` returns the chosen option idxs (multiselect sorted, so drift ignores row order).
`apply` / `revert` validate the value shape (`{"option": str}` for SELECT, `{"options": [str]}` for MULTISELECT)
and every idx against the feature's options — an unknown idx or one of another feature raises `ValueError` before
anything is written. `""` / `[]` clears the feature (that is how revert restores "no value"). The write goes
through `product_service.update_product` (`attribute_idx` / `attribute_idxs`); on an inheriting secondary channel
every row is marked `overridden_langs=["*"]`, the marker `inheritance_service` uses for language-neutral values.
A cleared select on an inheriting channel would leave no row to mark (the next materialisation would refill it),
so `apply` refuses it with `ValueError` — disable attribute inheritance first. `revert` may clear it: the refill
restores the inherited state the snapshot recorded.

## Prompt context (`build_context`)

`{sku, name, brand, category, attributes: {feature_idx: text}, description, short_description}`.
Values come in `language` and fall back to the channel's main language; the name — the product's identity, also its
label in review (the bus names a subject by it) — then to any language it has. Select attributes resolve
to the option name (multiselect names joined with `, `); JSON and datetime features are skipped. Text is stripped of markup and HTML
comments (no hidden prompt injection, no tags cut mid-way) before capping. Caps keep the payload
around 4 KB: description 1200 chars, short description 300, other values (category included) 100,
at most 20 attributes. It runs
for every product and language, so the query count is constant (5): channel, product, main language,
attributes, first category.

## find_gaps

`check` = a `GapDefinition.key`; unknown → `ValueError` (the bus surfaces it as a 400).
`scope.channel` is required; `scope.language` optionally narrows (language-neutral `NULL` findings
are kept alongside, mirroring `gap_query_service`). `params` is accepted per the cross-module
contract but **ignored** — PIM's rule parameters live on the `GapDefinition` row itself.

Reads the **materialised** `GapFinding` table (never recomputes live):

- `inherited=False` only — an inherited gap is fixed on the source channel; writing on an
  inheriting channel would create unwanted `overridden_langs` overrides.
- Deep-muted targets are absent for free: a `GapExemption` stops detection from ever writing the
  finding (see `docs/quality.md` § Implementation Notes).
- Stable paging by `(product_id, language)`, page size 100 (`scope["page"]`, injected by the bus).

One finding → one plain-dict candidate (gaps-per-module shape):

```jsonc
{
  "target_module": "pim", "target_type": "product", "subject_ref": "<sku>",
  "priority": "critical|warning", "definition_key": "<rule key>",
  // feature checks:
  "target_kind": "attribute_value",
  "target_locator": {"channel": "<idx>", "language": "<iso2|null>", "feature_idx": "<idx>"}
  // picture_present:     target_kind="picture",     target_locator={"channel": "<idx>"}
  // picture_alt_present: target_kind="picture_alt", target_locator={"channel": "<idx>", "language": "<iso2>"}
  // feature_set_default: target_kind="feature_set", target_locator={"channel": "<idx>"}
}
```

The bus post-filters these against in-flight proposals and re-pulls page 1 as a work queue —
that contract lives bus-side (`django-enrichment` `docs/spawn-surfaces.md` § Gap spawn).

## Scope limits

- `attribute_value` writes `*_T9N` text and select/multiselect options only: `apply`/`revert` raise `ValueError`
  for other features (a t9n payload sent to a scalar feature would otherwise be silently dropped by
  `_set_product_attributes`).
- Mass async apply is not part of this adapter.

## Tests

`tests/test_enrichment_adapter.py` — read-merge-write (sibling languages preserved), override on an
inheriting secondary channel vs none on the default channel, `revert`, `resolve_targets`
filter/list, non-t9n rejection, field catalog (shapes, label fallback, option cap, query count), select and
multiselect read/apply/revert and option validation. Run inside Docker:

```bash
PIM_TEST_DB_HOST=db python -m pytest tests/test_enrichment_adapter.py -q
```

## Summary

`services/enrichment_adapter.py` is PIM's read/write boundary for the **django-enrichment** bus —
the *referential* adapter (the adapter lives in the source module, not the bus). The
bus loads it lazily by dotted module path from the host service's `ENRICHMENT_ADAPTERS = {"pim":
"django_pim.services.enrichment_adapter"}` and calls five duck-typed module-level functions
(`resolve_targets`, `find_gaps`, `read_current`, `apply`, `revert`). It imports nothing from
django-enrichment — the dependency points one way (bus → contract).

Two gotchas it owns so the bus stays dumb: **read-merge-write** (PIM's write path replaces the whole
`value_txt_t9n` per feature, so a single-language write merges into the full dict — never lose
sibling languages) and **inheritance override** (a write on an inheriting secondary channel marks
the language in `overridden_langs` so materialisation won't clobber it; no-op on the default channel
or non-inheriting products). Five target_kinds: `attribute_value` (text, `*_T9N` features),
`picture` (replace_main), `feature_set` (classification — AI picks an existing set idx;
apply uses `product.save(update_fields=["feature_set"])` so the gap-recompute cascade and Matrix
sync fire), `category` (classification — AI picks existing categories,
`{"category_idxs": [...]}`, full-replace via `product_service.update_product`; apply requires a
non-empty list, revert restores the snapshot incl. empty = "no categories"; pairs with the
`category_present` gap), `picture_alt` (alt texts, one proposal =
ALL pictures × ONE language, `{"alts": {"<picture_pk>": alt}}` with STRING pk keys (JSON), per-picture
read-merge-write on `alt_text_t9n`, all-or-nothing via `transaction.atomic`, writes through
`pp.save(update_fields=["alt_text_t9n"])`). `find_gaps`
reads materialised `GapFinding` rows (`check` = `GapDefinition.key`, `inherited` excluded,
deep-muted targets absent by construction) and returns plain-dict candidates — the full contract is above.
