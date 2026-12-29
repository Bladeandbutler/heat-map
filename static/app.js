const $=id=>document.getElementById(id), money=n=>new Intl.NumberFormat('en-GB',{style:'currency',currency:'GBP',maximumFractionDigits:2}).format(n), esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));let data={rows:[],areas:[]},page=0,all=false,sort='orders',mode='density',map;
function filters(){let p=new URLSearchParams();for(let k of ['from','to','type','group','miles'])if($(k).value)p.set(k,$(k).value);if($('search').value.trim())p.set($('kind').value,$('search').value.trim());p.set('pending',$('pending').checked);return p}
// Date preset: an empty From/To pair means an unrestricted order history.
const fromDate = $('from'), toDate = $('to');
const allTimeButton = document.createElement('button');
allTimeButton.id = 'all-time';
allTimeButton.type = 'button';
allTimeButton.textContent = 'All time';
allTimeButton.title = 'Show all available order dates';
fromDate.closest('label').before(allTimeButton);

function updateDatePreset() {
    const selected = !fromDate.value && !toDate.value;
    allTimeButton.classList.toggle('active', selected);
    allTimeButton.setAttribute('aria-pressed', String(selected));
}

function clearDateRange() {
    fromDate.value = '';
    toDate.value = '';
    updateDatePreset();
}

// Start unrestricted every time the dashboard loads.
for (const field of [fromDate, toDate]) {
    field.autocomplete = 'off';
    field.addEventListener('input', updateDatePreset);
    field.addEventListener('change', updateDatePreset);
}
clearDateRange();
allTimeButton.onclick = () => {
    clearDateRange();
    load();
};

async function get(p){let r=await fetch('/api/analysis?'+p),j=await r.json();if(!r.ok)throw Error(j.error||'Request failed');return j}
function feature(r){return {type:'Feature',geometry:{type:'Point',coordinates:[r.lon,r.lat]},properties:{reference:r.reference,county:r.county,value:r.value}}}
// Pick nearby orders by screen distance rather than relying on the heatmap
// layer's hit testing. Both Density and Orders views are therefore clickable.
let orderPopup;
function closeOrderPopup(){
    if(orderPopup){const popup=orderPopup;orderPopup=null;popup.remove()}
}
function showOrderPopup(e){
    const candidates=[];
    for(const r of data.rows){
        if(r.lon==null||r.lat==null)continue;
        const point=map.project([r.lon,r.lat]);
        const distance=Math.hypot(point.x-e.point.x,point.y-e.point.y);
        if(distance<=10)candidates.push({r,distance});
    }
    candidates.sort((a,b)=>a.distance-b.distance);
    closeOrderPopup();
    if(!candidates.length)return;
    const panel=document.createElement('div');
    panel.style.cssText='color:#172533;min-width:200px;max-width:280px;font-size:13px;line-height:1.5;overflow-wrap:anywhere;padding:4px 8px;';
    const heading=document.createElement('strong');
    heading.textContent=candidates.length===1?'Order details':candidates.length+' nearby orders';
    heading.style.cssText='display:block;font-size:15px;margin-bottom:6px';
    panel.appendChild(heading);
    const select=document.createElement('select');
    if(candidates.length>1){
        select.style.cssText='width:100%;margin-bottom:8px;background:#fff;color:#172533;border:1px solid #9daab8;border-radius:5px;padding:5px;';
        select.setAttribute('aria-label','Choose a nearby order');
        candidates.forEach(({r},i)=>{
            const option=document.createElement('option');
            option.value=String(i);
            option.textContent=r.reference+' · '+r.date;
            select.appendChild(option);
        });
        panel.appendChild(select);
    }
    const details=document.createElement('div');
    panel.appendChild(details);
    let requestVersion=0;
    const popup=new maplibregl.Popup({closeButton:true,closeOnClick:false,maxWidth:'320px'})
        .setLngLat([candidates[0].r.lon,candidates[0].r.lat]).setDOMContent(panel).addTo(map);
    orderPopup=popup;
    popup.on('close',()=>{if(orderPopup===popup)orderPopup=null;requestVersion++});
    function line(parent,label,value){
        const element=document.createElement('div');
        element.textContent=label?label+': '+value:value;
        parent.appendChild(element);
    }
    async function display(r){
        const current=++requestVersion;
        details.textContent='';
        line(details,'Order',r.reference);
        line(details,'Date',r.date);
        line(details,'Total',money(r.value));
        line(details,'Location',[r.town,r.county,r.district].filter(Boolean).join(', '));
        const privateDetails=document.createElement('div');
        privateDetails.style.cssText='border-top:1px solid #d5dce3;margin-top:8px;padding-top:8px;';
        privateDetails.textContent='Loading customer details…';
        details.appendChild(privateDetails);
        if(SHOP&&/^\d+$/.test(String(r.id))){
            const link=document.createElement('a');
            link.href='https://'+SHOP+'/admin/orders/'+r.id;
            link.target='_blank';link.rel='noopener noreferrer';
            link.textContent='Open order in Shopify ↗';
            link.style.cssText='display:block;margin-top:8px;color:#06707b;text-decoration:underline;';
            details.appendChild(link);
        }
        try{
            const response=await fetch('/api/order-details/'+encodeURIComponent(r.id),{cache:'no-store'});
            const result=await response.json();
            if(orderPopup!==popup||current!==requestVersion)return;
            privateDetails.textContent='';
            if(result.name)line(privateDetails,'Name',result.name);
            if(Array.isArray(result.address)&&result.address.length){
                const addressLabel=document.createElement('strong');
                addressLabel.textContent=result.address_type||'Address';
                privateDetails.appendChild(addressLabel);
                for(const part of result.address)line(privateDetails,'',part);
            }
            if(result.status==='restricted')line(privateDetails,'','Shopify has restricted some customer details.');
            if(!result.name&&!(result.address||[]).length){
                line(privateDetails,'',result.status==='error'||!response.ok&&response.status!==404?'Could not retrieve customer details. Try again shortly.':'Full customer details are not available for this order.');
            }
        }catch{
            if(orderPopup===popup&&current===requestVersion)privateDetails.textContent='Could not retrieve customer details. Try again shortly.';
        }
    }
    select.onchange=()=>{const r=candidates[Number(select.value)]?.r;if(r){popup.setLngLat([r.lon,r.lat]);display(r)}};
    display(candidates[0].r);
}
function drawMap(){if(!map||!map.getSource('orders'))return;map.getSource('orders').setData({type:'FeatureCollection',features:data.rows.map(feature)});if(data.centre){map.flyTo({center:data.centre,zoom:9});let radius=Number($('miles').value),[lon,lat]=data.centre,coords=[];for(let i=0;i<=90;i++){let a=i/90*Math.PI*2;coords.push([lon+radius/69.09/Math.cos(lat*Math.PI/180)*Math.cos(a),lat+radius/69.09*Math.sin(a)])}map.getSource('radius').setData({type:'Feature',geometry:{type:'Polygon',coordinates:[coords]}})}else map.getSource('radius').setData({type:'FeatureCollection',features:[]})}
try{map=new maplibregl.Map({container:'map',style:'https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json',center:[-3.5,54.5],zoom:5});map.addControl(new maplibregl.NavigationControl(),'bottom-right');map.addControl(new maplibregl.FullscreenControl(),'bottom-right');map.on('load',()=>{map.addSource('orders',{type:'geojson',data:{type:'FeatureCollection',features:[]}});map.addSource('radius',{type:'geojson',data:{type:'FeatureCollection',features:[]}});map.addLayer({id:'radius',type:'line',source:'radius',paint:{'line-color':'#8bf0db','line-width':2}});map.addLayer({id:'density',type:'heatmap',source:'orders',layout:{visibility:mode==='density'?'visible':'none'},paint:{'heatmap-radius':['interpolate',['linear'],['zoom'],4,2.25,10,6],'heatmap-intensity':1.2,'heatmap-color':['interpolate',['linear'],['heatmap-density'],0,'rgba(0,0,0,0)',0.15,'#388aff',0.35,'#00d8c8',0.55,'#e8ff58',0.75,'#ff9928',1,'#ff4030']}});map.addLayer({id:'dots',type:'circle',source:'orders',layout:{visibility:mode==='dots'?'visible':'none'},paint:{'circle-radius':3,'circle-color':'#61d9ff','circle-opacity':0.75}});map.on('click',showOrderPopup);drawMap()})}catch(e){$('notice').textContent='Map library unavailable; rankings remain usable.'}
function rank(){let a=[...data.areas].sort((a,b)=>b[sort]-a[sort]),max=a[0]?.[sort]||1;$('ranktitle').textContent=all?'All areas':'Top 20 areas';$('rank').innerHTML=a.slice(0,all?a.length:20).map((r,i)=>`<tr data-i="${i}"><td>${i+1}</td><td>${esc(r.area)}</td><td><i class="bar" style="width:${Math.max(2,70*r[sort]/max)}px"></i></td><td>${r.orders.toLocaleString('en-GB')}</td><td>${money(r.sales)}</td></tr>`).join('');$('rank').querySelectorAll('tr').forEach(t=>t.onclick=()=>{let r=a[+t.dataset.i],g=$('group').value;if(['county','town','district'].includes(g)){$('kind').value=g;$('search').value=r.area;load()}else if(g==='year'){$('from').value=r.area+'-01-01';$('to').value=r.area+'-12-31';load()}})}
function orders(){let rows=data.rows.slice(page*100,(page+1)*100);$('ordercount').textContent=`(${data.rows.length.toLocaleString('en-GB')})`; $('orders').innerHTML=rows.map(r=>`<tr><td>${SHOP&&/^\d+$/.test(r.id)?`<a target="_blank" rel="noopener" href="https://${esc(SHOP)}/admin/orders/${r.id}">${esc(r.reference)}</a>`:esc(r.reference)}</td><td>${esc(r.date)}</td><td>${esc(r.town)}</td><td>${esc(r.county)}</td><td>${esc(r.district)}</td><td>${money(r.value)}</td><td>${esc(r.type)}</td><td>${esc(r.distance)}</td></tr>`).join('')}
async function load(){closeOrderPopup();updateDatePreset();try{data=await get(filters());$('total').textContent=data.orders.toLocaleString('en-GB');$('sales').textContent=money(data.sales);$('notice').textContent=data.orders?'':'No matching orders. Import historical data or synchronise Shopify.';page=0;rank();orders();drawMap()}catch(e){$('notice').textContent=e.message}}
$('apply').onclick=load;$('group').onchange=load;$('reset').onclick=()=>{for(let k of ['search','from','to','type'])$(k).value='';$('pending').checked=true;load()};$('all').onclick=()=>{all=!all;rank()};$('sortsales').onclick=()=>{sort='sales';rank()};$('sortorders').onclick=()=>{sort='orders';rank()};$('export').onclick=()=>location.href='/export?'+filters();$('prev').onclick=()=>{page=Math.max(0,page-1);orders()};$('next').onclick=()=>{if((page+1)*100<data.rows.length){page++;orders()}};for(let k of ['density','dots'])$(k).onclick=()=>{mode=k;for(let l of ['density','dots']){$(l).classList.toggle('active',l===k);if(map?.getLayer(l))map.setLayoutProperty(l,'visibility',l===k?'visible':'none')}};document.querySelectorAll('[data-tab]').forEach(b=>b.onclick=()=>{for(let k of ['map','compare','orders'])$(k+'tab').hidden=k!==b.dataset.tab;document.querySelectorAll('[data-tab]').forEach(x=>x.classList.toggle('active',x===b));map?.resize()});$('compare').onclick=async()=>{try{let p=filters();for(let k of ['from','to']){$(k+'2').value?p.set(k,$(k+'2').value):p.delete(k)}let b=await get(p),a=new Map(data.areas.map(r=>[r.area,r])),bb=new Map(b.areas.map(r=>[r.area,r]));$('comparison').innerHTML=[...new Set([...a.keys(),...bb.keys()])].map(k=>{let x=a.get(k)||{orders:0,sales:0,first:0,repeat:0},y=bb.get(k)||{orders:0,sales:0,first:0,repeat:0};return `<tr><td>${esc(k)}</td><td>${x.orders}</td><td>${y.orders}</td><td>${y.orders-x.orders}</td><td>${money(x.sales)}</td><td>${money(y.sales)}</td><td>${x.first} / ${y.first}</td><td>${x.repeat} / ${y.repeat}</td></tr>`}).join('')}catch(e){$('notice').textContent=e.message}};$('sync').onclick=async()=>{await fetch('/sync',{method:'POST',headers:{'X-BB-Action':'1'}});$('notice').textContent='Sync requested; check status.'};$('file').onchange=async()=>{let f=new FormData();f.append('file',$('file').files[0]);$('notice').textContent='Importing…';try{let r=await fetch('/import',{method:'POST',headers:{'X-BB-Action':'1'},body:f});let j=await r.json();await load();$('notice').textContent=JSON.stringify(j)}catch(e){$('notice').textContent=e.message}};let last;async function status(){try{let j=await(await fetch('/api/status')).json();$('status').textContent=j.status;if(last&&j.last_sync!==last)load();last=j.last_sync||last}catch{}}setInterval(status,10000);status();load();
