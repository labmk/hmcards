# Running HMCards

## Install

From HMC's App Store (`hm-deploy.json`). The app refuses to start without the two `HMCARDS_HMC_*` values HMC
sets. The first start fetches the card lists of all languages; until the first language is there, a scan
answers that the list is still being fetched. After that the picture index is built in the background, once;
until it is whole, blurred and cut-off photos are recognised less often.

Who has a tab and who sees all of them is decided in HMC: the household's people, and their level for this
app. An admin of the app sees every collection.

## Configuration

| Variable | Meaning |
|---|---|
| `HMCARDS_DATA` | data directory, `/data` |
| `HMCARDS_BASE_PATH` | empty, or `/<name>` when HMC mounts it; the name is what this install calls itself |
| `HMCARDS_DISPLAY_NAME` | the name a person sees, `HMCards` when unset |
| `HMCARDS_HMC_JWKS`, `HMCARDS_HMC_AUD` | HMC's public key and this app's audience |
| `HMCARDS_MODELS` | the folder of the text models, `/app/models` in the image |

There are no settings.

## Network

Outgoing HTTPS to `api.tcgdex.net`, `assets.tcgdex.net` and `pokeapi.co`. Nothing else.

## Backup and restore

HMC's per-app backup covers the volume `data`. The catalogue, the pictures and the picture index in it can be fetched again;
children and cards cannot.

## Monitoring

- `/healthz` answers without a token.
- The log has one line per language when its card list is fetched, and a line naming the job when the source
  is not reachable.
- About shows the number of cards held and the day they were fetched.

## Upgrade

HMC updates the image. Migrations run at start.
