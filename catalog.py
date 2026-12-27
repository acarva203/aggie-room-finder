"""Refresh directory from UC Davis. Requires beautifulsoup4 only for this step."""
import json, subprocess
from bs4 import BeautifulSoup
from urllib.parse import urljoin
url='https://registrar.ucdavis.edu/faculty-staff/classroom/ga'
s=BeautifulSoup(subprocess.check_output(['curl','-fsSL',url]),'html.parser')
codes=dict(zip('Bainer California Chemistry Everson Giedt Grove Hart Heitman Hickey Hoagland Hunt Hutchison Kerr Khaira Kleiber Medsci Olson Physics Robbins Rock Roessler Social Storer TLC Veihmeyer Walker Wellman Wickson Young'.split(),
'BAINER CALIFO CHEMIS EVERSO GIEDT SURG3 HART HEITM HICKEY HOAGLA HUNT HUTCHI KERR KHAIRA KLEIBE MEDSCC OLSON PHYSIC ROBBIN ROCK ROESSL SOCSCI STORER TLC VEIHME WALKER WELLMA WICKSO YOUNG'.split()))
rooms=[]
for tr in s.select('tr'):
    cells=tr.select('td')
    if len(cells)<3 or not cells[0].a: continue
    name,num=cells[0].get_text(strip=True).rsplit(' ',1)
    desc=cells[2].text.lower()
    seat=next((x for x in ['Movable','Fixed'] if x.lower()+' seating' in desc),'Unlisted')
    rooms.append(dict(building=name,number=num,seats=int(cells[1].text),seat=seat,
        code=codes.get(name.split()[0]),url=urljoin(url,cells[0].a['href'])))
assert len(rooms)>100
with open('public/rooms.json') as previous:
    photos = {r['url']: r['photos'] for r in json.load(previous) if r.get('photos')}
for room in rooms:
    if room['url'] in photos:
        room['photos'] = photos[room['url']]
json.dump(rooms,open('public/rooms.json','w'),indent=1)
