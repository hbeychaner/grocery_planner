---
name: shelf-prices
description: Read prices from photos of physical grocery store shelves and save them as in-store prices in this app. Use when the user shares photos of store shelves or price tags (in chat or in a folder), or asks to add, import or record in-store prices from photos.
---

# In-store prices from shelf photos

You read the photos yourself, in this chat. Do not add a vision API or any LLM call to the app. The user approves every price before it is saved.

## 1. Get the visit

- You need the **shop** and the **date** of each visit. A folder named like `2026-12-24 Albert` gives both; a photo's EXIF date is a good hint for the date. If either is missing, ask once for all photos together. Never guess the shop from the shelf.
- Photos come in the chat or in the Google Drive folder "Grocery shelf photos", one subfolder per visit. Photos in the folder keep their full resolution; chat may shrink them.
- Never change the originals. Put crops and converted copies in the session's scratch directory. Convert HEIC with `sips -s format jpeg`.

## 2. Read the tags

Look at the whole photo first, then crop each row of tags (`sips` or Pillow) and enlarge it until the small print is readable. For each tag note:

- **Product and brand** as printed, in Czech, without the package size.
- **Price** paid now, and the **regular price** if there is one.
- **Package size** from the tag, or from the package itself.
- **Printed unit price** (Kč/kg, Kč/l): use it only to check. Price ÷ size must match it within rounding. If it does not, you misread something: look again.

What counts as a sale:

- "AKCE", "sleva" or a crossed-out price: `sale`.
- A price only for card or app holders: `loyalty`. The price without the card is the regular price.
- "Trvale nízká cena" or "Trvale nízké" is a normal price, even on a yellow tag. Colour alone does not make a sale.
- "2 + 1" and "from 2 pieces" are not the price of one package. Record the single price and mention the offer.

Match each tag to the product above or below it, as that shop's shelves show it. Tags are often next to the wrong product, so trust the tag's text over what stands behind it. The same tag may appear in two photos: keep one.

Never fill in what you cannot read. Leave the field blank, mark the row unreadable and say what is missing.

## 3. Match to tracked items

- List the tracked items with `PriceHistoryService().list_tracked_items()` from `app.services.price_history`.
- Find the type with the app's own rules, not by feel: `classify` in `app.services.product_typing`, given the name and a category for the shelf. A bare name is often not enough. Take a real category path of similar products from the `products` table in `data/price_history.db`.
- The item must be the same thing: salted cashews in a mix are not `cashews`, and flavoured yoghurt is not plain `yoghurt`.
- Items that are not tracked stay in the list, marked as new. The user decides for each whether to add or skip it.

## 4. Let the user review

Show one table per visit: number, product, brand, size, price, regular price, sale, unit price, item, and a note for anything uncertain. Put the uncertain and new rows first. Ask for corrections and for which new items to add. Save nothing before the user approves the list.

## 5. Save

Write the approved rows to `data/shelf_visits/<date>-<shop>.csv` (`data/` is not in git):

```
grocer,date,item,product,brand,price,regular_price,sale,size,unit,track
Albert,2026-12-24,milk,Polotučné mléko,Tatra,19.90,24.90,loyalty,1,l,
```

- `sale` is empty, `sale` or `loyalty`. `unit` is kg, g, l, ml or pcs.
- `track` is a category, only for a new item the user chose to add. Use an existing category, such as fruits, vegetables, dairy, meat, seafood, bakery, pantry, spices, baking, beverages, desserts or goods.
- `item` is the plain type in English, like the other tracked items.

```bash
.venv/bin/python -m scripts.import_shelf_prices data/shelf_visits/FILE.csv          # preview
.venv/bin/python -m scripts.import_shelf_prices data/shelf_visits/FILE.csv --apply  # save locally
```

One bad row stops the whole file. Running a file twice adds nothing. To correct a saved price, delete it in the app under "Add in-store prices", then import again.

## 6. Finish

Report how many were saved, skipped and unreadable. The prices are now in the local database only. `scripts/sync_databases.sh` sends them to the live site: it backs up both sides, copies everything missing in both directions and asks first. Run it only when the user agrees.
