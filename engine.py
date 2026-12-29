import sqlite3, os, math, re, hashlib, hmac, csv, io, datetime, requests
DB=os.getenv('DATABASE_PATH','orders.sqlite3')
def db():
    c=sqlite3.connect(DB,timeout=60); c.row_factory=sqlite3.Row
    c.execute('CREATE TABLE IF NOT EXISTS orders (id TEXT PRIMARY KEY, reference TEXT, date TEXT, customer TEXT, town TEXT, county TEXT, district TEXT, lat REAL, lon REAL, pennies INTEGER, status TEXT)')
    c.execute('CREATE TABLE IF NOT EXISTS geo (postcode TEXT PRIMARY KEY, payload TEXT)'); return c

def geocode(postcode):
    import json
    p=re.sub(r'\s','',postcode or '').upper()
    if not p:return None
    with db() as c:
        row=c.execute('SELECT payload FROM geo WHERE postcode=?',(p,)).fetchone()
        if row:return json.loads(row[0])
    r=requests.get('https://api.postcodes.io/postcodes/'+p,timeout=20)
    if r.status_code==404:return None
    r.raise_for_status(); g=r.json()['result']
    if g:
        with db() as c:c.execute('INSERT OR REPLACE INTO geo VALUES (?,?)',(p,json.dumps(g)))
    return g

def distance(a,b,c,d):
    x,y=math.radians(c-a),math.radians(d-b); z=math.sin(x/2)**2+math.cos(math.radians(a))*math.cos(math.radians(c))*math.sin(y/2)**2
    return 3958.76*2*math.asin(min(1,math.sqrt(z)))

def put(o):
    from decimal import Decimal, ROUND_HALF_UP
    p=o.get('postcode',''); g=geocode(p) if not (o.get('lat') and o.get('lon')) else None
    if g and (g.get('country')=='Northern Ireland' or g.get('admin_district') in ['Shetland Islands','Na h-Eileanan Siar','Isles of Scilly']):return False
    if re.match(r'^(BT|IM|ZE|HS)\d',p.upper().strip()) or p.upper().replace(' ','').startswith('TR21') or p.upper().replace(' ','').startswith(('TR22','TR23','TR24','TR25')):return False
    if not g and not (o.get('lat') and o.get('lon')):return False
    lat=float(o.get('lat') or g['latitude']); lon=float(o.get('lon') or g['longitude'])
    county=o.get('county') or (g.get('admin_county') or g.get('admin_district') if g else '')
    district=o.get('district') or (g.get('outcode') if g else p.strip().upper().split(' ')[0])
    customer=hmac.new(os.environ['CUSTOMER_HASH_KEY'].encode(),o.get('email','').strip().lower().encode(),hashlib.sha256).hexdigest() if o.get('email','').strip() else ''
    date=str(o['date'])[:10]; datetime.date.fromisoformat(date)
    pennies=int((Decimal(str(o['value']))*100).quantize(Decimal('1'),rounding=ROUND_HALF_UP))
    with db() as c:c.execute('INSERT OR REPLACE INTO orders VALUES (?,?,?,?,?,?,?,?,?,?,?)',(str(o['id']),o.get('reference',str(o['id'])),date,customer,o.get('town',''),county or 'Unknown',district or '',lat,lon,pennies,o.get('status','paid').lower()))
    return True

def analyse(f):
    with db() as c: allrows=[dict(r) for r in c.execute('SELECT * FROM orders ORDER BY date,id')]
    first={}
    for r in allrows:
        if r['customer']:first.setdefault(r['customer'],r['id'])
    rows=[]; centre=geocode(f['postcode']) if f.get('postcode') else None
    if f.get('postcode') and not centre:raise ValueError('Postcode not found')
    for r in allrows:
        if f.get('from') and r['date']<f['from'] or f.get('to') and r['date']>f['to']:continue
        if str(f.get('pending','true')).lower()=='false' and r['status']=='pending':continue
        if any(f.get(k) and r[k].casefold()!=str(f[k]).casefold() for k in ('county','town','district')):continue
        if centre:
            r['distance']=round(distance(centre['latitude'],centre['longitude'],r['lat'],r['lon']),3)
            if r['distance']>float(f.get('miles') or 5):continue
        r['type']='unknown' if not r['customer'] else 'first' if first[r['customer']]==r['id'] else 'repeat'
        if f.get('type') and r['type']!=f['type']:continue
        r.pop('customer'); r['value']=r.pop('pennies')/100; rows.append(r)
    group=f.get('group','county'); groups={}
    for r in rows:
        key=r['date'][:4] if group=='year' else r['date'][:7] if group=='month' else r.get(group,'All') or 'Unknown'
        a=groups.setdefault(key,{'area':key,'orders':0,'sales':0,'first':0,'repeat':0,'unknown':0});a['orders']+=1;a['sales']+=round(r['value']*100);a[r['type']]+=1
    for a in groups.values():a['sales']/=100;a['average']=round(a['sales']/a['orders'],2)
    ranked=sorted(groups.values(),key=lambda a:a['orders'],reverse=True)
    return {'orders':len(rows),'sales':round(sum(r['value'] for r in rows),2),'areas':ranked,'rows':rows,'centre':[centre['longitude'],centre['latitude']] if centre else None}
