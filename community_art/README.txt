community_art - covers, banners and screenshots from the community (Artemis 360 store, build_catalog.py 2.7)

One folder per entry id (entries\<id>.json) or per 8-digit title ID:

    community_art\<id>\cover.png       box art (front only, or the whole case insert)
    community_art\<id>\banner.png      16:9, 1920 x 1080
    community_art\<id>\shot1.png ...   screenshots, 1920 x 1080, up to shot8
    community_art\<id>\credit.txt      the artist's name, one line ("art by ..." on the console)

build.bat uses these for entries without their own picture in raw_art\, before XboxUnity.
How to make and send them: CONTRIBUTING_ART.md (one folder up).
