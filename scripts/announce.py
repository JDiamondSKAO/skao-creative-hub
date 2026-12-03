"""The Creative Hub's announcement bar, from the terminal.

The bar at the top of every Hub page shows the title of the newest page in the space labelled "announcement".
This script keeps one page for it, under the space's home page and with nothing on it, so the bar shows the
title as plain text. A word or two before a "·" becomes the bar's label: "Beta · Welcome…" shows "Beta".

  python3 scripts/announce.py "Beta · Welcome, EG, and thanks for testing the Creative Hub"   # show this
  python3 scripts/announce.py --show   # what the bar says now
  python3 scripts/announce.py --off    # hide the bar (the page stays, without the label)

It asks for your Confluence token, which never shows. To use the clipboard instead, copy the token and run
  CONFLUENCE_TOKEN="$(pbpaste)" python3 scripts/announce.py "…"
then clear the clipboard with: pbcopy < /dev/null

A new message is a new version of the page, so the bar shows again for anyone who closed the last one. The
script finds its page by a second label, "announcement-bar", so it never renames any other page.
"""
import json, os, re, sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent))
from canto_sync import http  # noqa: E402
from upload_kit import SPACE, confluence_token, reason, signed_in  # noqa: E402

SHOW, MARK = 'announcement', 'announcement-bar'
LONGEST = 120   # about one line in the bar on a laptop
# The theme's own rule for the bar's label (js/main.js, loadAnnouncement), so the preview here matches the Hub.
LEAD = re.compile(r"^\s*([^\W_][\w '-]{0,15}?)\s*[·:]\s+(\S.*)$")


def preview(title):
    """How the bar reads a title: its label, then the message."""
    lead = LEAD.match(title)
    return f'[{lead.group(1)}] {lead.group(2)}' if lead else f'[New on the Hub] {title}'


def labels(page):
    return {l.get('name') for l in ((page.get('metadata') or {}).get('labels') or {}).get('results') or []}


def main(argv):
    flags = {a for a in argv if a.startswith('--')}
    words = [a for a in argv if not a.startswith('--')]
    if flags - {'--show', '--off'} or len(flags) + len(words) != 1:
        sys.exit(__doc__)
    message = ' '.join(words[0].split()) if words else None
    if words and not message: sys.exit('The message is empty.')
    if message and len(message) > LONGEST: sys.exit(f'Keep the message under {LONGEST} characters, so it fits the bar.')

    base = os.environ.get('CONFLUENCE_BASE', 'https://confluence.skatelescope.org').rstrip('/')
    head = {'Authorization': f'Bearer {confluence_token()}', 'X-Atlassian-Token': 'nocheck', 'Accept': 'application/json'}
    get = lambda path: json.loads(http('GET', base + path, head)[1])
    send = lambda method, path, body=None: http(method, base + path, {**head, 'Content-Type': 'application/json'},
                                                None if body is None else json.dumps(body).encode())
    signed_in(get)

    def labelled(label):
        cql = f'type=page AND space="{SPACE}" AND label="{label}" ORDER BY lastmodified DESC'
        return get('/rest/api/content/search?' + urlencode({'cql': cql, 'limit': '10', 'expand': 'version,metadata.labels'})).get('results', [])

    try:
        showing, ours = labelled(SHOW), labelled(MARK)
        page = ours[0] if ours else None

        if '--show' in flags:
            print(f'The bar says: {preview(showing[0]["title"])}' if showing else 'The bar is hidden: no page is labelled "announcement".')
            for other in showing[1:]:
                print(f'  Also labelled "announcement", but older, so not shown: "{other["title"]}"')
            return

        if '--off' in flags:
            if page and SHOW in labels(page):
                send('DELETE', f'/rest/api/content/{page["id"]}/label?' + urlencode({'name': SHOW}))
                print('The bar is hidden. Its page stays, so switching it back on keeps the history.')
            else:
                print('The bar is already off, as far as this script goes.')
            for other in (p for p in showing if not page or p['id'] != page['id']):
                print(f'  Another page still carries the "announcement" label and will show instead: "{other["title"]}"')
            return

        if page:
            if page['title'] != message:
                # Keep whatever is on the page: send its own body back with the new title.
                full = get(f'/rest/api/content/{page["id"]}?expand=body.storage,version')
                send('PUT', f'/rest/api/content/{page["id"]}', {
                    'id': page['id'], 'type': 'page', 'title': message, 'space': {'key': SPACE},
                    'version': {'number': full['version']['number'] + 1, 'minorEdit': True},
                    'body': {'storage': {'value': full.get('body', {}).get('storage', {}).get('value', ''), 'representation': 'storage'}}})
            if SHOW not in labels(page):
                send('POST', f'/rest/api/content/{page["id"]}/label', [{'prefix': 'global', 'name': SHOW}])
            print(f'Updated. The bar now says: {preview(message)}')
        else:
            home = get(f'/rest/api/space/{SPACE}?expand=homepage')['homepage']['id']
            made = json.loads(send('POST', '/rest/api/content', {
                'type': 'page', 'title': message, 'space': {'key': SPACE}, 'ancestors': [{'id': home}],
                'body': {'storage': {'value': '<p></p>', 'representation': 'storage'}}})[1])
            try:
                send('POST', f'/rest/api/content/{made["id"]}/label', [{'prefix': 'global', 'name': SHOW}, {'prefix': 'global', 'name': MARK}])
            except HTTPError as e:
                sys.exit(f'Made the page "{message}", but Confluence wouldn\'t label it ({e.code}: {reason(e)}). '
                         f'Add the labels "{SHOW}" and "{MARK}" to it in Confluence, and the bar will show it.')
            print(f'Made the announcement page. The bar now says: {preview(message)}')
        print('Everyone who can open the Hub sees it on their next page load. People who closed the last message see this one.')
    except HTTPError as e:
        sys.exit(f"Confluence said no ({e.code}: {reason(e)}). Nothing else was changed.")


if __name__ == '__main__':
    main(sys.argv[1:])
