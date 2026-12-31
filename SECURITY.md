# Security

## Report a problem

Use GitHub's private form: open the **Security** tab of this repository and choose **Report a
vulnerability**. Do not open a public issue for a security problem.

## Supported version

Only the newest version receives fixes.

## What this app protects

- Children's names, places and collections stay on your server. Only card, set and species
  ids go to the card sources.
- A photo stays on your server too, unless HMC names a cloud model for `vision.extract`: then a photo in which
  no card is certain, or that someone checks for wear, goes to that provider, without its place and time.
- Every route except the health check needs the sign-in token that HMC issues. The app does not start without HMC's keys.
- A photo is deleted as soon as it is read. A scan is private to the person who made it and ends
  after a day.
- A child sees their own cards only. Parents see every collection.
- The account menu has no administration; HMC owns settings and operations.

## Accepted

- Values come from a public price source and are approximate.
- The app calls out to the card and species sources (TCGdex, PokéAPI). Their answers are trusted as
  data, not as code.
- Opening a place link starts OpenStreetMap in your browser, only when you press it.
- Whoever can read the server's data directory or its backups can read the collections.
