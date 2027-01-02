# Artemis360-Catalog

The live catalog for **Artemis 360** (the Xbox 360 store). The store reads `version.txt` from
this repo at every start and downloads `catalog.json` and `art_pack.zip` only when they've
changed, so an unchanged catalog costs GitHub one tiny request per console start.

Created by V£XNØIR.

## One file for every tool: artemis_builder.py

**`artemis_builder.py`** (Artemis 360 Builder 1.2.1 by V£XNØIR) *is* the toolset: build_catalog 2.16, build_dlc_catalog,
build_ia_catalog, sync_releases, import_sources, import_dlc, import_missing, import_and_split and the two split tools are
built into it. This folder needs no other `.py` or `.bat` file, and updating the tools means replacing that one file.
(It writes its tools to `%LOCALAPPDATA%\Artemis360\Builder` and runs them from there with this folder as the working
folder, so they behave exactly as the separate files did.) Old separate copies left here aren't used; the main menu's
**Tidy up** moves them into `old_tools\`.

Double-click **`Artemis360 Builder.bat`** (or `artemis_builder.py` itself). Arrow keys and Enter pick, Esc goes back.
Every `.bat` named below is a menu item of the same name, running the same tool with the same arguments; the options
those `.bat` files took on a command line are switches on each item's screen.

| Menu | Items (the old .bat) |
|---|---|
| Quick workflows | Added new game/app links (import → GitHub sync → build → checklist) · Dropped new files into `releases\` (Sync releases folder) · Added DLC packages to `dlc_staging\` (Build DLC catalog → checklist) · Updating USB / local catalog only (Fresh USB catalog) - Enter runs it |
| Publish everything | Build catalog → Build DLC catalog → Build Internet Archive catalog → checklist (DLC is skipped when there are no add-ons, so `dlc.json` is never emptied by accident; the Archive step when `ia_uploads.txt` lists none) |
| Build & publish | Build catalog (`build.bat`), Sync releases folder (`sync_releases.bat`), Sync GitHub releases (`sync_github.bat`), Build DLC catalog (`build_dlc.bat`), Build Internet Archive catalog (`build_ia.bat`), Readiness checklist |
| My links & USB catalog | Import my links (`import_sources.bat`), Import my add-on links (`import_dlc.bat`), Hunt for missing downloads (`import_missing.bat`), Build USB catalog (`build_local.bat`), Fresh USB catalog |
| Entries files | Import links as entries files (`import_and_split.bat`), Split my items (`split_entries.bat`), Split my add-ons (`split_dlc_entries.bat`) |
| XboxUnity | Title updates for tu_titles.txt (`pull_tus.bat`), Every title update (`pull_all_tus.bat`), Game directory (`pull_titles.bat`) |
| Title ID lookup | `title_id.bat` - or drag a game folder onto `Artemis360 Builder.bat` |

Setup check (Python, Pillow - it installs Pillow for you - 7-Zip, git, token, cookies), Tidy up (moves the old
`.bat` files into `old_bats\`, or back) and About are in the main menu too. From a command prompt:
`py artemis_builder.py --list`, or `py artemis_builder.py build --keep-going` (the old names work: `build_local --out .`).
An old tool command keeps working with the builder in front of it: `py artemis_builder.py build_catalog.py live .`.
`--tools` lists the built-in tools and `--extract-tools <folder>` writes them out as ordinary `.py` files.

- **Live counts** next to Sync releases folder `(N waiting)`, Build DLC catalog `(N staged)` / `(N entries)`, Build
  Internet Archive catalog `(N active)` and Fresh USB catalog `(local ready)` / `(not built)`, updated while you look.
- **Keys:** `O` opens a tool's folder in Explorer (its checks refresh when you come back), `P` pastes links from the
  clipboard into a links file for that run, and after a run `L` opens everything it printed in Notepad. In a text box,
  `P` then Enter pastes from the clipboard.
- **Old names translated:** when a script says "run build_local.bat", a `Hint:` line under it names the menu item, and
  the screen after the run highlights that tool as the next step.
- **Remembered switches** live in `.builder_prefs.json` on your PC (never the GitHub token; `.gitignore` keeps it out of
  commits). The command line never uses them, so `py artemis_builder.py build` still runs exactly like `build.bat`.

## What's in here

| Path | Who makes it | What it is |
|---|---|---|
| `entries/*.json` | you | One file per item: its words, numbers and download link |
| `raw_art/` | you | Your pictures, any size: `<id>_cover.png`, `<id>_banner.png`, `<id>_shot1.png` … `<id>_shot8.png` |
| `community_art/` | other people (pull requests) | Covers, banners and screenshots made by the community: `community_art/<id>/cover.png` … (see `CONTRIBUTING_ART.md`) |
| `raw_art/xboxunity/` | `build.bat` | XboxUnity's covers, one per title ID (pushed, so a new clone doesn't ask again) |
| `releases/` | you | The files people download, so their sizes and hashes can be filled in (not pushed) |
| `catalog.json` | `build.bat` | Every entry, checked, with the picture links filled in |
| `art/` | `build.bat` | Covers 240x340 and banners 960x540 (baseline JPEG) |
| `art/hd/` | `build.bat` | Each real cover at full size (a whole case at 900x600, a front 600 tall): the console's **Download artwork** uses it for Aurora (not in `art_pack.zip`) |
| `shots/` | `build.bat` | Screenshots 1920x1080 (baseline JPEG), fetched when someone opens the page |
| `art_pack.zip` | `build.bat` | Every cover of `art/` in one file, kept under 95 MiB (GitHub refuses files over 100 MiB): when they don't fit as they are, build_catalog 2.14 saves the pack's copies again at a lower JPEG quality (about 78 for 5,950 covers); `art/` keeps the full-quality files. **It must be pushed** - build.bat takes an `art_pack.zip` line out of `.gitignore` (with one there, consoles got HTTP 404 and loaded every cover one by one) |
| `version.txt` | `build.bat` | The version (from the hashes of `catalog.json` and `art_pack.zip`): the console downloads them again when it changes. Store 0.6.3 doesn't check `catalog_sha256`: any `catalog.json` here is used |
| `fonts/` | the kit (from the store's `app/fonts`) | Outfit, for the placeholder covers |
| `tu_titles.txt` | you | The games `pull_tus.bat` gets official title updates for (title IDs) |
| `title_id.bat` | – | Drag a game folder onto it: prints the title ID to put in an entry (Xbox 360 or Original Xbox) |
| `entries/title_updates/tu_*.json` | `pull_tus.bat` / `pull_all_tus.bat` | One per title update from XboxUnity (yours to edit; a new pull updates only the download fields) |
| `art/titles/` | `build.bat` | One 240x340 cover per game, shared by its title updates (not in `art_pack.zip`: the store fetches each when it's shown) |
| `raw_art/titles/` | `pull_tus.bat` / `pull_all_tus.bat` | The games' covers as XboxUnity sent them (a local cache, not pushed) |
| `genres.txt` | you | Your own category for a game when build.bat's guess is wrong: `KEY = Category` (build_catalog 2.14, see below) |
| `regions.txt` | you | A copy's region and languages: `media 5EBC433D = Europe \| En,Fr,De` (build_catalog 2.14, see below) |
| `.genre_cache.json` | `build.bat` | Wikipedia's genre list and each copy's disc media ID, so they're asked for once (a local cache, not pushed) |

## Covers without collecting them

`build.bat` handles covers itself:
- **XboxUnity.** For any entry with a `title_id` and no cover of its own (`raw_art\<id>_cover.*` or `community_art`), it asks XboxUnity (official covers first, then the best rated). It saves the picture as `raw_art\xboxunity\<TITLEID>.jpg`, so it's downloaded once and the next builds don't ask again. (Up to 2.6 it went to `raw_art\<id>_cover.jpg`; such a copy still counts as XboxUnity's when it matches the one in `raw_art\xboxunity` or `raw_art\titles`.)
- **Full case wraps.** If XboxUnity sends the whole case (back, spine and front), the front panel is used.
- **No cover on XboxUnity.** Titles with none are remembered for 30 days in `.unity_cache.json`.
- **Placeholders.** Anything still without a cover gets a Night Hunt placeholder: the night sky, the moon, the title and a PORT / HOMEBREW / TITLE UPDATE chip. It's made fresh at each build and never saved in `raw_art\`, so a real cover you drop in later replaces it.
- **Your own cover always wins.** Each picture comes from the first of: `raw_art\` (yours) → `community_art\` → XboxUnity → a placeholder. To change a fetched one, drop your own `raw_art\<id>_cover.jpg`.
- **Original Xbox too.** XboxUnity keeps Original Xbox covers under the XBE's title ID (`5454000E` GTA III, `54540073` Vice City, `545400A3` San Andreas Rev 1), so `og_xbox` entries get their game's box art the same way as `xbox360` ones. `"section": "original_xbox"` and `"xbox_360"` are accepted too (written as `og_xbox` / `xbox360`).
- **Already pulled.** A game cover `pull_all_tus.bat` saved in `raw_art\titles\` is used without asking XboxUnity again.
- **When XboxUnity isn't answering** (busy, or slowing you down after a long pull): each cover request gives up after 25 seconds, `build.bat` stops asking after 3 failed covers in a row, and `pull_all_tus.bat` after 8. Nothing is marked as missing then, so the next run simply asks again. Only XboxUnity really saying it has no cover is remembered (for 30 days).

Ports and patches carry their base game's title ID, so they get the base game's box art (Call of the Dead → Black Ops II). Ways to change that:
- `build.bat --unity-covers retail` fetches only for games, title updates, DLC and anything in the `xbox360` / `og_xbox` sections, so ports and homebrew get placeholders.
- `--unity-covers off` asks XboxUnity nothing.
- `--refresh-unity` asks again about titles it had no cover for.
- `--no-placeholders` makes no placeholders.

The placeholder text uses `fonts\` (Outfit, SIL Open Font License, the same font as the store).

## Community artwork (community_art/)

XboxUnity doesn't take new uploads any more, so ports and new releases (a future Vice City Stories port, say) need their
pictures from somewhere else. Anyone can send a pull request with a folder in `community_art\`:

    community_art\vcs\cover.png        the entry with "id": "vcs"
    community_art\vcs\banner.png
    community_art\vcs\shot1.png ... shot8.png
    community_art\vcs\credit.txt       one line: the artist's name (shown as "art by ..." on the console)
    community_art\4D5307E6\cover.jpg   a title ID folder: every entry with that title_id

`build.bat` uses them for entries without a picture of your own in `raw_art\`, before asking XboxUnity, and prints a
`community_art:` line (and a note when a folder matches no entry, or when your own raw_art cover is in the way). Sizes,
formats and how an artist can try a cover on the console first are in `CONTRIBUTING_ART.md`. Placeholder covers are marked
in catalog.json (`cover_placeholder`), so the console's Download artwork never puts one over Aurora's own cover.

### Which title ID? (title_id.bat)

Drag a game folder (with `default.xex` or `default.xbe`), a Content title folder, a GOD package or a title update onto `title_id.bat`. It prints the title ID the store reads on the console, ready for `"title_id"` / `"needs_title_id"`. For an Original Xbox game that's the XBE's title ID; it is also what XboxUnity files the cover under. Different releases of one game have different IDs: San Andreas Rev 1 is `545400A3`, while `54540086` is another San Andreas release. A patch made for one release should name that release's ID.

## Official title updates (pull_tus.bat)

Put your games' title IDs in `tu_titles.txt`, one per line, and double-click `pull_tus.bat`. For each game it asks XboxUnity for its title updates and writes one entry per disc version: `entries\title_updates\tu_<title ID>_<disc media ID>_<base version>_<TU>.json`, for example `tu_415608c3_05c7492a_20000002_18.json`. Then it runs `build.bat` and shows the checklist.

- **Only the newest** update for each disc version (`pull_tus.bat --all-versions` for every one). When a newer one comes out, the next pull adds it and moves the old entry to `.sync_backup\`.
- **One disc only:** put media IDs after the title ID, e.g. `415608C3 05C7492A`. The store shows a TU's disc next to it on the game's page, and marks the one that fits the copy on your console ("FITS YOUR COPY").
- **Checked before it's written:** for each update it reads the start of the real file (one small request): the exact size, the file name XboxUnity gives it, and its header (LIVE/PIRS, the title ID, the disc media ID, the base version). Updates for the wrong game, CON files or files without a usable name are left out and named.
- **Hashes:** XboxUnity lists a SHA-1 for each update. The first pull downloads the smallest one once to make sure that's the file's SHA-1, and remembers the answer in `.unity_cache.json`. If it is, entries get `"sha1"`; if it isn't, they get none (the console still checks the header) unless you run `pull_tus.bat --verify-tus all`, which downloads each update here and records its real SHA-1 and SHA-256.
- **Your entries are safe:** files you wrote yourself are never touched, even with a `tu_` name. In pulled ones you can change the title, description and category; a new pull only updates the download fields.
- **On the console** (store 0.5.1 or newer) these install as `package_type: "raw_tu"`: the header is checked, then the file goes to `Hdd1:\Content\0000000000000000\<title ID>\000B0000\` (a `TU_...` name goes to `Hdd1:\Cache\`).

These entries point at XboxUnity's own download links, so nothing gets uploaded to GitHub for them. The `bo2-tu17` / `bo2-tu18` entries in the kit are the hand-made way to do the same thing from your own GitHub release; once you pull BO2's updates you can delete those two.

## Every title update on XboxUnity (pull_all_tus.bat)

`pull_all_tus.bat` does the same for **every Xbox 360 game on XboxUnity that has title updates**, with each game's cover. No game downloads are added: only title updates.

- **The first run takes a while:** a few thousand small requests to XboxUnity, paced gently (6 at a time, 6 a second), so roughly 15-25 minutes. It shows progress every few seconds. XboxUnity is a community site, so please keep the default pace (`--rate` goes up to 10).
- **Later runs take seconds:** it reads XboxUnity's list (52 pages) and asks again only about games whose updates changed.
- **Ctrl+C is safe:** it stops after the requests in flight and keeps what it checked. Run it again to carry on.
- **If XboxUnity asks it to slow down** (HTTP 429), it waits as told and goes slower.
- **Xbox Live Arcade titles** are left out unless you run `pull_all_tus.bat --include-xbla`.
- **Covers:** each game's cover is kept in `raw_art\titles\` (not pushed). `build.bat` makes one 240x340 `art\titles\<title ID>.jpg` per game for all its updates. These stay out of `art_pack.zip`: the store fetches a cover the first time it's shown, so consoles don't download about 15 MB of covers whenever one changes. `build.bat --pack-title-covers` puts them in the pack anyway.
- **On the console** (store 0.5.2 or newer): title updates don't fill the tabs. Discover's **Updates for your games** row offers the newest title update that fits each game on your console that isn't up to date, and See all lists them all. Game pages and search (Y) still list every title update.
- **The checklist** sums them up in one line instead of thousands of rows.

- **Progress is saved every minute**, so closing the window or a crash loses at most a minute of checking. Ctrl+C still saves everything right away.
- **Covers later:** if the covers didn't come through (XboxUnity was busy), run `pull_all_tus.bat` again another time. Everything else is already saved, so it mostly just fetches the covers.
## Filling in sizes, hashes and links automatically

| Double-click | What it does |
|---|---|
| `sync_releases.bat` | Reads every `.zip` / `.7z` / `.rar` in `releases\` (and `.json` port manifests). For each one it finds the entry and writes its exact `size_bytes` and `sha256`. Then it runs `build.bat` and prints the readiness checklist. |
| `sync_github.bat` | Does the same, and also reads the latest release of each public VEXN0IR repository. It sets each matched entry's `archive_url` to the asset's download link, plus `size_bytes`, and `sha256` when GitHub has the asset's digest. |

A file finds its entry by, in order:
1. `"_release"` in the entry (an exact name, or a pattern like `"Kaos-Byte*-Peer-Pressure.zip"` that survives version bumps)
2. the entry's `archive_url` file name
3. the entry's id (`PaPLoader_2.0.1.zip` → `paploader`; case, `-` `_` `.` and a trailing version don't matter), or `"_repo"` when that repository's latest release has a single archive
4. the title
5. the id as a prefix

Only those values change. Descriptions, `featured_rank`, `changelog` and the file's layout stay as they are, and every changed entry is backed up to `.sync_backup\` first. Several files that fit one entry equally (say a Peer Pressure and a Dashlaunch build) are never guessed: the entry needs a `"_release"`. `"_release"` and `"_repo"` are left out of `catalog.json`.

The checklist marks an entry **ready** when it has a download link, a real SHA-256 and a cover in `raw_art\`. It flags:
- **CHECK**: the link points to a different file than the one that was hashed
- **zeros**: the placeholder hash is still there
- **STALE**: the GitHub file changed and GitHub gave no hash

Each of these comes with the next step to take. The checklist only reports: since store 0.6.3 an entry without a SHA-256 (or with the zeros) still builds and downloads, just without the check.

Without a token GitHub allows 60 requests an hour, which is plenty for a handful of repositories. For more, `set GITHUB_TOKEN=...` in the window before running. The token is sent only to the GitHub API and never written to a file. `releases\`, `.sync_backup\` and `.sync_cache.json` are in `.gitignore`: the files go in GitHub Releases, not in the repository (GitHub refuses files over 100 MB in a repository anyway).

## Categories, regions and best sellers (build_catalog 2.14)

`build.bat` fills these in by itself; nothing is written back to `entries/`, and a value an entry sets itself always wins.

- **Category** - one of the store's 9: Action, Adventure, Horror, Platformer, Racing, RPG, Shooter, Sports, Tools & apps.
  In this order: the entry's own `category`; `genres.txt`; homebrew → Tools & apps; the franchise rules (Call of Duty /
  Halo / Battlefield / Gears / BioShock → Shooter, Forza / Dirt / Burnout / Need for Speed → Racing, Resident Evil / Dead
  Space / Silent Hill / Alan Wake → Horror, FIFA / Madden / NBA / WWE / Skate → Sports, Skyrim / Fallout / Mass Effect /
  Dark Souls / Final Fantasy → RPG, Sonic / Rayman / Banjo / Lego → Platformer, Assassin's Creed / Tomb Raider / GTA /
  Red Dead → Adventure); the Genre(s) column of Wikipedia's two *List of Xbox 360 games* pages (about 2,100 games, asked
  for once a month); words in the title (mostly for indie games: "racing", "zombie", "soccer", "massage" ...); else Action.
  Puzzle, music, party, fighting and strategy games land in Action - the nearest of the 9.
  The old import labels (Indie, Arcade, Games, Demos) aren't treated as a choice: they move to `collection`.
- **genres.txt** - one line per fix, `KEY = Category`. KEY is an entry id, a title ID (every copy of that game) or a
  title. Indie games share title ID 584E07D2, so use their entry id.

      halo-wars-4d5307ea-v0.0.0.7 = Action
      4D5307E6 = Shooter
      Viva Pinata = Adventure

- **Copies** - downloads of one game (same title ID and name; trials kept apart) get the same `copy_group` (the newest
  copy's id). An entry can set `copy_group` itself to join copies with different names (a Fable II Italian edition, say).
- **Disc media ID** - for games with more than one copy, build.bat reads each zip's package header with two small
  range requests (about 35 KB) and writes `media_id` and `base_version` - that's what ties a copy to its title updates.
  The first build reads about 1,200; later builds use `.genre_cache.json`. `--read-headers all` does every game,
  `--read-headers off` none.
- **Region and languages** - `region` is a short label the store shows on a copy's tab (16 bytes at most):
  `USA · NTSC-U`, `Europe · PAL`, `Japan · NTSC-J`, `Asia · NTSC-J`, `Korea · NTSC-J`, `Region Free`, else `Build v0.0.0.x`
  (or `Disc <media ID>` / `Copy 2` when two builds match). Where it comes from: the entry; `regions.txt`; Redump's Xbox 360
  DAT when it knows just one release region for that game (put `Microsoft - Xbox 360 - Datfile (...).dat` or its .zip in
  this folder or in `redump\`, from redump.org); Japanese or Korean letters in the title (the language, and a region for
  non-indie games). XboxUnity has no region or language field, and these downloads' names don't say.

      media 5EBC433D = Europe | En,Fr,De        # a disc media ID (the game page shows it as "disc ...")
      555307D4 v0.0.0.9 = Japan                 # one copy: title ID + version
      555307D4 = Region Free                    # every copy of a title ID
      assassin-s-creed-555307d4-v0.0.0.11 = USA # an entry id

- **Best sellers** - the top 10 of the Xbox 360 and of the Original Xbox get `bestseller_rank` (1-10) and
  `bestseller_list`, matched by title ID (Original Xbox games also by their "Xbox Originals" ID, or by name among
  original Xbox games). Trials don't count. The build lists the ones not in the catalog yet.

## Updating the catalog

1. Edit or add files in `entries/` (the fields are in `entries/README.txt`).
2. Put new pictures in `raw_art/` (any size; the builder crops and resizes them), and the release files in `releases/`.
3. Double-click `sync_releases.bat` (or `sync_github.bat` once the files are in GitHub Releases); it runs `build.bat` for you.
   `build.bat` on its own (or `py build_catalog.py live .`) still just builds.
4. Commit and push everything (`catalog.json`, `version.txt`, `art_pack.zip`, `art/`, `shots/`,
   `entries/`, `raw_art/`).

Consoles pick up the change at their next start. GitHub's raw file cache can take a few
minutes; the store notices when `catalog.json` doesn't match `version.txt` yet, uses it anyway
and checks again on the next start.

The pictures need Pillow once: `py -m pip install pillow`.

`py build_catalog.py live . --check-links` also asks each download's server for its size (it
fills in a missing `size_bytes` and flags broken links); add `--compute-sha256` to download and
hash files that have no `sha256` yet.

## Downloads themselves

Put the files people download in this repo's **Releases** (or anywhere with direct HTTP(S)
links that allow Range requests) and use those links as `archive_url`. Never put logins in an
entry: a download that needs a login gets `"requires_auth": true`, and the login itself lives
only on the console in `Hdd1:\Artemis360\auth.cfg`.

## Before the first push

The entries were made from the store's built-in sample list. Their `size_bytes` and `sha256`
are placeholders (all zeros), and `weekly_downloads` / `likes` start at 0. `sync_releases.bat` /
`sync_github.bat` replace the sizes and hashes; the checklist shows what's still missing.
`bo2-sr`, `olympus360` and `kaos-byte` already name their GitHub repositories (`"_repo"`), and
`kaos-byte` offers the full Peer Pressure build (`"_release": "Kaos-Byte*-Peer-Pressure.zip"`):
change that if you'd rather it served the Dashlaunch one.

## Tools added since store 0.5.3

**Add-ons (store 0.5.4): `build_dlc.bat`.** Put each add-on in `dlc_staging\` (one .zip / .7z / .rar per game's
packages, or a single LIVE/PIRS package; `dlc_staging\README.txt` has the rules), run `build.bat`, then
`build_dlc.bat`. It writes `dlc.json` (only games that have add-ons, matched to catalog.json by title ID) and adds
`dlc_sha256` to `version.txt`. Upload the files in `dlc_staging` to the GitHub release with the tag `dlc`, then push
`dlc.json` and `version.txt`. On the console the game's page gets a "DLC & add-ons" row. Same rule as the catalog:
your own ports, patches and homebrew packed as add-ons, not paid Marketplace DLC.

**Internet Archive catalog (store 0.6.0): `build_ia.bat`.** Put up to 8 of your uploads in
`ia_uploads.txt` (identifier + kind: app, game or og), run `build.bat`, then `build_ia.bat`. It
writes `ia\catalog.json` + `ia\manifests\` and adds `ia_sha256` to `version.txt`. Private uploads:
export your archive.org cookies to `%USERPROFILE%\Artemis360\cookies.txt` (outside this folder).

**Your own links: `import_sources.bat` then `build_local.bat`.** Paste 1-12 links
(a file, a server's folder page, or an item's `/details/` / `/metadata/` link); it writes
`user_sources.json`. `build_local.bat` (`py build_catalog.py local .`) makes
`local_catalog\Artemis360\` = this catalog + `dlc.json` + `ia\` + your entries, for a USB drive
(`Usb0:\Artemis360\catalog.json`, then Settings > Store catalog > the USB copy).
`build_local.bat --out .` (build_catalog 2.9) puts your entries straight into this folder's own
`catalog.json` and updates `version.txt`, so consoles download it at their next start; your covers go in
`art\local\`. Run it again after `build.bat` (which rebuilds `catalog.json` from `entries\` alone); each run
replaces the entries the last one added (`.local_merge.json`). A `local_catalog\Artemis360\catalog.json`
copied over this folder's `catalog.json` by hand works too (consoles that kept the old one with the same
version get it with Settings > Store catalog > Refresh catalog now). `.gitignore` no longer lists
`user_sources.json` or `local_catalog\`: git and GitHub Desktop pick them up like any other file.

**Your own add-on (DLC) links: `import_dlc.bat` then `build_local.bat` (import_dlc 1.0, build_catalog 2.12,
build_dlc_catalog 1.1).** Works like `import_sources.bat` (and needs `import_sources.py` next to it): paste 1-12
links - a .zip / .7z / .rar, a raw add-on package, a server's folder page, or an item's `/details/` / `/metadata/`
link; `again` and `--recheck` work the same way. The title ID and name come from a file name like
`Alan Wake_4D530805.zip` (any language: `サイコブレイク_425307F7.zip`), else from a folder in the link
(`.../4D530805/Pack.zip`, `.../Alan Wake (4D530805)/Pack.zip`) or the item's title; you're asked only for files that
have none. A raw package is read by its header: only add-ons (content type 00000002; `--allow-type 00030000` /
`00020000` / `00009000` for themes, gamer pictures, avatar items) - title updates and games go through
`import_sources.bat`, CON packages are refused. A RAR split in volumes is left out: the console's add-on downloads
take one file. It writes `user_dlc_sources.json` and adds it to `.gitignore`; `build_local.bat` merges it with this
folder's `dlc.json` into `local_catalog\Artemis360\dlc.json` (artemis.dlc/1, keyed by title ID) for your USB drive.
This folder's own `dlc.json` and `entries_dlc\` are never changed by that (`--out .` doesn't merge your add-ons;
`--no-dlc` leaves them out). `import_dlc.bat --to-entries-dlc` writes `entries_dlc\<title ID>\<id>.json` instead,
one file per add-on, and `build_dlc.bat` reads that folder into the public `dlc.json` (each add-on looked at over
Range like an index item; only games in `catalog.json`, as for `dlc_staging\`). `local_catalog\` itself isn't in
`.gitignore` (see above), so a commit of the whole folder takes `local_catalog\Artemis360\dlc.json` along.

**Games on Demand games kept as one file (store 0.6.5, import_sources 1.4, build_catalog 2.11).** A GOD game is
a header plus its `.data\Data0000, Data0001 ...` parts; some uploads glue them into one file (the 0xB000-byte header
with all of its parts right behind it - often called a "PIRS" or "LIVE" GOD file). Such a file can be a raw entry, a
bare file anywhere in a .zip / .7z / .rar, or a file in a Content tree's `00007000` folder: the console splits it back
into `Content\0000000000000000\<title ID>\00007000\<name>` + `<name>.data\Data0000 ...` as it downloads or unpacks
(every part 0xA290000 bytes, about 170 MB, the last one smaller), never writing one file over 4 GB, so games over
4 GB work too - also in a ZIP64 .zip and in one pass from the network. The header isn't changed, and the game gets
the usual full hash check. Refused with the reason: an STFS package of type 00007000 (that's not a GOD game and can't
be split into one) and any other one-file package over 4 GB - a raw entry like that is refused before anything is
downloaded. Small one-file packages (DLC, Arcade games, title updates) still go in as they are; `TU_...` cache
updates from an archive go to `Hdd1:\Cache`. Links: `import_sources.bat` and `build.bat` / `build_local.bat` write
every link UTF-8 percent-encoded - `Viva Piñata (USA).zip` becomes `Viva%20Pi%C3%B1ata%20(USA).zip`, Japanese titles
the same way, a `%XX` already in a link is kept as it is (never `%25XX`), and an international host name gets its
`xn--` form.

**One-file Xbox packages (store 0.6.4, import_sources 1.3, build_catalog 2.10).** A PIRS / LIVE / CON container
that is a single file - no `.data` folder: an Arcade game, a demo, a theme ... - installs straight into
`Content\0000000000000000\<title ID>\<content type>\`, named by its content ID, the way the console names it. No
converting to SVOD first. It can be the entry's whole download (`"package_type": "raw"`), a bare file in a .zip /
.7z / .rar (no extension, or .pirs / .live / .con / .stfs), or a file in a Content tree (since 0.6.5 a tree's
`00007000` folder takes only a GOD game kept as one file, see above). The
console reads the header first and still refuses a damaged one, a file that isn't a package, an SVOD header
without its `.data` folder, a saved game or profile, and a package whose title ID isn't the entry's.
`import_sources.bat` keeps such files (title, title ID and type from the header); title updates still become
`raw_tu` entries and add-ons still go in `dlc.json`.

**SHA-256 is optional (store 0.6.3, build_catalog 2.9, import_sources 1.2).** Ports and patches no longer need
one. A `sha256` that's missing, `""` or all zeros (`000...0`) is left out of `catalog.json` and the console
doesn't check that download; a real one (64 hex digits, or a `sha1` of 40) is still checked.
`import_sources.bat` reads a `SHA256SUMS` / `.sha256` next to a file and never asks to hash anything
(`--hash` still does it if you want).

**Forgot something? Run `import_sources.bat` again (import_sources 1.1).** It lists the links you've added
and keeps every entry as it is. Paste only what you forgot; files already in `user_sources.json` aren't
checked again. Pasting a link you used before (or typing `again` for all of them) shows only its files that
aren't in your list yet, with the section that link's entries already use as the default. `--recheck`
checks the old ones again too (sizes, logins) and updates them, keeping their ids and your edits.

`build_local.bat` also reads the title ID in your entries' names ("Halo 3 4D5307E6 v0.0.0.5"): the store
shows "Halo 3", and the ID gives each game its cover (your catalog's, `raw_art\titles` from your title update
pulls or `raw_art\xboxunity` from build.bat, else XboxUnity, kept in `raw_art\titles`) in `local_catalog\Artemis360\art\`, its title updates and its
installed badge. `build_local.bat --tu-titles` adds your games' IDs to `tu_titles.txt`; then `pull_tus.bat`,
`build.bat` and `build_local.bat` bring in their official title updates.

## The game directory (pull_titles.bat)

`pull_titles.bat` asks XboxUnity for its list of Xbox 360 and XBLA games and writes `games_index.json`
(schema `artemis.index/1`): title ID, name, section, an arcade flag, the update count and a cover - **no
download links, ever** (build.bat stops if one gets in). Covers go to `raw_art\titles` (kept, not pushed);
`build.bat` makes the 240x340 ones in `art\titles\`, points the directory at them and adds
`index_sha256` / `index_titles` to `version.txt` (it now keeps other tools' lines there too, like
`dlc_sha256` and `ia_sha256`). The first run fetches thousands of covers (a long while; Ctrl+C and run
it again carries on). Push `games_index.json` and `art\titles\` with git or GitHub Desktop: that's
thousands of files, more than the website takes.

`build_local.bat` binds your own links to the directory's games by title ID (they take its names and
covers) and copies `games_index.json` to `local_catalog\Artemis360\`. Store 0.6.1 doesn't read
`games_index.json` yet: browsing the directory, "No source linked" and the rest need the store update.
