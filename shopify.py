import os,requests,engine

def connection():
    shop=os.environ['SHOPIFY_SHOP']; assert shop.endswith('.myshopify.com') and '/' not in shop
    token=os.getenv('SHOPIFY_ACCESS_TOKEN')
    if not token:
        r=requests.post(f'https://{shop}/admin/oauth/access_token',data={'grant_type':'client_credentials','client_id':os.environ['SHOPIFY_CLIENT_ID'],'client_secret':os.environ['SHOPIFY_CLIENT_SECRET']},timeout=30);r.raise_for_status();token=r.json()['access_token']
    return shop,token

def order_details(order_id):
    # Customer data is fetched only for an individual, explicitly selected order.
    shop,token=connection()
    query='''query($id:ID!){
        order(id:$id){
            name
            shippingAddress{name address1 address2 city province zip country}
            billingAddress{name address1 address2 city province zip country}
        }
    }'''
    r=requests.post(f'https://{shop}/admin/api/{os.getenv("SHOPIFY_API_VERSION","2026-10")}/graphql.json',
        headers={'X-Shopify-Access-Token':token},
        json={'query':query,'variables':{'id':'gid://shopify/Order/'+str(order_id)}},timeout=30)
    r.raise_for_status()
    j=r.json()
    order=(j.get('data') or {}).get('order')
    if not order:
        return {'status':'restricted' if j.get('errors') else 'unavailable'}
    shipping=order.get('shippingAddress') or {}
    billing=order.get('billingAddress') or {}
    fields=('address1','address2','city','province','zip','country')
    address=shipping if any(shipping.get(k) for k in fields) else billing
    return {'status':'restricted' if j.get('errors') else 'ok',
            'reference':order.get('name') or '',
            'name':address.get('name') or shipping.get('name') or billing.get('name') or '',
            'address_type':'Delivery address' if address is shipping else 'Billing address',
            'address':[address[k] for k in fields if address.get(k)]}

def sync():
    shop,token=connection()
    cursor=None; count=0; skipped=0
    query='''query($cursor:String){orders(first:100,after:$cursor,sortKey:UPDATED_AT){pageInfo{hasNextPage endCursor} nodes{id name processedAt cancelledAt displayFinancialStatus email currentTotalPriceSet{shopMoney{amount currencyCode}} shippingAddress{zip city countryCodeV2} billingAddress{zip city countryCodeV2}}}}'''
    while True:
        r=requests.post(f'https://{shop}/admin/api/{os.getenv("SHOPIFY_API_VERSION","2026-10")}/graphql.json',headers={'X-Shopify-Access-Token':token},json={'query':query,'variables':{'cursor':cursor}},timeout=60);r.raise_for_status(); j=r.json()
        if j.get('errors'):raise RuntimeError(str(j['errors']))
        data=j['data']['orders']
        for o in data['nodes']:
            id=o['id'].split('/')[-1]; status=o['displayFinancialStatus'].lower(); a=o['shippingAddress'] or o['billingAddress'] or {}; money=o['currentTotalPriceSet']['shopMoney']
            if o['cancelledAt'] or status in ('voided','refunded'):
                with engine.db() as c:c.execute('DELETE FROM orders WHERE id=?',(id,))
                continue
            if a.get('countryCodeV2')!='GB' or money['currencyCode']!='GBP':skipped+=1;continue
            with engine.db() as c: old=c.execute('SELECT date FROM orders WHERE id=?',(id,)).fetchone()
            count+=bool(engine.put(dict(id=id,reference=o['name'],date=old['date'] if old else o['processedAt'],email=o.get('email') or '',postcode=a.get('zip') or '',town=a.get('city') or '',value=money['amount'],status=status)))
        if not data['pageInfo']['hasNextPage']:break
        cursor=data['pageInfo']['endCursor']
    return {'imported':count,'skipped_country_currency':skipped}
