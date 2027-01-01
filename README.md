# HMCards

**Identify Pokémon trading cards, toys and TV pictures from photos, and keep a card collection for each child.**

Photograph a card and see its set, language, variant and value. Change what is wrong, then add it to a collection.
HMCards tracks duplicate copies and estimates the collection’s value in euros. Collections stay on
your home server.

![HMCards, a child's collection: three cards with name, set, language, variant and approximate value](docs/images/main.png)

The card pictures above are invented drawings.

## Check a card

- Choose from up to three matches or search by name or number.
- Photograph several cards at once and add them together.
- Identify cards printed in English, German, Italian, French, Spanish, Portuguese, Japanese,
  Korean, Chinese, Thai or Indonesian.
- Export a collection as a table for a spreadsheet.
- Photograph a soft toy, a figure or the television and read which Pokémon it is.
- Check a card for visible wear with photos of its front and back.
- Check the price source and date. Cards without a quote show **No price available**.
- Read a short Pokémon description in German or English and browse saved collections offline in the mobile apps.

## Install

In the [HMC](https://github.com/labmk/HMC) **App Store**, select **HMCards** and press **Install**.
Allow a few minutes for the initial card list download.

## Limits

- It names visible wear but does not grade cards or lower a value for it. It does not
  tell real from fake, or sell anything.
- The value is approximate, a trend price from Cardmarket, not a selling price.
- Recognising a photo needs the server; there is no offline scan.
- A Pokémon that is no card needs a picture model in HMC. A photo without a certain card match goes to
  that model, which may be a cloud service; set it to none in HMC and every photo stays at home.
  Photos checked for wear go to it too.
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
