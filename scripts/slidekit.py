"""Slide deck and template (was Standard SKAO template): the SKAO slide deck and the blank template in one place.

Communications' SKAO slide deck (ready-made slides with approved facts) leads the page in one panel: its cover,
version and download. The blank template it is built on follows, as six .potx files (one per information
classification) beside a picture of it. Good to know closes the page. The files are attached to the page in
Confluence (titled Slide deck and template there). The two slide pictures are attachments too, made by
scripts/deck_images.py under the names in PICTURES, so no slide images live in this repository.

Approved slide decks points here, since the slide deck is where a new presentation starts.
"""
import links
from brandkit import CLASSIFICATIONS

PAGE = 'standard-template.html'
TITLE = 'Slide deck and template'
# The slide deck has its own version, printed on its cover, and a new one whenever its facts are updated.
# The six templates keep theirs. 1.1 brought the construction figures up to 26 November 2026.
DECK_VERSION, DECK_EDITION = '1.1', 'November 2026'
TEMPLATE_VERSION, TEMPLATE_EDITION = '1.0', 'October 2026'

# Picture name -> the slide deck slide it shows (deck_images.py makes deck-cover.webp and deck-template.webp).
PICTURES = {'deck-cover': 1, 'deck-template': 43}


def slide(name, label='', page_id=''):
    """A 16:9 slide picture from the page's attachments, or a gradient slide until it loads."""
    return (f'<div class="slide-pic" data-kit-image="{name}"'
            + (f' data-kit-page="{page_id}"' if page_id else '')
            + (f' data-label="{label}"' if label else '') + '></div>')


def template_page():
    # The slide deck, front and centre: its cover as a small stack of slides, then what it is and the download.
    hero = (
        '<section class="deck-hero" id="slide-deck" aria-labelledby="deckHeading">'
        '<div class="deck-hero-pic">' + slide('deck-cover') + '</div>'
        '<div class="deck-hero-body"><p class="start-kicker">Ready-made slides</p>'
        '<h2 id="deckHeading">SKAO slide deck</h2>'
        '<p>The SKAO story in seven sections, with approved facts, photos, charts and layouts. '
        'Keep the slides you need and delete the rest.</p>'
        f'<ul class="start-meta"><li class="meta-date"><time data-file-date hidden></time></li><li>Version {DECK_VERSION}</li><li>PowerPoint</li><li data-file-size hidden></li>'
        '<li>Unrestricted</li></ul>'
        '<div class="start-actions"><a class="button" data-file-button="slide deck" hidden>Download the slide deck</a>'
        '<span class="file-pending" data-file-pending>Download coming soon</span></div>'
        '<p class="deck-hero-note">Each fact slide’s notes give its source and when it was checked. For this month’s '
        'construction figures, see <a href="site-progress.html">Construction overview</a>.</p></div></section>')
    # The blank template: a picture of it beside its six classification versions (the files fill the slot).
    blank = (
        '<section class="versions template-block" id="blank-template" aria-labelledby="blankHeading">'
        '<div class="template-block-head"><h2 id="blankHeading">Blank template</h2>'
        '<p>The same layouts, colours and fonts, ready for your own slides. Choose the version for your content’s '
        'information classification. Unrestricted has no label, for public talks. The other five print their label '
        'in the footer bar of every content slide.</p></div>'
        + slide('deck-template') +
        '<div class="template-files" id="choose-version"><div data-downloads-slot><ul class="variant-list">'
        + ''.join(f'<li>{c}</li>' for c in CLASSIFICATIONS) + '</ul></div></div></section>')
    gallery = links.pending('GOOGLE_SLIDES', 'Open the gallery')
    know = (
        '<section class="know-band" aria-labelledby="knowHeading"><h2 id="knowHeading" class="rail-title">Good to know</h2>'
        '<dl class="know-grid">'
        '<div><dt>Fonts</dt><dd>Noto Sans Light, Regular and Bold, already on staff computers. If text looks '
        'different, the deck’s Check your fonts slide shows what to do.</dd></div>'
        + links.needs('<div data-fact="google slides"><dt>Google Slides</dt><dd>There’s an SKAO template in the '
                      'Google Slides template gallery too, when you’re signed in with your SKAO Google account. '
                      + gallery + '</dd></div>', links.url('GOOGLE_SLIDES'))
        + '<div><dt>Joint work</dt><dd>Presenting with a partner? Use a <a href="partner-templates.html">partner '
        'template</a>.</dd></div>'
        f'<div><dt>Versions</dt><dd>Slide deck {DECK_VERSION} ({DECK_EDITION}), templates {TEMPLATE_VERSION} '
        f'({TEMPLATE_EDITION}). Downloaded copies don’t update, so check here before each talk.</dd></div></dl></section>')
    return ('<div class="task-intro"><div><span class="eyebrow">Slides for every talk</span>'
            '<p>Every SKAO presentation starts here. Take the slide deck for ready-made slides about the SKAO, '
            'or the blank template for your own content.</p></div></div>'
            '<div class="template-page" data-kit data-no-toc>' + hero + blank + know + '</div>')


def banner(template_id):
    """Approved slide decks: the slide deck leads, on the template page."""
    return ('<aside class="deck-banner" data-kit aria-labelledby="deckBannerHeading">'
            + slide('deck-cover', page_id=template_id) +
            '<div class="deck-banner-text"><p class="eyebrow">Starting a new presentation?</p>'
            '<h2 id="deckBannerHeading">Use the SKAO slide deck</h2>'
            '<p>Ready-made slides with approved facts, photos and layouts, beside the blank template.</p>'
            f'<p class="deck-banner-meta">Version {DECK_VERSION}<time data-file-date="slide deck" data-kit-page="{template_id}" hidden></time></p></div>'
            '<a class="button" href="standard-template.html#slide-deck">Get the slide deck</a></aside>')


def apply(pages, meta):
    pages[PAGE] = (TITLE, template_page())
    title, body = pages['master-deck.html']
    slot = '<div data-deck-library></div>'
    assert slot in body
    pages['master-deck.html'] = (title, body.replace(slot, banner(meta[PAGE]['id']) + slot, 1))
    return pages
