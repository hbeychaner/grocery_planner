# Product typing examples for review

131 real products from Rohlík and Košík and 23 searches. These are my proposed answers: correct anything that is wrong.

## Decisions applied

- Jam is one type with a fruit filter.
- Milk shows fresh and long-life as separate groups. Goat milk is milk with a goat label.
- A mix containing a fruit appears under that fruit, labelled as a mix and listed after the plain products.
- Dry shampoo is its own type. A plain tuna search shows canned.

## Searches

| Search | Type | Filters on | Expected results | Mixes listed after |
|---|---|---|---|---|
| blueberries | blueberries | fresh (default) | 4, e.g. Borůvky, balení; Borůvky kanadské XXL balení, bedýnka | 2 |
| borůvky | blueberries | fresh (default) | 4, e.g. Borůvky, balení; Borůvky kanadské XXL balení, bedýnka | 2 |
| frozen blueberries | blueberries | frozen | 6, e.g. Alnatura BIO Borůvky; ALNATURA BIO Borůvky neslazené | none |
| mražené borůvky | blueberries | frozen | 6, e.g. Alnatura BIO Borůvky; ALNATURA BIO Borůvky neslazené | none |
| freeze-dried blueberries | blueberries | freeze_dried | 2, e.g. Šufan Borůvky lesní lyofilizované; BONITAS Borůvky celé | 3 |
| bio blueberries | blueberries | bio, fresh (default) | 1, e.g. BIO borůvky, vanička | none |
| raspberries | raspberries | fresh (default) | 2, e.g. Maliny čerstvé, vanička; Maliny, vanička | 2 |
| frozen strawberries | strawberries | frozen | 2, e.g. Agro Jesenice Jahody; Alnatura BIO Jahody | none |
| blueberry jam | jam | flavour:blueberry | 7, e.g. Marmelády s příběhem Borůvkový džem bez cukru výběrový; Bonne Maman džem borůvkový | 2 |
| blueberry jelly | jam | flavour:blueberry | 7, e.g. Marmelády s příběhem Borůvkový džem bez cukru výběrový; Bonne Maman džem borůvkový | 2 |
| borůvkový džem | jam | flavour:blueberry | 7, e.g. Marmelády s příběhem Borůvkový džem bez cukru výběrový; Bonne Maman džem borůvkový | 2 |
| blueberry yogurt | yoghurt | flavour:blueberry | 6, e.g. Hollandia Selský jogurt borůvka; Agrola Jogurt borůvka | none |
| milk | milk | none | fresh 12, long-life 10 | none |
| lactose free milk | milk | lactose_free | fresh 1, long-life 5 | none |
| semi-skimmed milk | milk | semi_skimmed | fresh 3, long-life 5 | none |
| oat milk | oat_drink | none | 8, e.g. Oatly! Ovesný nápoj Barista Edition; OATLY Ovesný nápoj Barista | none |
| tuna | tuna | canned (default) | 10, e.g. Kitchin Tuňák celý v přírodním nálevu; Rio Mare Tuňák ve vlastní šťávě | none |
| fresh tuna | tuna | fresh | 3, e.g. Tuňák steak; Rybářství Chlumec Tuňák steak bez kůže rozmrazený chlazený | none |
| tuna in olive oil | tuna | olive_oil, canned (default) | 2, e.g. Kitchin Tuňák celý v extra panenském olivovém oleji; Rio Mare Tuňák v olivovém oleji | none |
| shampoo | shampoo | none | 11, e.g. Pantene Intensive Repair šampon; Nivea Volume care šampon na vlasy | none |
| anti-dandruff shampoo | shampoo | anti_dandruff | 4, e.g. Head & Shoulders Classic Clean šampon proti lupům; ISANA Šampon proti lupům | none |
| dry shampoo | dry_shampoo | none | 3, e.g. Batiste Cherry Suchý šampon; Batiste Fresh Suchý šampon | none |
| blueberry pancakes | none defined | none | unverified text matches only | none |

## Products by type

### blueberries

| Product | Store | Labels |
|---|---|---|
| Borůvky, balení | Rohlík | fresh |
| Borůvky kanadské XXL balení, bedýnka | Rohlík | fresh |
| Borůvky kanadské, vanička | Košík | fresh |
| BIO borůvky, vanička | Rohlík | fresh, bio |
| Alnatura BIO Borůvky | Rohlík | frozen, bio |
| ALNATURA BIO Borůvky neslazené | Košík | frozen, bio |
| Agro Jesenice Borůvky kanadské lesní | Rohlík | frozen |
| Borůvky divoké | Košík | frozen |
| Metro Chef Borůvky | Košík | frozen |
| Zorio Borůvky | Rohlík | frozen |
| Šufan Borůvky lesní lyofilizované | Rohlík | freeze_dried |
| BONITAS Borůvky celé | Košík | freeze_dried |

### raspberries

| Product | Store | Labels |
|---|---|---|
| Maliny čerstvé, vanička | Rohlík | fresh |
| Maliny, vanička | Košík | fresh |
| Alnatura BIO Maliny | Rohlík | frozen, bio |
| Agro Jesenice Maliny | Rohlík | frozen |
| Fine Life Maliny mražené | Košík | frozen |
| Metro Chef Maliny 18-22mm | Košík | frozen |
| Yutto Maliny sušené mrazem | Rohlík | freeze_dried |
| BONITAS Maliny lyofilizované | Košík | freeze_dried |

### strawberries

| Product | Store | Labels |
|---|---|---|
| Jahody, vanička | Košík | fresh |
| Agro Jesenice Jahody | Rohlík | frozen |
| Alnatura BIO Jahody | Rohlík | frozen, bio |
| Yutto Jahody sušené mrazem | Rohlík | freeze_dried |

### fruit_mix

| Product | Store | Labels |
|---|---|---|
| Kunratická stodola - duopack (maliny a borůvky), vanička | Rohlík | fresh, mix, contains:raspberries, contains:blueberries |
| Duopack maliny a borůvky | Rohlík | fresh, mix, contains:raspberries, contains:blueberries |
| Alnatura BIO Směs lesního ovoce | Rohlík | frozen, bio, mix |
| BONITAS Lyo Mix jahody, borůvky, broskve, višně | Košík | freeze_dried, mix, contains:strawberries, contains:blueberries, contains:peaches, contains:cherries |
| VitaCup Mix jahoda, banán a borůvka mrazem sušené | Rohlík | freeze_dried, mix, contains:strawberries, contains:bananas, contains:blueberries |
| Natu Lyo mix borůvka & jahoda | Košík | freeze_dried, mix, contains:bananas, contains:raspberries, contains:blueberries, contains:strawberries |

### jam

| Product | Store | Labels |
|---|---|---|
| Marmelády s příběhem Borůvkový džem bez cukru výběrový | Rohlík | flavour:blueberry |
| Bonne Maman džem borůvkový | Rohlík | flavour:blueberry |
| Schwartau Extra borůvkový | Rohlík | flavour:blueberry |
| Darbo Džem tyrolský borůvkový | Košík | flavour:blueberry |
| Paquito Borůvkový džem | Košík | flavour:blueberry |
| Šafránka BIO Borůvky extra džem výběrový speciální | Rohlík | flavour:blueberry, bio |
| Paquito BIO džem borůvkový 55% | Košík | flavour:blueberry, bio |
| Hamé Ovocná pomazánka se sníženým obsahem cukru BORŮVKA & JABLKO | Rohlík | flavour:blueberry, flavour:apple, mix |
| ARO Džem jablečno-borůvkový | Košík | flavour:blueberry, flavour:apple, mix |
| Darbo Džem jahodový | Rohlík | flavour:strawberry |
| Bonne Maman džem jahodový | Rohlík | flavour:strawberry |
| Darbo Džem malinový | Rohlík | flavour:raspberry |

### compote

| Product | Store | Labels |
|---|---|---|
| Lázničkovo Borůvkový kompot | Rohlík | flavour:blueberry |

### yoghurt

| Product | Store | Labels |
|---|---|---|
| Hollandia Selský jogurt borůvka | Rohlík | flavour:blueberry |
| Agrola Jogurt borůvka | Rohlík | flavour:blueberry |
| Madeta Jihočeský jogurt tradiční borůvka | Košík | flavour:blueberry |
| Milko Řecký jogurt 0 % borůvka | Rohlík | flavour:blueberry, greek |
| Miil Krémový jogurt borůvka bez laktózy | Rohlík | flavour:blueberry, lactose_free |
| Hollandia Krémový jogurt borůvka bez laktózy | Rohlík | flavour:blueberry, lactose_free |

### kefir

| Product | Store | Labels |
|---|---|---|
| Activia Kefír borůvka | Rohlík | flavour:blueberry |
| Mlékárna Kunín Kefírové mléko 1,5% | Košík | none |

### fruit_dumplings

| Product | Store | Labels |
|---|---|---|
| Poctivý knedlík kynutý s borůvkami | Košík | flavour:blueberry |
| Zorio Tvarohové knedlíky borůvkové | Rohlík | flavour:blueberry, frozen |

### cake_pastry

| Product | Store | Labels |
|---|---|---|
| Pekárna Kabát Moravský koláč borůvka | Rohlík | flavour:blueberry |
| Muffin borůvkový | Rohlík | flavour:blueberry |

### juice_nectar

| Product | Store | Labels |
|---|---|---|
| Pfanner Borůvka | Rohlík | flavour:blueberry |
| Farma Vraňany Jahodářův mošt 100% jablko-jahoda | Rohlík | flavour:apple, flavour:strawberry, mix |

### ice_cream

| Product | Store | Labels |
|---|---|---|
| Hollandia BIO Jogurtová zmrzlina – borůvka | Rohlík | flavour:blueberry, frozen, bio |

### baby_food

| Product | Store | Labels |
|---|---|---|
| Hamánek Borůvka ovocná kapsička | Rohlík | flavour:blueberry |

### candy

| Product | Store | Labels |
|---|---|---|
| Jojo Borůvky želé bonbóny s borůvkovou příchutí | Rohlík | flavour:blueberry |

### tea

| Product | Store | Labels |
|---|---|---|
| LEROS Borůvka čaj 20x1.5g | Rohlík | flavour:blueberry |

### muesli

| Product | Store | Labels |
|---|---|---|
| Emco Mysli na Zdraví Křupavé Borůvky a maliny | Rohlík | flavour:blueberry, flavour:raspberry |

### syrup

| Product | Store | Labels |
|---|---|---|
| Jupí Sirup malina | Rohlík | flavour:raspberry |

### flavoured_water

| Product | Store | Labels |
|---|---|---|
| Mattoni s příchutí malina | Rohlík | flavour:raspberry |

### milk

| Product | Store | Labels |
|---|---|---|
| Miil Selské čerstvé plnotučné mléko 3,8 % tuku | Rohlík | fresh, whole |
| Miil Čerstvé mléko plnotučné 3,5% | Rohlík | fresh, whole |
| Bohemilk Čerstvé mléko ve skle plnotučné 3,5% | Rohlík | fresh, whole |
| Mlékárna Kunín Selské mléko čerstvé 3,8% | Košík | fresh, whole |
| Olma Čerstvé mléko polotučné 1,5 % | Rohlík | fresh, semi_skimmed |
| Miil Čerstvé mléko polotučné 1,5 % tuku | Rohlík | fresh, semi_skimmed |
| Bohemilk Čerstvé mléko 1,5% | Košík | fresh, semi_skimmed |
| Miil BIO Čerstvé mléko plnotučné 3,6% | Rohlík | fresh, whole, bio |
| Olma BIO Čerstvé mléko plnotučné 4 % | Rohlík | fresh, whole, bio |
| Miil Trvanlivé polotučné mléko 1,5% | Rohlík | long_life, semi_skimmed |
| Miil UHT trvanlivé mléko polotučné 1,5% | Rohlík | long_life, semi_skimmed |
| Miil Trvanlivé plnotučné mléko 3,5% | Rohlík | long_life, whole |
| Miil UHT trvanlivé mléko plnotučné 3,5% | Rohlík | long_life, whole |
| Meggle Trvanlivé bezlaktózové mléko polotučné 1,5% | Rohlík | long_life, semi_skimmed, lactose_free |
| Miil UHT trvanlivé mléko polotučné bez laktózy 1,5% | Rohlík | long_life, semi_skimmed, lactose_free |
| Miil Trvanlivé polotučné mléko 1,5%, bez laktózy | Rohlík | long_life, semi_skimmed, lactose_free |
| Pragolaktos Trvanlivé plnotučné mléko bez laktózy 3,5% | Rohlík | long_life, whole, lactose_free |
| Meggle Trvanlivé bezlaktózové mléko plnotučné 3,5% | Rohlík | long_life, whole, lactose_free |
| Berchtesgadener Land BIO Čerstvé alpské mléko bez laktózy plnotučné | Rohlík | fresh, whole, lactose_free, bio |
| Bon Lait Kozí mléko čerstvé, nehomogenizované | Rohlík | fresh, goat |
| Biofarma DoRa Kozí mléko BIO (3,1%) | Košík | fresh, goat, bio |
| Meggle Trvanlivé mléko Barista 3,5% | Rohlík | long_life, whole, barista |

### condensed_milk

| Product | Store | Labels |
|---|---|---|
| Bohemilk Zahuštěné neslazené plnotučné mléko | Rohlík | whole |

### acidophilus_milk

| Product | Store | Labels |
|---|---|---|
| Mlékárna Kunín Acidofilní mléko malina (1,3%) | Košík | flavour:raspberry |

### flavoured_milk

| Product | Store | Labels |
|---|---|---|
| Müllermilch Mléčný nápoj s jahodami | Košík | flavour:strawberry |

### iced_coffee

| Product | Store | Labels |
|---|---|---|
| Hochwald Eiskaffee Káva ledová | Košík | none |

### oat_drink

| Product | Store | Labels |
|---|---|---|
| Oatly! Ovesný nápoj Barista Edition | Rohlík | plant_based, barista |
| OATLY Ovesný nápoj Barista | Košík | plant_based, barista |
| Alpro Ovesný nápoj neslazený | Rohlík | plant_based |
| OATLY Ovesný nápoj | Košík | plant_based |
| Yutto BIO Ovesný nápoj | Rohlík | plant_based, bio |
| OATLY BIO Ovesný nápoj | Košík | plant_based, bio |
| Berief BIO Ovesný nápoj bez lepku | Rohlík | plant_based, gluten_free |
| OATLY Ovesný nápoj s čokoládovou příchutí | Košík | plant_based, flavour:chocolate |

### rice_drink

| Product | Store | Labels |
|---|---|---|
| Riso Scotti Scotti rýžový nápoj Soul | Košík | plant_based |

### tuna

| Product | Store | Labels |
|---|---|---|
| Kitchin Tuňák celý v přírodním nálevu | Rohlík | canned, own_juice |
| Rio Mare Tuňák ve vlastní šťávě | Rohlík | canned, own_juice |
| Rio Mare Tuňák ve vlastní šťávě 3x80g | Košík | canned, own_juice |
| Giana Tuňák kousky ve vlastní šťávě | Košík | canned, own_juice |
| Kitchin Tuňák celý v extra panenském olivovém oleji | Rohlík | canned, olive_oil |
| Rio Mare Tuňák v olivovém oleji | Rohlík | canned, olive_oil |
| Kitchin Tuňák celý ve slunečnicovém oleji | Rohlík | canned, sunflower_oil |
| Giana Tuňák kousky ve slunečnicovém oleji 3x80g | Košík | canned, sunflower_oil |
| Giana Tuňák kousky v tomatě Pack | Rohlík | canned, tomato_sauce |
| Giana Tuňák kousky v rajčatové omáčce tripack 3x80g | Košík | canned, tomato_sauce |
| Tuňák steak | Rohlík | fresh |
| Rybářství Chlumec Tuňák steak bez kůže rozmrazený chlazený | Košík | fresh, thawed |
| Nowaco Tuňák steak | Košík | fresh, thawed |

### tuna_salad

| Product | Store | Labels |
|---|---|---|
| Rio Mare Insalatissime Tuňákový salát Mexico | Rohlík | canned |
| Rio Mare Insalatissime Tuňákový salát s kukuřicí | Rohlík | canned |

### fish_spread

| Product | Store | Labels |
|---|---|---|
| Rio Mare Paté Tuňákový krém v tubě | Rohlík | flavour:tuna |

### mixed_fish

| Product | Store | Labels |
|---|---|---|
| Oceans Losos a tuňák sashimi plátky (porce na sushi) | Rohlík | fresh |

### shampoo

| Product | Store | Labels |
|---|---|---|
| Pantene Intensive Repair šampon | Rohlík | none |
| Nivea Volume care šampon na vlasy | Rohlík | none |
| Pantene Intensive Repair šampón | Košík | none |
| Head & Shoulders Classic Clean šampon proti lupům | Rohlík | anti_dandruff |
| ISANA Šampon proti lupům | Rohlík | anti_dandruff |
| Head & Shoulders Extra Volume šampón proti lupům | Košík | anti_dandruff |
| Syoss Intense Anti-Dandruff šampon proti lupům | Košík | anti_dandruff |
| Schauma Men Classic šampon pro muže | Rohlík | for_men |
| Syoss Men Intense Power šampon pro muže | Rohlík | for_men |
| Bione cosmetics BIO Vlasový šampon kopřiva a panthenol | Rohlík | bio |
| laSaponaria BIO Šampon se šalvějí a citrónem | Košík | bio |

### dry_shampoo

| Product | Store | Labels |
|---|---|---|
| Batiste Cherry Suchý šampon | Rohlík | none |
| Batiste Fresh Suchý šampon | Rohlík | none |
| Batiste Original suchý šampon | Rohlík | none |

### body_wash

| Product | Store | Labels |
|---|---|---|
| laSaponaria BIO Sprchový gel a šampon po opalování | Košík | bio, vegan |
