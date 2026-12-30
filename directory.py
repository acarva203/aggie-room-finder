"""Build linked HTML and Markdown directories from the same catalog as the app."""
import json
import re
from collections import defaultdict
from html import escape
from pathlib import Path
from urllib.parse import quote

PUBLIC = Path(__file__).parent / 'public'
ROOT = 'https://aggie-room-finder.vercel.app/'
SITE_NAME = 'Aggie Room Finder'
SOURCE = 'https://registrar.ucdavis.edu/faculty-staff/classroom/ga'


def build():
    rooms = json.loads((PUBLIC / 'rooms.json').read_text())
    groups = defaultdict(list)
    for room in rooms:
        groups[room['building']].append(room)
    title = f'UC Davis Classroom Directory by Building | {SITE_NAME}'
    intro = (f'Browse {len(rooms)} UC Davis classrooms in {len(groups)} buildings '
             'by room number, capacity and seating type.')
    links, sections = [], []
    md = ['# UC Davis classroom directory', '', intro,
          f'Room details come from the [Registrar]({SOURCE}). '
          f'[Check availability with {SITE_NAME}]({ROOT}) for a specific date and time. '
          'This directory does not show current vacancies.', '']
    for name, entries in sorted(groups.items()):
        slug = re.sub('[^a-z0-9]+', '-', name.lower()).strip('-')
        label = 'Teaching and Learning Complex (TLC)' if name == 'TLC' else name
        links.append(f'<a href="#{slug}">{escape(label)}</a>')
        md.extend([f'## {label}', '', '| Room | Seats | Seating |', '| --- | ---: | --- |'])
        rows = []
        for r in entries:
            url, number, seats, seat = (r[k] for k in ('url','number','seats','seat'))
            if not url.startswith(SOURCE + '/'):
                raise ValueError(url)
            photo_cell = '<td>—</td>'
            if r.get('photos'):
                sources = escape(json.dumps(r['photos']))
                room_label = escape(f'{name} {number}')
                photo_cell = f'<td data-room="{room_label}" data-photos="{sources}">—</td>'
            rows.append(f'<tr><th scope="row"><a href="{escape(url)}">{escape(number)}</a></th>'
                        f'<td>{int(seats)}</td><td>{escape(seat)}</td>{photo_cell}</tr>')
            md.append(f'| [{number}]({url}) | {seats} | {seat} |')
        md.append('')
        action = (f'<a href="/#building={quote(name)}">Check availability in {escape(name)}</a>'
                  if entries[0]['code'] else f'Schedule unavailable in {SITE_NAME}.')
        sections.extend([f'<section id="{slug}"><h2>{escape(label)}</h2>',
                         f'<p>{action} · <a href="#buildings">All buildings</a></p>',
                         f'<table aria-label="{escape(label)} classrooms"><thead><tr>'
                         '<th>Room</th><th>Seats</th><th>Seating</th><th>Photos</th></tr></thead><tbody>',
                         *rows, '</tbody></table></section>'])
    schema = {'@context':'https://schema.org','@type':'CollectionPage','name':title,
              'url':ROOT+'classrooms.html','description':intro,'isBasedOn':SOURCE,
              'isPartOf':{'@type':'WebSite','name':SITE_NAME,'url':ROOT}}
    html = f'''<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<meta name="description" content="{intro} See room details and check schedules.">
<link rel="canonical" href="{ROOT}classrooms.html">
<link rel="alternate" type="text/markdown" href="/classrooms.md">
<link rel="icon" href="/icon.svg" type="image/svg+xml">
<script defer src="/photos.js"></script>
<script src="/theme.js"></script>
<link rel="stylesheet" href="/style.css">
<script type="application/ld+json">{json.dumps(schema)}</script>
</head><body>
<main class="wrap directory">
<a href="/">← {SITE_NAME}</a>
<h1>UC Davis classroom directory</h1>
<p>{intro} Select a room number for details from the <a href="{SOURCE}">Registrar</a>.
These listings show classroom features. <a href="/">Check the schedule</a> for availability.</p>
<h2 id="buildings">Buildings</h2>
<div class="jump">{''.join(links)}</div>
{chr(10).join(sections)}
</main></body></html>
'''
    return {'classrooms.html':html, 'classrooms.md':'\n'.join(md)}


if __name__ == '__main__':
    for filename, contents in build().items():
        (PUBLIC / filename).write_text(contents)
