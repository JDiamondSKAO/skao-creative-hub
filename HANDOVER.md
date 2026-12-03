# Creative Hub handover

Updated 3 December 2026, for whoever picks this up next, whether a person or another AI. Read [AGENTS.md](AGENTS.md) for the working rules and [README.md](README.md) for how the project fits together.

**This repository is public.** Internal links, credentials and working notes live in local files on the owner's Mac, listed at the end.

## Where things stand

- **Live.** Theme **2.25.3** runs on the Scroll Viewport site for the Confluence space `CRH`. It was uploaded and checked on 3 December, with version 1.1 of the SKAO slide deck attached to Slide deck and template. Branch `main` holds the latest release, and each release is tagged.
- **2.27.1 is packaged** (it includes 2.26.0 to 2.27.0). Upload the theme files `page.vm`, `main.js` and `style.css` from `release/go-live/theme/`. No files need uploading to Confluence.
  - It simplifies Slide deck and template: the slide deck leads in its own panel, then the blank template's six versions, then Good to know.
  - The announcement bar can set its own label.
  - Just added shows Canto files tagged "Hub feature" (see below).
  - Approved slide decks has a Sustainability topic.
- **Adding a deck to Approved slide decks:** `python3 scripts/add_deck.py "YYYY-MM Title.pptx" --speaker … --event … --topic …`. It sends the deck, labelled approved, with its details and a same-named cover picture. Decks must be under 100 MB, Confluence's limit on this site. The first was the DG's ICRI 2026 talk (3 December), a library copy whose trailer slide links to the trailer in the portal.
- **Canto files in Just added.** Tag a file "Hub feature" in Canto's staff library (approved, uploaded in the last 90 days), then refresh the Canto snapshot:
  1. `python3 scripts/canto_sync.py --dry-run --out build/canto --env dev/canto.env` reads Canto and writes the snapshot locally. Its log lists what's in Just added.
  2. `python3 scripts/canto_sync.py --publish` sends it to the Photography Media page. It asks for your Confluence token; the clipboard works too, as with the other tools.
  The first files through were the event trailer and the ICRI 2026 animations (3 December).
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
- **Canto slideshow.** Published from a 20 October snapshot (`canto_sync.py --publish`). The theme reads it straight from the Photography Media page.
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
| `GO-LIVE.md` | The step-by-step go-live guide |
| `SHARE-YOUR-PRESENTATION.md` | The Share form wording, review steps and reply templates |
| `UPLOAD-PLAN.md` | The original Confluence plan |
| `build/` | Generated pictures, the Canto snapshot and form covers |
| `release/` | Packaged themes, and `release/go-live/` (theme files, files per page, page text) |
