# How HMCards is built

## Context

| Who | How |
|---|---|
| A person in a browser | server-rendered pages, usable without scripts |
| HMobile, HMDroid | the hm contract: `views`, `sync`, `sync.stage`; the module `<app>.scan` |
| HMC's AI gateway | names what is in a photo when no card is certain; the model is the household's choice, purpose `vision.extract` |
| HMC | says who is in the household and who is an admin; signs people in (`hm-access/1`), installs, updates and backs up the app |
| TCGdex | card lists, card details with Cardmarket prices, card pictures |
| PokéAPI | species: names, size, types, evolutions |

Card, set and species ids leave the server, and a photo in which no card is certain, or that a person checks for wear, when HMC names a model for it.
A child's name, a place or a collection never does.
The link on a place opens OpenStreetMap, in the person's browser and only when pressed.

## Building blocks

| Module | Does |
|---|---|
| `source.py` | the one place that talks to TCGdex and PokéAPI; replace it to change the data or price source |
| `catalogue.py` | the card list held in the database, its search, details and species, each with an age |
| `pictures.py` | the picture index: which card's picture is in a photo, and where its corners are |
| `photo.py` | finds a card by its edges, straightens it, refuses an unusable photo with a reason; reads a photo's place |
| `reader.py` | reads the words on the card with PP-OCRv5 on this server |
| `recognize.py` | picture and words against the catalogue: up to three matches, and whether it is sure |
| `eye.py`, `hmai.py` | asks HMC's gateway what is in a photo, and checks the answer; `hmai.py` is hmkit's client, never edited here |
| `export.py` | a collection as a CSV file |
| `value.py` | picks the price of the chosen variant, says what it does not tell apart, and which variants exist |
| `describe.py` | composes the description from facts; no official text is used |
| `facts.py` | the card's values in the game, and the fights and friends of `stories.json` |
| `people.py` | the household from HMC as the children, and what a signed-in person may see |
| `scans.py`, `collection.py` | a scan's life, and the collections |
| `worker.py` | one thread refreshes the catalogue, the prices of collected cards, and sweeps; a second builds the picture index |
| `sync.py`, `views.py`, `carried.py` | the contract surface for the phones |
| `web.py` | the pages |
| `bars.py` | hmkit's header and bottom bars, copied with `static/bars.css` and `static/bars.js`; never edited here |

## Recognition

Steps 1 to 4 use no AI service and no graphics card: classical image matching and a small text model on this server.

1. The photo's points are looked up in an index of every catalogue picture. A card is found without its
   edges, so it may be cut off, turned, out of focus or seen from an angle.
2. The match gives the card's corners. The card is laid flat and its head and foot are read, as they are and not
   enlarged; number and name choose between cards that share a picture. For: reading was the slowest step, and on 31
   photographed cards the attacks changed no answer, nor the language.
3. When no picture stands out, the card's edges are searched, the number and set size narrow the catalogue,
   the name ranks what is left, and the candidates' pictures are compared.
4. "Sure" needs a clear lead, and for cards with the same picture an agreeing number. Otherwise the result
   says it is not sure. A card whose middle is outside the photo is never certain, and is left out beside a whole one.
   For: a neighbour cut off at the edge was taken for the card that was meant.
5. Without a certain card the photo goes to the household's picture model, 1280 pixels long and stripped of its
   place and time. Read as a card, its name and number are looked up like the words read here, so only a card of the
   catalogue is ever a match. Read as a Pokémon, the name is looked up at PokéAPI and an unknown one is dropped.
   With the model off, busy or silent, the result of steps 1 to 4 stands.

**Several cards** in one photo (`pictures.spread`, `recognize.cards`): unless one certain card fills a fifth of the
photo, whatever has a card's outline and proportions (`pictures.outlines`: unlike the ground's color, or by its edge) is
cut out and searched alone, three at a time. For: twelve cards on a floor are each too small to be known at the size a
whole photo is searched at, and enlarging everything costs far more time than it finds. Found cards are painted over, so
a second copy is found too, and what is left is searched in windows of 1.7 card heights, the most detail first, until six
hold no new card. All of it ends after 5 seconds. A single small card is never certain, since it may lie beside the toy
the photo is of; so the picture model is asked. A card is laid over the
photo only with points that agree on its size, turn and middle, and only when they could make it certain: for most
candidates they cannot, and fitting those took most of the search. The heads and feet of four
cards at a time stand on one sheet, cards that share a picture first, and no new sheet is begun after 7 seconds: the
others go unread: their picture is certain, their language is the person's to pick. On a sheet the name and the short
lines of the foot are read first. The language follows from all hints together: the name the card has in each language,
the words every card carries, and short common words. The long lines are read only for a card whose language is still open,
since they take most of the time. Each card is a scan of its own, and the scans of
one photo share `scan.together`. A phone reads the scan list and shows those that share it as one list; an app that does not know it opens the first scan. The picture model is not
asked for such a photo.

**Wear** is a question of its own (`scans.inspect`), asked only when a person presses it on a confirmed card: up to two
photos, 1600 pixels long. The model picks from a fixed list of kinds, and anything else is dropped. It warns and
never changes the value. For: nobody publishes prices by condition here, so a lower number would be made up. The
warning stays with the scan, since a collection counts all copies of a card in one row.

The index is built from the source's small pictures, none of which is kept, and grows with the catalogue.
`vocabulary.npz` holds the cluster centres it files points under; it is numbers only, no artwork. Until the
first build is whole, step 3 works alone.

## Who sees what

`people.py` answers for every request which collection the person may see: all of them for an admin, their
own for everyone else. Pages, `views`, `sync` and the carried copy all take that one answer, so another
child's card is a 404 and not a hidden link.

## Place

A scan takes the place out of the photo's own data, else the one the browser or the phone sent, as
`"<lat>,<lon>"` in decimal degrees. It is optional. It is private like the scan, and copied to the card when
the card is collected.

## Data

`/data/hmcards.db` (SQLite, WAL), `/data/pictures` (fetched card pictures, the oldest dropped past a size
limit), `/data/index` (the picture index) and `/data/stage` (uploads on their way). A photo is deleted after recognition; a scan after a day.
Only `child` and `card` are carried to phones: a scan belongs to the person who made it, a collection
to one child and the parents.

## Rules it relies on

- The scan answers with the best match's facts at hand, but waits for the source at most `scans.PATIENCE`.
- A phone's scan page prints a match's `line` and a scan's `description`, no field it does not know: the facts are
  lines of those texts there, and fields only on a `card`.
- A Pokémon that is no card has state `pokemon`. The phones get it as `saved` without a card, which they draw as a
  finished result; a state they do not know would be bare text.
- A certain card is chosen without a question (`scans.settle`), in the language read from it and its usual variant; both
  are changed on the result (`change`). An uncertain one has no value before a person picked it. The same holds for each
  card of a photo that shows several. For: the price is the same for every western language, and most cards have one usual variant.
- Whether a card is a reverse holo is not read from the photo, so the result never claims it.
- A certain card whose facts the source did not give in time is asked about, since its variants are not known.
- A price always carries its source and date. None is ever computed.
- Without the data source, recognition, stored descriptions and collections keep working.
- The app is named by its mount (`mount.py`), so one image can be installed twice.
- `ORT_DISABLE_TELEMETRY` is set before onnxruntime loads. For: its official builds report usage to Microsoft.
- Fights and friends come only from `tools/stories.txt`, never from a model at run time. For: nothing is made up.
- The account menu has no administration; HMC owns settings and operations.
