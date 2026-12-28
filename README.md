# HMCards

HMCards identifies Pokémon trading cards from a photo and keeps a collection for each child.

For each card it shows the name, set, language and variant, an approximate value, and a short
description of the Pokémon in simple words.

Everything runs on the family's own server under HMC. Photos, names and collections never leave it.

![HMCards, a child's collection: three cards with name, set, language, variant and approximate value](docs/images/main.png)

The card pictures above are invented drawings.

## What you get

- Up to three matches for a photo, to pick from; search by name or number when none is right.
- Cards printed in English, German, Italian, French, Spanish, Portuguese and Japanese.
- The approximate value in euros with its source and date, or "No price available".
- A short description in German or English: type, height, weight, evolutions.
- One collection per child, with counted copies and a total value.
- Phone apps (HMobile, HMDroid) read the collections without a connection.
- No ads, no purchases, no public profiles.

## Install

HMCards needs [HMC](https://github.com/labmk/HMC), a control panel for a small home server that
installs, updates and backs up apps like this one. In HMC open the **App Store**, choose
**HMCards** and press **Install**. The card list is fetched on the first start, which takes a few
minutes.

## Limits

- It does not grade cards, tell real from fake, or sell anything.
- The value is approximate, a trend price from Cardmarket, not a selling price.
- Recognising a photo needs the server; there is no offline scan.
- It needs outgoing internet for the card lists, prices and pictures.

## Documentation

- [Using HMCards](docs/user.md) and [when it does not work](docs/troubleshooting.md)
- [Running it](docs/operations.md)
- [How it is built](docs/architecture.md)
- [Working on it](docs/development.md)
- [Contributing](CONTRIBUTING.md), [Security](SECURITY.md), [Changes](CHANGELOG.md)

## Licence

MIT, see [LICENSE](LICENSE). Others' work: [third-party notices](THIRD-PARTY.md). Not affiliated with Nintendo, The Pokémon Company, Cardmarket or
TCGdex. This repository and its image hold no card pictures, no card texts and no official artwork.

Made with AI, directed by a human: [AI declaration](AI-DECLARATION.md).
