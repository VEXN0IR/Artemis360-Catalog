Artemis360-Catalog - entry files (one .json per item)
Created by V£XNØIR.

Name each file after its id: entries/coast-port.json for "id": "coast-port".
Files that don't end in .json (like this one, or _example.json.txt) are skipped.
entries/title_updates/ holds what pull_tus.bat / pull_all_tus.bat make (read the same way).

Required
  id                 a-z 0-9 . _ -  (up to 64); the store keys the wishlist and likes on it
  title              up to 128 bytes
  section            ports | og_xbox | xbox360 | homebrew  (the store's tabs and Discover rows;
                     "original_xbox" and "xbox_360" work too and are written as og_xbox / xbox360)
  package_type       god | zip | 7z | rar | iso | raw | raw_tu | port
                     (raw_tu: one title update file with no archive - store 0.5.1; "title_update"
                      means the same, and "raw" on a kind title_update is treated as raw_tu)
  archive_url        the direct download link (https://...)

Shop window
  category           Action, Adventure, Horror, Platformer, Racing, RPG, Shooter, Sports or
                     Tools & apps (the X Sort & filter categories; anything else shows under All)
  featured_rank      1-10: order in Discover's "Hottest This Week" banner; 0 or left out = not in it
  weekly_downloads   a whole number: the "Top downloads" sort and "5.4K downloads this week"
  likes              a whole number: the "Most liked" sort and the number next to the heart
  added_date         YYYY-MM-DD: the "Newest added" sort
  description        up to 4096 bytes (the page shows the first 3 lines)
  version            up to 32 bytes, e.g. "5.0"
  changelog          a list of lines (or one string): the Patch notes box on the page
  works_with         a list, e.g. ["Peer Pressure", "RGH/JTAG", "BadUpdate"]
                     (the "Peer Pressure ready" filter looks for "Peer Pressure")
  screenshots        filled in by the builder from raw_art/<id>_shot1..8; give links only if
                     you don't use raw_art

What it needs
  title_id           8 hex digits; required for ports, patches, title updates and DLC.
                     Xbox 360: from default.xex. Original Xbox: the XBE's title ID from default.xbe
                     (5454000E GTA III, 54540073 Vice City, 545400A3 San Andreas Rev 1). With no
                     raw_art\<id>_cover.*, build.bat takes the game's cover from XboxUnity by it.
  media_id           8 hex digits
  needs_title_id     the base game's title ID: Download first checks the console has it
  needs_tu           the title update it needs (with needs_title_id), e.g. 18 for TU18
                     -> missing game or older TU: a prompt with "Open <game>" (if the game is in
                        the catalog), "Get TU18" (if that TU is) and "Download anyway"

Download
  size_bytes         the file's size (the free-space check uses it; --check-links fills it)
  uncompressed_size  installed size, if known (the free-space check uses it too)
  sha256             64 hex digits; required for ports and patches (--compute-sha256 fills it)
  sha1               40 hex digits: the whole file's SHA-1, checked like sha256 (store 0.5.1);
                     title updates from XboxUnity come with one
  tu_file            raw_tu only: the file name it's saved as (42 characters at most). A name that
                     starts with TU_ goes to Hdd1:\Cache, others to <title ID>\000B0000; left out,
                     the console uses tu<version>_00000000
  base_version       8 hex digits: the game version a title update is for (from its header);
                     with media_id, the store marks the TU that fits the copy on the console
  requires_auth      true = a lock badge; the login lives only in Hdd1:\Artemis360\auth.cfg
  archive_parts      more volumes of a multi-volume RAR (archive_url = part 1)
  kind               game | port | patch | homebrew | title_update | dlc (from section if left out)
  platform           xbox360 | xbox (from section if left out)
  install_path       for files installs, e.g. "Apps\\My Tool"

Hints for sync_releases.bat / sync_github.bat (left out of catalog.json: they start with "_")
  _release           the release file for this entry: "PaPLoader_2.0.1.zip", or a pattern that
                     keeps working across versions: "Kaos-Byte*-Peer-Pressure.zip"
  _repo              the GitHub repository its releases are in: "Kaos-byte" (only its assets are
                     considered; with a single archive in the latest release, that one is used)
  _unity             written by pull_tus.bat in the entries it makes (XboxUnity's id and hash for
                     the update); sync_releases.bat leaves those entries alone

Never put a login, cookie, token or password in an entry: the builder refuses it.
