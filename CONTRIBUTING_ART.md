# Contributing artwork to Artemis360-Catalog

Covers, banners and screenshots for the Artemis 360 store come from `community_art/` when the
catalog's owner has no picture of their own for an entry. XboxUnity no longer takes new uploads,
so this is where art for ports, homebrew and new releases goes. Thank you for making some.

## 1. Find the entry

Every item has a file in `entries/`. Its `"id"` names your folder:

    entries/vcs.json        ->  community_art/vcs/

For a retail game you can also use its 8-digit title ID (`"title_id"` in the entry, or drag the game
folder onto `title_id.bat`). A title ID folder is used by every entry with that title ID:

    community_art/4D5307E6/

An id folder comes before a title ID folder. If the entry you want doesn't exist yet, ask for it in
your pull request (or an issue) first: a folder that matches no entry is left out of the build.

## 2. The files

| File | What it is | Size to aim for |
|---|---|---|
| `cover.png` / `cover.jpg` | The box art | Front only: about 1000 x 1415 (the Xbox 360 case shape, 129 x 183). Or the whole case insert (back, spine, front): 1800 x 1200, at least 900 x 600 |
| `banner.png` / `banner.jpg` | The wide picture at the top of the game's page and Discover | 1920 x 1080 (16:9), at least 1280 x 720 |
| `shot1.png` … `shot8.png` | Screenshots, in that order | 1920 x 1080 (16:9) |
| `credit.txt` | Your name, one line (64 characters at most) | – |

- **Formats:** PNG or JPEG (WebP and BMP work too). Any size: the build makes every size the console
  needs (240 x 340 covers, 960 x 540 banners, 1920 x 1080 shots, a full-size cover for Aurora).
  Transparent parts are filled with the store's dark blue.
- **Whole case or front?** A picture more than 1.2 times wider than it is tall counts as a whole case:
  the store shows its front panel (the right 129/273), and Aurora gets the whole thing. A front-only
  cover gets a dimmed back and a plain spine made for Aurora.
- **Keep the edges clear:** the store draws a few pixels of rounded corners over covers, and a
  "PORT" / "HOMEBREW" chip sits on the page, not on your art.
- **credit.txt:** the first line that doesn't start with `#` is shown on the game's page as
  "art by …". You can add a handle or a link after your name.

## 3. Try it on your console first (optional)

If your console runs Artemis 360 0.5.5 or newer, copy your files to

    Hdd1:\Artemis360\custom_art\<id>\cover.png   (and banner.png, shot1.png ...)

and start Artemis (or refresh the catalog in Settings › Store catalog). The store shows your pictures
instead of the catalog's, the game's page says "custom_art preview", and **Download artwork** puts
them into Aurora too, so you can see the cover on the case in Aurora's coverflow. Delete the folder
when you're done.

## 4. Send it

1. Fork VEXN0IR/Artemis360-Catalog and add your folder under `community_art/`.
2. Open a pull request. Say which entry it's for and, if you can, add a phone photo or screenshot
   of it in the store.
3. Don't edit `catalog.json`, `art/`, `art_pack.zip` or `version.txt`: the owner's `build.bat`
   makes those.

## Rules

- Send only art you made yourself or have the artist's permission to share, and credit them.
- No ripped logos or official box art you don't have the rights to, nothing that isn't safe for all
  ages unless the entry is marked mature, no watermarks or adverts.
- Pictures in `raw_art/` (the owner's) always come before `community_art/`. If your cover doesn't
  show up after a build, the build prints a note saying so.

Created by V£XNØIR.
