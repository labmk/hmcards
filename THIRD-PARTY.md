# Third-party notices

This project's own code is under the [MIT licence](LICENSE). What it carries or uses from others keeps
the licence named here.

## Data and assets

| What | Licence | Source |
|---|---|---|
| PP-OCR text models, as RapidOCR publishes them | Apache-2.0 | <https://github.com/PaddlePaddle/PaddleOCR>, <https://github.com/RapidAI/RapidOCR> |
| Fights and friends, `hmcards/stories.json` and `tools/stories.txt` | CC BY-SA 3.0 | PokéWiki and its authors, <https://www.pokewiki.de> |
| Species, names and families, in `hmcards/stories.json` and fetched when used | BSD-3-Clause | PokéAPI, <https://github.com/PokeAPI/pokeapi> |
| Card data, fetched when used | MIT | TCGdex, <https://github.com/tcgdex/cards-database> |
| Shapes of some icons, after Material Symbols | Apache-2.0 | <https://github.com/google/material-design-icons> |

## The episode list

`tools/stories.txt` and `hmcards/stories.json` are adapted from articles of [PokéWiki](https://www.pokewiki.de),
whose authors are named in each article's history. The facts were picked by hand, and the English names and
the years were added. Both files are under
[CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/), not under this project's MIT licence:
whoever passes on a changed version names PokéWiki and keeps the same licence.

## Programs in the image

Unmodified, each running as its own program.

| What | Licence | Source |
|---|---|---|
| Python | PSF-2.0 | <https://www.python.org>, base image |
| Debian packages of the base image | each its own, in `/usr/share/doc` in the image | <https://www.debian.org> |

## Python packages in the image

Unmodified, from <https://pypi.org>, where each package links its source. The ones
this project chose, with their versions, are in `requirements.txt` and the `Dockerfile`; the others
come with them. Each package's licence text is in the image beside it.

| Package | Licence |
|---|---|
| annotated-doc | MIT |
| annotated-types | MIT |
| anyio | MIT |
| certifi | MPL-2.0 |
| cffi | MIT-0 |
| charset-normalizer | MIT |
| click | BSD-3-Clause |
| colorlog | MIT |
| cryptography | Apache-2.0 OR BSD-3-Clause |
| fastapi | MIT |
| flatbuffers | Apache-2.0 |
| h11 | MIT |
| httpcore | BSD-3-Clause |
| httpx | BSD-3-Clause |
| idna | BSD-3-Clause |
| numpy | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |
| omegaconf | BSD-3-Clause |
| onnxruntime | MIT |
| opencv-python-headless | Apache-2.0 (brings FFmpeg, LGPL-2.1) |
| packaging | Apache-2.0 OR BSD-2-Clause |
| pillow | MIT-CMU |
| protobuf | BSD-3-Clause |
| pyclipper | MIT (Clipper: BSL-1.0) |
| pycparser | BSD-3-Clause |
| pydantic | MIT |
| pydantic_core | MIT |
| python-multipart | Apache-2.0 |
| PyYAML | MIT |
| RapidFuzz | MIT |
| rapidocr | Apache-2.0 |
| requests | Apache-2.0 |
| shapely | BSD-3-Clause (GEOS: LGPL-2.1) |
| six | MIT |
| starlette | BSD-3-Clause |
| tqdm | MPL-2.0 AND MIT |
| typing-inspection | MIT |
| typing_extensions | PSF-2.0 |
| urllib3 | MIT |
| uvicorn | BSD-3-Clause |
