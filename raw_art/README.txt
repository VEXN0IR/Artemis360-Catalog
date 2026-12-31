Artemis360-Catalog - your pictures (any size; the builder crops to shape and resizes)
Created by V£XNØIR.

  <id>_cover.png      box art      -> art/<id>_cover.jpg   240x340  (in art_pack.zip)
  <id>_banner.png     page banner  -> art/<id>_banner.jpg  960x540  (in art_pack.zip)
                      and the Discover hero
  <id>_shot1.png      screenshots  -> shots/<id>_1.jpg     1920x1080 (up to 8 per item,
  ... <id>_shot8.png                  fetched when someone opens the page)

You don't have to collect covers: build.bat fetches <id>_cover.jpg from XboxUnity for any
entry with a title_id (once - it stays here), and makes a Night Hunt placeholder for anything
still without one (not saved here, so a real cover you add later wins). A full case wrap
(back | spine | front) is fine: the front panel is used.

png, jpg, webp or bmp. The output is always baseline JPEG: the console's decoder doesn't
read progressive JPEG. Pictures are cropped from the middle to the target shape, so keep the
important part centred. "cover" can also be written "boxart"; "banner" can be "hero";
"shot" can be "screenshot".
