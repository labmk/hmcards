# Working on HMCards

## Setup

`pip install -r requirements.txt -r requirements-dev.txt`, Python 3.13. Reading a real photo also needs
`pip install --no-deps rapidocr` in the version the `Dockerfile` names and the three model files it lists, in
the folder `HMCARDS_MODELS` points to.

## Tests

- `python3 -m pytest -q`. `tests/fake_source.py` is an invented card database; no test uses the network or a
  real card. Recognition is replaced by a fixture, because CI has no models; the picture index
  is tested with invented pictures.
- `python3 tests/serve.py <data> <base> <port>` runs the app against the vendored `mock-hmc`, as CI does for
  `contract-check` and `mount-check`.
- The accuracy of recognition is checked by hand with photos of real cards, kept outside the repository.

## Fights and friends

`tools/stories.txt` is the list, read off PokéWiki (CC BY-SA 3.0). `python3 tools/build_stories.py <cache folder>` turns it
into `hmcards/stories.json`, with network. It refuses a fight whose episode article does not name both Pokémon and
the opponent's trainer; who won is read by a person, the tool cannot check it.

## CI

A pull request runs `version-check`, the suite, `deploy-check`, `locale-check` and the live contract gate. A
push to `main` also builds and publishes the image; it needs the Actions secret `PACKAGE_TOKEN`.

## Release

Every change moves `VERSION` and adds a line to `CHANGELOG.md`. The kit's files are pinned in
`vendor/hmkit/PIN` and never edited here.
