# Creative Hub handover

Updated 8 December 2026, for whoever picks this up next, whether a person or another AI. Read [AGENTS.md](AGENTS.md) for the working rules and [README.md](README.md) for how the project fits together.

**This repository is public.** Internal links, credentials and working notes live in local files on the owner's Mac, listed at the end.

## Where things stand

- **Live.** Theme **2.29.1** runs on the Scroll Viewport site for the Confluence space `CRH` (uploaded 8 December; the live `main.js` address ends `?v=48f7e1740d`). The Canto snapshot made on 7 December was published the same day. Each deck's topic pill has a soft tint of its colour and a small icon, and the topic filters show the same icons. Version 1.1 of the SKAO slide deck is on Slide deck and template. Branch `main` holds the latest release, and each release is tagged.
- **2.29.3 is packaged** (it includes 2.29.2, not uploaded on its own). Upload `page.vm`, `main.js` and `style.css` from `release/go-live/theme/`; nothing needs publishing. Once it's live, the `main.js` address ends `?v=aa9910648e`.
  - Approved slide decks has a "Before you start" panel beside its intro, with the reuse checks and the invitation to share a talk; they used to sit at the foot of the page. Any inner page can have one: sections marked `data-rail` go into it (`polish.py`).
  - The slide deck banner stacks properly on phones.
  - Video and animation gets the photo gallery's slow zoom (2.29.2). Every slideshow's first slide used to sit still for its first five seconds, which showed most on that page, where the gallery is the first thing you see.
- **What 2.29.0 brought:**
  - Approved slide decks can be tagged, and the tags are filters (below).
  - The SKAO slide deck says when it was last updated, beside the slides and in the banner on Approved slide decks.
  - Video and animation shows a short gallery of six videos with the caption on the picture, and the slideshows keep their collections after the library's December reshuffle (below).
- **Waiting on a decision:** the Science team keeps a Confluence area of slides from meetings and asked whether to migrate it here. Migrating would mean Communications approving every talk. The suggestion is to keep it where it is and link to it quietly from the foot of Approved slide decks, marked as not reviewed by Communications, with standout talks coming in through Share your presentation. Building the link needs the area's address in `dev/links.json`.
- **Shared through the form (3 December), on Approved slide decks since 8 December:** two science overview talks, topic Science. Both needed library copies under 100 MB: the 117 MB PowerPoint was trimmed to 51 MB, and the 1.7 GB Keynote was exported to an 88 MB PowerPoint with its three longest videos as stills. Both got new covers in the SKAO slide deck design. The page now has three decks.
  - Check classification in the slide **layouts** as well as on the slides: three slides carried For Project Use Only only in their layout footer, and were left out.
- **What 2.28.0 brought:**
  - Approved slide decks: cards of one height, the speaker with their role, the classification as a label, and no Preview.
  - All files lists the Canto files from Just added, under Photos and video.
  - Video and animation showed each video once, in its best version, with the caption under the picture. 2.28.1 replaces this with the short gallery.
  - Earlier in this run: Slide deck and template simplified, the announcement bar's own label, Canto files in Just added and the Sustainability topic.
- **Tags on slide decks** are the deck's Confluence labels, apart from `approved`. Add them in Confluence (the page's Attachments, then Labels) or with `add_deck.py --tags "Science, Timeline"` (`--details-only` for a deck already there). For now the owner wants one main theme per deck, its topic, so no extra tags are in use: Timeline was taken off the two science talks on 8 December. A label that matches the deck's topic (for example `science`) shows nowhere extra. To take a tag off, remove the label in Confluence.
- **Adding a deck to Approved slide decks:** `python3 scripts/add_deck.py "YYYY-MM Title.pptx" --speaker … --event … --topic …`. It sends the deck, labelled approved, with its details and a same-named cover picture. Decks must be under 100 MB, Confluence's limit on this site. The first was the DG's ICRI 2026 talk (3 December), a library copy whose trailer slide links to the trailer in the portal.
  - The details go up with the file and are written again as JSON if they arrived garbled, so "·" and accented names stay intact. If Confluence refuses that rewrite, the deck still gets its label and cover. (The ICRI deck's details read correctly in Confluence when checked on 8 December.)
  - `--details-only` changes a deck's details without sending it again. Fields you give replace those fields; the rest stay.
- **Canto files in Just added.** Tag a file "Hub feature" in Canto's staff library (approved, uploaded in the last 90 days), then refresh the Canto snapshot:
  1. `python3 scripts/canto_sync.py --dry-run --out build/canto --env dev/canto.env` reads Canto and writes the snapshot locally. Its log lists what's in Just added.
  2. `python3 scripts/canto_sync.py --publish` sends it to the Photography Media page. It asks for your Confluence token; the clipboard works too, as with the other tools.
  The first files through were the event trailer and the ICRI 2026 animations (3 December). All files lists them too.
- **The video gallery.** Video and animation shows six of the best videos (`VIDEO_GALLERY` in `canto_sync.py`), with the title and credit on the picture as in the photo gallery.
  - Our picks are in the local `dev/canto-videos.json`: Canto file names in order, each with the point to take its poster from (a share of the video's length, for example 0.3), or null for Canto's own poster. Choose frames without burned-in titles, name captions or subtitles, since the caption sits on the picture.
  - The sync shows the picks first and tops them up to six: a video tagged "Hub feature" first, then the newest, one from each set uploaded together (same album, same day), films and animations in turn. A pick it can't find is named in the log.
  - It reads frames straight from Canto's original: the download link gives a signed address that `ffmpeg` can seek in. Without `ffmpeg`, Canto's own posters stay.
- **The library's shape.** Early in December the staff library lost its "Asset library - Staff" level and "Hero shots" became "Featured images". Collections are now the first two levels below the staff folder, after any wrapper level every album shares, and an album with a parent groups under it. The old and new shapes give the same collections.
- **Versions of a video.** The gallery and the collections show each video once.
  - Each video shows once, in its best version: tagged "Hub feature" first, then landscape, not a social cut, subtitled, sharpest. Versions are matched by their tidied names, so name new versions like the old ones.
  - A label such as "For project use only" on any version shows on the one the Hub picks.
  - If Canto's poster for a video is a blank frame, the sync takes the liveliest of five frames from the video (it needs `ffmpeg`). For a particular frame, set the video's thumbnail in Canto and run the sync again.
- **The announcement bar** shows the newest page in the space labelled `announcement`. Its title is the message.
  - A word or two before a "·" or ":" becomes the bar's label: "Beta · Welcome, EG, and thanks for testing the Creative Hub" shows "Beta".
  - If the page is empty, the message is plain text. Otherwise it links to the page, inside the Hub.
  - `python3 scripts/announce.py "Beta · Welcome, EG, and thanks for testing the Creative Hub"` sets the message, `--show` says what the bar shows and `--off` hides it. It keeps one empty page under the home page, found by its second label `announcement-bar`, so it never renames another page.
  - Each new message is a new version of the page, so it shows again to people who closed the last one.
- **Uploading files** (`upload_kit.py --upload`) asks for your Confluence token. If pasting into the hidden prompt is awkward, copy the token and run `CONFLUENCE_TOKEN="$(pbpaste)" python3 scripts/upload_kit.py --upload "<page>"`, then clear the clipboard with `pbcopy < /dev/null`. It checks the token before anything else. If Confluence doesn't accept it, it says so and uploads nothing.
- **Confluence is set up.** The Hub's own text is in its pages, the newer pages exist (Partner templates, Partner logos, Construction overview, Share your presentation) and the page tree follows the Hub's sections. Pages the Hub no longer uses were moved to the space trash with `confluence_cleanup.py`, and the Events pages went with them. These scripts were run on 21 October, and `confluence_text.py` again on 26 November.
  - The second run gave three pages their Hub names: Approved slide decks, Slide deck and template, and Partner logos.
  - Pages that list files now show Confluence's own list of the approved files.
  - A renamed page's old address still works, because the site finds pages by the ID in the address.
  - Running the scripts again is safe. Pages already created or moved are skipped, and each text update is a new page version, so page history can bring back the old text.
  - `confluence_text.py` replaces each page's text with the Hub's. Before running it, check that nobody has edited the pages directly in Confluence.
- **Access.** Staff view the space through the staff group. If staff can open the homepage but not the pages behind it, check Space tools → Permissions → Restricted Pages, or Inspect Permissions. This happened once at launch.
  - If someone can't see the Hub at all, check the home page's own restrictions. A view restriction there hides every page below it.
- **Files.** The brand files are attached and labelled (`upload_kit.py`).
- **Canto slideshow.** Published from a snapshot (`canto_sync.py --publish`); the last one went up on 3 December. The theme reads it straight from the Photography Media page.
- **Share your presentation.** The button opens an Airtable form on the base **Shared presentations** (SKA Communications workspace). The form's address is `SHARE_DECK_FORM` in `dev/links.json`. The review steps and reply templates are in the local `SHARE-YOUR-PRESENTATION.md`.
- **Events is hidden** (`HIDDEN_SECTIONS` in `scripts/polish.py`) until it has been reworked and reviewed. Its designs are still in the code.
- **Review board.** A Miro board holds screenshots of every page with feedback boxes, matching 2.24.5. The side-menu fixes in 2.24.6 to 2.24.8 don't show at board scale.

## Next steps

1. **Daily Canto sync.** Rotate the Canto App Secret first. Then run `canto_sync.py` from a scheduler that keeps the Canto credentials and a Confluence token as secrets.
2. **IT service desk link.** It's the only link still missing (`IT_SERVICE_DESK`). Add it to `dev/links.json`, package and upload.
3. **New versions of the SKAO slide deck.** The deck gets a new version whenever its facts change, and its construction figures change every month. To put one on the Hub:
   1. In the local map (`dev/brandbank-map.json`), stage the deck as `YYYY-MM SKAO slide deck.pptx` in its example entry, and point `deck_renders` at the new version's slide renders.
   2. Set `DECK_VERSION` and `DECK_EDITION` in `scripts/slidekit.py`, then build, test and package.
   3. Run `python3 scripts/deck_images.py`, then `python3 scripts/upload_kit.py`, then `python3 scripts/upload_kit.py --upload "Slide deck and template"`. The new edition takes the approved label off the older one, and nothing is deleted.
4. **Approved slide decks.** Add talk decks to the Approved slide decks page.
   - Use lighter copies under 100 MB, named `YYYY-MM Title.pptx` and labelled `approved`.
   - Put the details in the attachment comment: `Speaker: … · Event: …`.
   - A JPG with the same name becomes the deck's cover.
   - Talks shared through the form can come in this way once they're chosen.
5. **Events.**
   1. Restore its five pages from the Confluence trash first, so they keep the IDs in `scripts/interiors.py`.
   2. Take `'Events'` out of `HIDDEN_SECTIONS`.
   3. Upload its files (`build/kit`, `build/event-files`).
6. **Housekeeping.**
   - Empty the Confluence trash once nobody needs the old pages.
   - The older release branches can be deleted, since all their work is in `main`.
7. **Brand bank flags.**
   - The Brand Book file is called v2 but its cover says v1.2.
   - On the colour sheet, `#9B6017` has the wrong RGB values (it should be 155, 96, 23).

## Known quirks

- **Confluence's own CSS reaches the theme** on the live site. It once pushed the side-menu title down and clipped its toggle. Layout-critical spacing is pinned, so keep it that way.
- **Pages are linked through the site's page tree.** Pages added later are found by title, ignoring capitals. Pages that existed at launch are found by page ID, so renaming them in Confluence is safe. If a newer page is renamed, update `interiors.PLANNED`.
- **The Hub starts in light mode.** People can switch with the moon button, and the Hub remembers per browser. The welcome note and the tour are remembered per browser too.
  - **Start fresh**, the small icon beside Take the tour in the footer, shows them again. So does `?fresh` in local test mode.
  - It was added for demos. To take it out, remove the `footer-tools` link in `footer()` in `scripts/build.py`, along with its test.
- **After adding a link name** to `scripts/links.py`, restart the local test server.

## Local-only files on the owner's Mac (not in Git, on purpose)

| File | What it is |
|---|---|
| `dev/links.json` | Internal document links, including the feedback and share forms |
| `dev/brandbank-map.json` | Where the brand files sit on the Mac |
| `dev/canto.env` | Canto and Confluence credentials: never print, copy or commit |
| `dev/canto-videos.json` | The video gallery's picks and their poster frames |
| `GO-LIVE.md` | The step-by-step go-live guide |
| `SHARE-YOUR-PRESENTATION.md` | The Share form wording, review steps and reply templates |
| `UPLOAD-PLAN.md` | The original Confluence plan |
| `build/` | Generated pictures, the Canto snapshot and form covers |
| `release/` | Packaged themes, and `release/go-live/` (theme files, files per page, page text) |
