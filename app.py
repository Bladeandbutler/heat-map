import os, secrets, threading, time, csv, io, logging
from flask import Flask, request, jsonify, render_template, Response, abort
import engine, shopify
app=Flask(__name__); app.config['MAX_CONTENT_LENGTH']=40*1024*1024
lock=threading.Lock(); state={'status':'Not synced'}
@app.before_request
def auth():
    if request.path=='/health':return
    password=os.getenv('APP_PASSWORD',''); api=os.getenv('API_TOKEN',''); a=request.authorization
    if password and a and a.type=='basic' and secrets.compare_digest(a.username or '','admin') and secrets.compare_digest(a.password or '',password):return
    if request.path in ('/api/analysis','/mcp') and api and secrets.compare_digest(request.headers.get('Authorization',''),'Bearer '+api):return
    return Response('Authentication required',401,{'WWW-Authenticate':'Basic realm="Blade & Butler"'})
@app.after_request
def headers(r):
    r.headers['Cache-Control']='no-store';r.headers['X-Content-Type-Options']='nosniff';r.headers['X-Frame-Options']='DENY';return r
@app.get('/health')
def health():return 'OK'
@app.get('/')
def home():return render_template('index.html',shop=os.getenv('SHOPIFY_SHOP',''))
@app.get('/api/analysis')
def analysis():
    try:
        d=engine.analyse(request.args);return jsonify(d)
    except ValueError as e:return jsonify(error=str(e)),400
@app.get('/api/order-details/<order_id>')
def order_details(order_id):
    # The existing before_request hook permits only the administrator here.
    # Bearer analytics/MCP credentials cannot access this endpoint.
    with engine.db() as c:
        row=c.execute('SELECT id, reference FROM orders WHERE id=?',(order_id,)).fetchone()
    if row is None:
        return jsonify(status='unavailable'),404
    if not order_id.isascii() or not order_id.isdecimal():
        return jsonify(status='unavailable')
    try:
        detail=shopify.order_details(order_id)
        # Historical CSV ids may not be genuine Shopify ids. Avoid displaying
        # another customer's address if the Shopify reference does not match.
        if (detail.get('reference') or detail.get('name') or detail.get('address')) and str(detail.get('reference') or '').strip().lstrip('#') != str(row['reference']).strip().lstrip('#'):
            return jsonify(status='unavailable')
        return jsonify(detail)
    except Exception:
        # Do not leak customer information, API tokens or Shopify response bodies.
        return jsonify(status='error'),502

@app.get('/api/status')
def status():return jsonify(state)
def run_sync():
    if not lock.acquire(False):return
    try:state.update(status='Synchronising');state.update(status='Complete',result=shopify.sync(),last_sync=time.strftime('%Y-%m-%d %H:%M UTC',time.gmtime()))
    except Exception:logging.exception('Sync failed');state.update(status='Failed — see Railway logs')
    finally:lock.release()
@app.post('/sync')
def sync():
    if request.headers.get('X-BB-Action')!='1':abort(403)
    threading.Thread(target=run_sync,daemon=True).start();return jsonify(started=True)
@app.post('/import')
def upload():
    if request.headers.get('X-BB-Action')!='1':abort(403)
    if not lock.acquire(False):return jsonify(error='Sync or import running'),409
    try:
        rows=csv.DictReader(io.StringIO(request.files['file'].read().decode('utf-8-sig'))); count=0; errors=[]; skipped=0
        for i,r in enumerate(rows,2):
            try:
                if engine.put(r):count+=1
                else:skipped+=1
            except Exception:errors.append(i)
        return jsonify(imported=count,unmapped_or_excluded=skipped,error_lines=errors)
    finally:lock.release()
@app.get('/export')
def export():
    d=engine.analyse(request.args); s=io.StringIO(); fields=['id','reference','date','town','county','district','value','status','type','distance']; w=csv.DictWriter(s,fields,extrasaction='ignore');w.writeheader()
    for r in d['rows']:w.writerow({k:("'"+v if isinstance(v,str) and v.startswith(('=','+','-','@','\t','\r')) else v) for k,v in r.items()})
    return Response(s.getvalue(),mimetype='text/csv',headers={'Content-Disposition':'attachment; filename=orders.csv'})
@app.post('/mcp')
def mcp():
    # Stateless JSON-RPC MCP read-only endpoint; no mutation tools.
    j=request.get_json(); method=j.get('method'); id=j.get('id'); p=j.get('params') or {}
    if id is None:return '',202
    if method=='initialize':result={'protocolVersion':'2025-03-26','capabilities':{'tools':{}},'serverInfo':{'name':'Blade & Butler Order Map','version':'1.0'}}
    elif method=='ping':result={}
    elif method=='tools/list':result={'tools':[{'name':'analyse_order_map','description':'Read order totals, area rankings and first/repeat orders; optional date, area and postcode radius filters. No customer contact details.','inputSchema':{'type':'object','properties':{**{k:{'type':'string'} for k in ['from','to','county','town','district','postcode','group','type','pending']},'miles':{'type':'number'},'include_orders':{'type':'boolean'},'offset':{'type':'integer'},'limit':{'type':'integer'}}}}]}
    elif method=='tools/call' and p.get('name')=='analyse_order_map':
        import json
        try:
            f=p.get('arguments',{}); d=engine.analyse(f); rows=d.pop('rows'); offset=max(0,int(f.get('offset',0)));limit=min(100,max(1,int(f.get('limit',20))))
            if f.get('include_orders'):d['rows']=[{k:v for k,v in r.items() if k not in ('lat','lon')} for r in rows[offset:offset+limit]]
            d.pop('centre',None);result={'content':[{'type':'text','text':json.dumps(d)}]}
        except Exception:result={'isError':True,'content':[{'type':'text','text':'Invalid filters or data unavailable'}]}
    else:return jsonify(jsonrpc='2.0',id=id,error={'code':-32601,'message':'Method not found'})
    return jsonify(jsonrpc='2.0',id=id,result=result)
def scheduler():
    while True:
        run_sync();time.sleep(600)
if os.getenv('ENABLE_SYNC','false').lower()=='true':threading.Thread(target=scheduler,daemon=True).start()
