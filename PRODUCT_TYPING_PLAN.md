# Product typing plan

Status, 2026-12-24: all seven phases are done.

## Goal

Searching for plain blueberries returns plain blueberries. The database records what each product is, and search makes no LLM calls. Only the chat agent keeps using an LLM.

## Model: one type, any number of labels

- **Type** is what the product is: blueberries, blueberry yoghurt, milk, oat drink, shampoo. Types are granular.
- **Labels** describe it and become filters.

| Label group | Examples |
|---|---|
| Form | fresh, frozen, canned, jarred, dried, cured, smoked |
| Diet and origin | bio, lactose-free, gluten-free, plant-based, vegan, local farm |
| Type-specific | fat content (milk), in oil or brine (tuna), anti-dandruff (shampoo) |

A label is stored with its evidence (store badge, category, ingredients or name). A missing label means "not known", not "no": a product without a lactose-free mark is never claimed to contain lactose.

Plant-based drinks are their own types (oat drink, soy drink) with a plant-based label, so they never appear under milk.

## What the stores provide

| Source | Rohlík | Košík |
|---|---|---|
| Category path | yes | yes |
| Products in a category | yes | yes |
| Bulk product and price lookup | yes | not checked |
| Ingredients | separate request | product response, sometimes empty |
| Ready-made labels | badges such as bio | pictographs such as bio, nonLactose, vegan |
| Barcode | yes | not seen |

These are undocumented endpoints and can change. Ingest must fail loudly and keep the last good data.

## Database

| Table | Holds |
|---|---|
| `products` | one row per (store, product ID): name, brand, category path, ingredients, barcode, raw metadata, first and last seen |
| `product_classification` | type, status (automatic, manual, needs review, not tracked), reason, rules version, time |
| `product_labels` | label, value, evidence |
| `classification_history` | every change, for auditing |

Type definitions live in readable files in the repository: names and Czech/English aliases, allowed store categories, required and excluded words, default form.

Raw metadata is kept for every product ingested, including unmatched ones. A type added later is applied to them without fetching again.

Price snapshots already store the product ID, so they join to these tables.

## Classification and review

1. Rules decide from category, name and ingredients.
2. Unclear cases go to a review queue: unmapped category, two matching types, or ingredients that contradict the name.
3. A manual decision is permanent for that store's product ID.
4. Queued products are left out of type results and price history.

Auditing: every assignment has a reason and a history; renamed or recategorized products are rechecked; you spot-check a random sample of automatic results; a rule change shows what would move before it is applied.

## Search behavior

1. Words that name a label are set aside as filters ("frozen", "bio", in Czech or English).
2. The rest must match a type alias as a whole. Leftover words are never ignored.
3. Results are that type's products in the chosen or default form, sorted by price per unit.
4. Filter chips list only the labels present for that type.
5. If nothing matches, store text matches are shown marked "unverified" and never enter price history.

| Search | Result |
|---|---|
| blueberries | type blueberries, fresh switched on |
| frozen blueberries | type blueberries, frozen switched on |
| blueberry jelly | the blueberry jam or jelly type; until it is defined, unverified matches, never blueberries |

A product that is two things (hair and body wash) appears under both, listed after the single-purpose ones under its second type and left out of that type's price history.

Every type has a default form. Produce defaults to fresh and tuna to canned; each other type's default is set in its definition. Milk shows fresh and long-life as separate groups.

A mix that contains a fruit (a raspberry and blueberry pack, apple and blueberry jam) appears under that fruit, labelled as a mix and listed after the plain products. Mixes are left out of a plain type's price history.

The comparison page reads these typed results. Nothing in the tables is specific to Rohlík or Košík, so another store needs only a new ingest adapter and category mapping.

## Backups of manual labels

A nightly scheduled job on the server exports manual labels to private storage outside the server, with dated copies. A restore command loads an export into an empty database. A failed export is reported rather than skipped silently. The existing deploy backups stay on the server itself, so they do not cover losing it.

## Progress

- Phase 1: examples in `tests/fixtures/product_typing/`.
- Phase 2: catalog and import built (`scripts/ingest_catalog.py`, categories in `config/catalog_categories.yaml`). The first pilot import stored 670 Rohlík and 849 Košík products.
- Phase 3: rules in `config/product_types.yaml`, applied by `scripts/classify_catalog.py`. On the pilot catalog: 1,300 typed, 173 not tracked, 46 awaiting review.
- Where a store's name and category do not say whether a milk is fresh or long-life, the Košík description is checked for UHT, and labels read from package photos are kept in `config/product_overrides.yaml`. All 84 pilot milks now have one of the two.
- A wash for hair and body is both a shampoo and a body wash. Shower gel categories are not imported yet, so body wash coverage is partial.
- Phase 4: the Review tab (admin only) has the queue and an audit view. Manual labels export to `BACKUP_DESTINATION` nightly, or with `scripts/backup_labels.py`, which also restores. Running the import now classifies new products, so they appear in the queue. A restore into an empty database is tested. Setup is described below.
- Cereals (granola, muesli, porridge, oats, other flakes, breakfast cereal), meal drinks and powders, and every fruit as its own type are now classified. Dried fruit is its fruit plus the `dried` label; added sugar is the `added_sugar` label rather than a reason to reject it. Rohlík's "Ready to drink" category is left out because it is mostly cocktails. A search for "dried fruit" uses the `fruit` group.
- Alcohol and supplements are classified (3,569 products from both stores). Each drink is its own type; tuzemák is separate from rum. Alcohol-free versions keep the type and get the `alcohol_free` label, and a plain search shows the `alcoholic` ones. Anything the store does not mark as alcohol-free counts as alcoholic. Wine colour, beer style, packaging and gift packs are labels. Prestige wines whose name and shelf give no colour have no colour label. Supplements without a type of their own (ashwagandha, ginkgo, herbal elixirs and similar) are `other_supplement`. Košík's Dr. Max pharmacy shelf (752 products) is left out because Rohlík has no counterpart. Košík returns at most 560 products per category, so its wines are imported by subcategory. A plain "rum" search also shows products labelled `flavoured` (user decision, 2026-12-24).
- Phase 5: the rest of the 257 tracked items (15,068 more products from both stores, 20,709 in all, none awaiting review). Every tracked search names a type; all have products in at least one store except conference pears and idared apples, which neither store listed on 2026-12-24. Things learned:
  - When a product's shelf matches several rule sections, the most specific shelf decides ("Jams, honey > Honey" is honey).
  - A broad search such as "cheese", "chicken", "beef", "cream" or "oil" is a group and shows all its types. A phrase such as "greek yogurt" or "ground coffee" means a type plus labels.
  - A label that cannot apply to the type is not ignored: "rose yoghurt" is not understood rather than answered with plain yoghurt.
  - Defaults: herbs, lentils and chickpeas dried; kidney beans canned; meat, eggs and most packaged goods have none.
  - Made-from products have their own types so that plain searches stay plain: herb butter, vegetable quark spread, breaded fish, sweet rolls, microgreens, trail mix, kimchi.
  - Brand names that contain a food word (Vodňanské Kuře, České houby, Kostelecké, Datlea) are excluded from the matching patterns.
- Phase 6: search, comparison, discounts and the price tracker read the database. A test fails if any of them calls a model or the network for a known product.
  - Current prices are in the `current_prices` table, refreshed in bulk once a day, one store after the other to save memory (roughly 10 minutes, in the background). A store that fails keeps its last prices, which are shown with their date and left out of price history.
  - The server checks hourly whether the rules changed and reclassifies the catalog itself (about 7 seconds, 140 MB). Manual labels are never overwritten.
  - An unknown search shows the stores' own text matches as unverified, with no best price. Voice answers that it does not know the product.
  - Near-expiry prices are shown as discounts and never count as the best price.
  - Rohlík Xtra prices are ignored everywhere, because they need a paid membership (user decision, 2026-12-25). 6,400 recorded ones were replaced with the regular price by `scripts/correct_member_prices.py`, which can undo it.
  - ČSÚ statistics are paired with tracked items by an explicit list instead of similarity.
  - Rohlík's products, prices and stock depend on the warehouse serving the delivery address; without one it guesses from the caller's location. All Rohlík reads now set `ROHLIK_DELIVERY_ADDRESS` first (default: a public square in Vinohrady, warehouse 8791). A refresh answered by another warehouse is refused and the last prices are kept. Rohlík prices recorded from a development computer before 2026-12-24 may come from warehouse 8801; phase 7 left those runs out.
  - From phase 6 on, price history records only products of the right type.
  - Košík keeps sold-out products in its listings with `maxInCart: 0`. They count as out of stock.
- Phase 7: recorded store prices are judged by the same rules (`app/services/history_cleanup.py`). A price counts for an item only if the tracker would accept that product for it today.
  - Prices that do not count get a reason in the `excluded` column (other product, other variety, other form, other unit, other warehouse) and are left out of charts and averages. Nothing is deleted. Whether a price is a bio or frozen variant now follows the product's labels.
  - Each line keeps the unit it has mostly used, and the tracker prefers that unit. Some items still have a different unit at each store (cucumber per piece at Košík, per kg at Rohlík), so their lines cannot be compared with each other.
  - The server repeats this hourly, so a rule change or a manual label also corrects past prices.
  - On 2026-12-24, 17,437 of 20,530 store prices counted. ČSÚ, BLS and manually entered prices are not judged.
  - Whole runs can be left out in `config/excluded_price_runs.yaml`. It lists the four Rohlík runs recorded through the other warehouse.
  - 149 discontinued products were looked up by ID and added to the catalog. 19 that the stores no longer know have their type in `config/product_overrides.yaml`.
- Phase 8: the stores' other shelves are imported: nuts and seeds, savoury snacks, deli and tinned goods, ready meals, plant-based food, sweets, cleaning, personal care and pet food. Left out: baby goods, pharmacy, tobacco, toys, homeware, gift sets and make-up. This added 12,574 products (33,543 in total); 10 of them need a manual label.
  - Sections marked `shelf: true` decide alone for the shelves they cover, before the general sections, and the first match in the file wins. Without this a flavour could decide: cat food with tuna became tuna.
  - Each nut and seed is its own type with salted, unsalted, roasted and raw labels. Nut mixes are separate from trail mix, which has fruit. "Nuts", "seeds", "snacks", "sweets" and "spreads" are groups.
- One-off products that no general rule should cover have their type set in `config/product_overrides.yaml`. The pilot review queue is empty.
- Košík category listings leave out products that are currently unavailable. They enter the catalog on the first import after they return. Reclassifying old price history (phase 7) will need to fetch missing ones by ID.
- The app imports new products itself, once a week per store, just before a daily price refresh (`app/services/catalog_update.py`). New products get a type and a price the same day; ones the rules cannot decide go to the review queue.
  - Every category is listed, but details are read only for new or renamed products and those read more than 30 days ago, at most 2,000 per store per run. If new products are left over, the import continues the next day.
  - A failed import leaves that store's catalog as it was and is retried the next day. Up to 5% of categories may fail, for example when a store removes one. The Review tab shows the last import and any skipped categories.
  - Products a store no longer lists stay in the catalog, because price history refers to them. They have no available price, so searches leave them out. The Review tab shows how many there are.
  - Rohlík allows few requests to its search page, which the import needs only for the names of categories it has never seen.
  - After adding categories to `config/catalog_categories.yaml`, run `scripts/ingest_catalog.py` to import them at once. `--all` reads every product again.

## Labelling locally

Label in the app on your own machine (your address must be in `ADMIN_EMAILS` in `.env`), then run `scripts/push_labels.sh`. It backs up the production database, shows what would change and asks before writing. Only labels travel; never copy the database file to the server. A newer decision made on the live site is kept. "Back to automatic" is not sent, so undo an already pushed label on the live site.

## Combining the local and production databases

`scripts/sync_databases.sh` copies rows that one side has and the other lacks, in both directions, using `scripts/merge_databases.py`. It only inserts: no row is changed or removed. It backs up both sides, shows the counts and asks before writing to production. Accounts and chats are not touched. It adds only products the server has not classified yet. A rule change that retypes existing products travels with the deploy: from phase 6 on, the server applies changed rules itself.

Up to phase 5 the app deletes discount scans older than seven days. From phase 6 on it neither writes nor deletes them.

## Failure emails

The server emails you when a price refresh, product import, backup or the daily price check fails, once a day while it lasts, and again when it works. Emails go from a Gmail account to itself. They cannot tell you that the server itself is down.

Run once, after deploying: create an app password at https://myaccount.google.com/apppasswords (this needs 2-Step Verification), then run `scripts/setup_email_alerts.sh`. It saves both on the server only and sends a test email. Without these settings no email is sent, so a development copy stays quiet.

## Setting up the off-server backup

The server backs up to Google Drive nightly: the manual labels as a dated JSON file (all kept) and the databases as one dated archive (newest 14 kept). The databases include accounts and chats, so keep the folder private. The Review tab shows the last backup or why it failed.

Run once, after deploying:

1. In the Google Cloud console, open Google Auth Platform > Clients and create a client of type "Desktop app".
2. Under Audience, check that the publishing status is "In production". In "Testing", Google ends the access after seven days.
3. Run `scripts/setup_drive_backup.sh`. It asks for the client ID and secret, opens the browser for permission, sets up the server and makes the first backup.

The server only gets access to files this backup created, not to the rest of the Drive. `BACKUP_DESTINATION` is set on the server only, so that a development copy does not mix its data in.

To restore labels: download a `manual-labels-*.json` file, then `python -m scripts.backup_labels restore FILE`. To restore everything: stop the service, unpack a `grocery-databases-*.tar.gz` into `data/`, delete the old `*.db-wal` and `*.db-shm` files there, and start the service.

## Phases

Each phase ends with something you can check.

| Phase | Work | Check |
|---|---|---|
| 1 | Reviewed example set and tests | you approve the expected results |
| 2 | `products` table and category ingest; app behavior unchanged | catalog counts and samples |
| 3 | Classifier and labels for a pilot: berries, milk, tuna, shampoo | you review pilot results |
| 4 | Review page next to manual price entry, with audit view; nightly label export and restore | you label the queue; a test restore succeeds |
| 5 | Definitions for the rest of the 257 tracked items | coverage and queue size per category |
| 6 | Move search, compare, price tracker and discounts to the database; remove LLM filtering, translation calls and embeddings | tests show no LLM calls |
| 7 | Reclassify price history, after a database backup; rows that no longer qualify are excluded, not deleted | before and after comparison |

Expansion past the tracked items is [issue #1](https://github.com/hbeychaner/grocery_planner/issues/1).

## Decisions made

- Produce defaults to fresh; every type has a default form.
- Review happens on a page in the app.
- Manual labels live in the production database and are backed up automatically.
- Jam is one type with a fruit filter. Goat milk is milk with a goat label. Dry shampoo is separate from shampoo. Tuna salads and meals are separate from tuna. A hair and body wash is both a shampoo and a body wash.

Further type-by-type questions will come to you during phases 3 and 5.

## Not yet examined

- The Kupi flyer source, used by the compare API: it may have no stable product IDs or categories.
- ČSÚ and BLS averages are attached to tracked items, not products, and stay that way.
- How many requests a full ingest of the tracked categories takes.
