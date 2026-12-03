"""Add a talk to the Hub's Approved slide decks, from the terminal.

  python3 scripts/add_deck.py "2026-12 Green Generation, ICRI 2026.pptx" \\
      --speaker "Prof. Jessica Dempsey, Director-General" --event "ICRI 2026, Rome" --topic Sustainability \\
      --classification Unrestricted

- Name the deck "YYYY-MM Title.pptx": the month shows on its card. A picture beside it with the same name (.jpg or
  .png) goes up too, as its cover.
- The details go in the attachment's comment, the way the Hub reads them ("Speaker: … · Event: … · Topic: …"), and
  the deck gets the approved label. Also --audience and --made-by.
- Confluence takes files up to 100 MB. A bigger deck is refused here, before anything is sent.
- Adding a deck with the same name again uploads a new version, with the details given this time.

It asks for your Confluence token, which never shows. To use the clipboard instead, copy the token and put
CONFLUENCE_TOKEN="$(pbpaste)" in front of the command, then clear the clipboard with: pbcopy < /dev/null
"""
import argparse, json, os, sys, uuid
from pathlib import Path
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parent))
from canto_sync import http  # noqa: E402
from upload_kit import confluence_token, reason, signed_in  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
LIMIT = 104857600  # Confluence's attachment limit on the SKAO site (100 MB)


def library_page():
    """The Approved slide decks page, by its ID, so a rename in Confluence doesn't matter."""
    routes = json.loads((ROOT / 'evidence' / 'interior-route-map.json').read_text())
    return str(routes['master-deck.html']['id'])


def details(args):
    pairs = [('Speaker', args.speaker), ('Event', args.event), ('Topic', args.topic), ('Audience', args.audience),
             ('Made by', args.made_by), ('Classification', args.classification)]
    return ' · '.join(f'{k}: {" ".join(v.split())}' for k, v in pairs if v and v.strip())


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('deck'); ap.add_argument('--speaker'); ap.add_argument('--event'); ap.add_argument('--topic')
    ap.add_argument('--audience'); ap.add_argument('--made-by'); ap.add_argument('--classification')
    args = ap.parse_args(argv)
    deck = Path(args.deck).expanduser()
    if not deck.is_file(): sys.exit(f'No file at {deck}.')
    if deck.stat().st_size > LIMIT:
        sys.exit(f'{deck.name} is {deck.stat().st_size / 1e6:.0f} MB, over Confluence\'s 100 MB limit. Make a lighter copy first.')
    cover = next((deck.with_suffix(s) for s in ('.jpg', '.jpeg', '.png') if deck.with_suffix(s).is_file()), None)
    comment = details(args)

    base = os.environ.get('CONFLUENCE_BASE', 'https://confluence.skatelescope.org').rstrip('/')
    head = {'Authorization': f'Bearer {confluence_token()}', 'X-Atlassian-Token': 'nocheck', 'Accept': 'application/json'}
    get = lambda path: json.loads(http('GET', base + path, head)[1])
    signed_in(get)
    page = library_page()
    try:
        existing = {a['title']: a for a in get(f'/rest/api/content/{page}/child/attachment?limit=500').get('results', [])}
    except HTTPError as e:
        sys.exit(f"Confluence couldn't open the Approved slide decks page ({e.code}: {reason(e)}). Nothing was sent.")

    def send(path, comment_text=''):
        """Attach the file to the page (a new version if one of that name is there), with its comment."""
        boundary = uuid.uuid4().hex
        fields = [('minorEdit', 'true')] + ([('comment', comment_text)] if comment_text else [])
        body = b''.join(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields)
        body += (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{path.name}"\r\n'
                 f'Content-Type: application/octet-stream\r\n\r\n').encode() + path.read_bytes() + f'\r\n--{boundary}--\r\n'.encode()
        url = f'{base}/rest/api/content/{page}/child/attachment' + (f"/{existing[path.name]['id']}/data" if path.name in existing else '')
        reply = json.loads(http('POST', url, {**head, 'Content-Type': f'multipart/form-data; boundary={boundary}'}, body)[1])
        return (reply.get('results') or [reply])[0]['id']

    try:
        att = send(deck, comment)
        http('POST', f'{base}/rest/api/content/{att}/label', {**head, 'Content-Type': 'application/json'},
             json.dumps([{'prefix': 'global', 'name': 'approved'}]).encode())
        print(f'Added {deck.name} to Approved slide decks, labelled approved' + (f', with: {comment}' if comment else '') + '.')
        if cover:
            send(cover); print(f'Added its cover, {cover.name}.')
        else:
            print('No cover picture beside it, so the card shows a title slide in the topic\'s colour.')
    except HTTPError as e:
        sys.exit(f'Confluence said no ({e.code}: {reason(e)}).')


if __name__ == '__main__':
    main(sys.argv[1:])
