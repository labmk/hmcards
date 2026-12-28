# How HMCards is built

## Context

| Who | How |
|---|---|
| A person in a browser | server-rendered pages, usable without scripts |
| HMobile, HMDroid | the hm contract: `views`, `sync`, `sync.stage`; the module `<app>.scan` |
| HMC | says who is in the household and who is an admin; signs people in (`hm-access/1`), installs, updates and backs up the app |
| TCGdex | card lists, card details with Cardmarket prices, card pictures |
| PokéAPI | species: names, size, types, evolutions |

Only card, set and species ids leave the server. A photo, a child's name, a place or a collection never does.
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
| `value.py` | picks the price of the confirmed variant and says what it does not tell apart |
| `describe.py` | composes the description from facts; no official text is used |
| `facts.py` | the card's values in the game, and the fights and friends of `stories.json` |
| `people.py` | the household from HMC as the children, and what a signed-in person may see |
| `scans.py`, `collection.py` | a scan's life, and the collections |
| `worker.py` | one thread refreshes the catalogue, the prices of collected cards, and sweeps; a second builds the picture index |
| `sync.py`, `views.py`, `carried.py` | the contract surface for the phones |
| `web.py` | the pages |
| `bars.py` | hmkit's header and bottom bars, copied with `static/bars.css` and `static/bars.js`; never edited here |

## Recognition

No AI service and no graphics card: classical image matching and a small text model on this server.

1. The photo's points are looked up in an index of every catalogue picture. A card is found without its
   edges, so it may be cut off, turned, out of focus or seen from an angle.
2. The match gives the card's corners. The card is laid flat and its words are read; number and name choose
   between cards that share a picture.
3. When no picture stands out, the card's edges are searched, the number and set size narrow the catalogue,
   the name ranks what is left, and the candidates' pictures are compared.
4. "Sure" needs a clear lead, and for cards with the same picture an agreeing number. Otherwise the result
   says it is not sure.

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
- No value before a person confirmed the card, its language and its variant.
- A price always carries its source and date. None is ever computed.
- Without the data source, recognition, stored descriptions and collections keep working.
- The app is named by its mount (`mount.py`), so one image can be installed twice.
- `ORT_DISABLE_TELEMETRY` is set before onnxruntime loads. For: its official builds report usage to Microsoft.
- Fights and friends come only from `tools/stories.txt`, never from a model at run time. For: nothing is made up.
- The account menu has no administration; HMC owns settings and operations.
