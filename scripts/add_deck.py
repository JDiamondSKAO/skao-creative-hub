"""Add a talk to the Hub's Approved slide decks, from the terminal.

  python3 scripts/add_deck.py "2026-12 Green Generation, ICRI 2026.pptx" \\
      --speaker "Director-General" --event "ICRI 2026, Rome" --topic Sustainability --classification Unrestricted

  python3 scripts/add_deck.py "2026-12 Green Generation, ICRI 2026.pptx" --details-only --audience "Policy makers"

  python3 scripts/add_deck.py "2026-12 Green Generation, ICRI 2026.pptx" --details-only --tags "International, Timeline"

- Name the deck "YYYY-MM Title.pptx": the month shows on its card. A picture beside it with the same name (.jpg or
  .png) goes up too, as its cover.
- The details go in the attachment's comment, the way the Hub reads them ("Speaker: … · Event: … · Topic: …"), and
  the deck gets the approved label. Also --audience and --made-by.
- Confluence takes files up to 100 MB. A bigger deck is refused here, before anything is sent.
- Adding a deck with the same name again uploads a new version, with the details given this time.
- --details-only changes the details of a deck already on the page, without sending it again. Details you give
  replace those fields; the rest stay. It also mends details that arrived garbled ("Â·" for "·").
- The details are written as JSON, which keeps "·" and accented names intact.
- --tags adds keywords, comma-separated, as Confluence labels on the deck: "Science, Technology, International,
  Timeline". The Hub shows them on the deck's card and as filters. Keep to a short shared list so filters stay useful.
  Tags are only ever added here; to take one off, remove the label in Confluence (the deck's Attachments, Labels).

It asks for your Confluence token, which never shows. To use the clipboard instead, copy the token and put
CONFLUENCE_TOKEN="$(pbpaste)" in front of the command, then clear the clipboard with: pbcopy < /dev/null
"""
import argparse, json, os, re, sys, uuid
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


FIELDS = ['Speaker', 'Event', 'Topic', 'Audience', 'Made by', 'Classification']


def mend(text):
    """Undo UTF-8 read as Latin-1 ("Â·" for "·", "Ã¶" for "ö"), which a multipart upload's comment can suffer."""
    text = str(text or '')
    if not re.search('[ÂÃ]', text): return text
    try: return text.encode('latin-1').decode('utf-8')
    except (UnicodeEncodeError, UnicodeDecodeError): return text


def parse(comment):
    """{field: value} from "Speaker: … · Event: …", in order, keeping fields this tool doesn't know."""
    out = {}
    for part in re.split(r'\n|\s+[·|]\s+|\s*;\s*', mend(comment)):
        m = re.match(r'^\s*([A-Za-z][A-Za-z ]*?)\s*:\s*(.+?)\s*$', part)
        if m: out[next((f for f in FIELDS if f.lower() == m[1].lower()), m[1])] = m[2]
    return out


HUB_LABELS = {'approved', 'superseded', 'archived', 'draft', 'cover', 'example'}


def tag_labels(tags):
    """Confluence labels for "Science, Big lift": lower case, no spaces ("science", "big-lift"), none of the Hub's own."""
    out = []
    for t in str(tags or '').split(','):
        label = re.sub(r'-{2,}', '-', re.sub(r'[^a-z0-9-]', '', re.sub(r'[\s_]+', '-', t.strip().lower()))).strip('-')
        if label and label not in HUB_LABELS and label not in out: out.append(label)
    return out


def details(args, keep=None):
    """The comment: the details given, over any kept from before, in the usual order."""
    given = {'Speaker': args.speaker, 'Event': args.event, 'Topic': args.topic, 'Audience': args.audience,
             'Made by': args.made_by, 'Classification': args.classification}
    merged = dict(keep or {})
    merged.update({k: ' '.join(v.split()) for k, v in given.items() if v and v.strip()})
    order = FIELDS + [k for k in merged if k not in FIELDS]
    return ' · '.join(f'{k}: {merged[k]}' for k in order if merged.get(k))


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('deck'); ap.add_argument('--speaker'); ap.add_argument('--event'); ap.add_argument('--topic')
    ap.add_argument('--audience'); ap.add_argument('--made-by'); ap.add_argument('--classification')
    ap.add_argument('--details-only', action='store_true', help='change the details of a deck already on the page, without sending it')
    ap.add_argument('--tags', help='keywords for the Hub\'s filter, comma-separated, for example "Science, Technology, Timeline"')
    args = ap.parse_args(argv)
    deck = Path(args.deck).expanduser()
    if not args.details_only:
        if not deck.is_file(): sys.exit(f'No file at {deck}.')
        if deck.stat().st_size > LIMIT:
            sys.exit(f'{deck.name} is {deck.stat().st_size / 1e6:.0f} MB, over Confluence\'s 100 MB limit. Make a lighter copy first.')
    cover = next((deck.with_suffix(s) for s in ('.jpg', '.jpeg', '.png') if deck.with_suffix(s).is_file()), None)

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
        body = b''.join(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\nContent-Type: text/plain; charset=UTF-8\r\n\r\n{v}\r\n'.encode() for k, v in fields)
        body += (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{path.name}"\r\n'
                 f'Content-Type: application/octet-stream\r\n\r\n').encode() + path.read_bytes() + f'\r\n--{boundary}--\r\n'.encode()
        url = f'{base}/rest/api/content/{page}/child/attachment' + (f"/{existing[path.name]['id']}/data" if path.name in existing else '')
        reply = json.loads(http('POST', url, {**head, 'Content-Type': f'multipart/form-data; boundary={boundary}'}, body)[1])
        return (reply.get('results') or [reply])[0]['id']

    def comment_of(att_id):
        a = get(f'/rest/api/content/{att_id}?expand=version,metadata')
        return a, (a.get('extensions') or {}).get('comment') or (a.get('metadata') or {}).get('comment') or ''

    def write_comment(att_id, text):
        """Set the attachment's comment as JSON (ASCII-escaped, so "·" and accents arrive intact). Confluence wants
        the next version number; if it asks for the current one instead, that is sent."""
        a, now = comment_of(att_id)
        if now == text: return True
        current = int((a.get('version') or {}).get('number') or 1)
        for number in (current + 1, current):
            body = {'id': att_id, 'type': 'attachment', 'title': a.get('title'), 'version': {'number': number},
                    'metadata': {'comment': text}}
            try:
                http('PUT', f'{base}/rest/api/content/{page}/child/attachment/{att_id}', {**head, 'Content-Type': 'application/json'}, json.dumps(body).encode())
                break
            except HTTPError as e:
                if e.code not in (400, 409) or number == current: raise
        return comment_of(att_id)[1] == text

    tags = tag_labels(args.tags)

    def label(att_id):
        """The approved label, which puts the deck on the Hub, and any tags."""
        http('POST', f'{base}/rest/api/content/{att_id}/label', {**head, 'Content-Type': 'application/json'},
             json.dumps([{'prefix': 'global', 'name': n} for n in ['approved'] + tags]).encode())

    if args.details_only:
        att = existing.get(deck.name)
        if not att: sys.exit(f'No deck called {deck.name} on Approved slide decks. Check the name, including the month.')
        before = (att.get('extensions') or {}).get('comment') or (att.get('metadata') or {}).get('comment') or ''
        comment = details(args, keep=parse(before))
        if not comment and not tags: sys.exit('Nothing to write. Give a detail or tags, for example --topic Sustainability or --tags "Science, Timeline".')
        try:
            ok = write_comment(att['id'], comment) if comment else True
            label(att['id'])
        except HTTPError as e:
            sys.exit(f'Confluence said no ({e.code}: {reason(e)}). The details are as they were.')
        if comment: print(f'{deck.name}: details now read: {comment}' if ok else
                          f'Confluence took the change but shows the details differently. Check the deck\'s card on the Hub.')
        if tags: print(f'{deck.name}: tagged ' + ', '.join(tags) + '.')
        return

    comment = details(args)
    try:
        att = send(deck, comment)
        # The details went up with the deck. Writing them again as JSON only mends an encoding slip, so if Confluence
        # refuses that, the deck still gets its label and cover.
        try:
            ok = not comment or write_comment(att, comment)
        except HTTPError:
            ok = False
        if not ok:
            print('The details may not show as written. Run this again with --details-only to set them.')
        label(att)
        print(f'Added {deck.name} to Approved slide decks, labelled approved' + (f', with: {comment}' if comment else '') + '.')
        if tags: print('Tagged ' + ', '.join(tags) + '.')
        if cover:
            send(cover); print(f'Added its cover, {cover.name}.')
        else:
            print('No cover picture beside it, so the card shows a title slide in the topic\'s colour.')
    except HTTPError as e:
        sys.exit(f'Confluence said no ({e.code}: {reason(e)}).')


if __name__ == '__main__':
    main(sys.argv[1:])
