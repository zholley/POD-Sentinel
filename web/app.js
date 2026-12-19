const $=q=>document.querySelector(q), view=$('section'), modal=$('dialog')
const esc=x=>String(x??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
const pages=['Dashboard','All Issues','Production Overdue','Production Warnings',null,null,'Provider Analytics',null,'Settings','About','Shipping Warnings','Shipping Exceptions']
let D,c,orders=[],page=0,sort=null,dir=-1,offset=0,filtered=[],busy=false
const date=x=>x?new Date(x).toLocaleString(c.format,{timeZone:c.zone}):'—'
const day=x=>new Date(x).toLocaleDateString('sv-SE',{timeZone:c.zone})
const list=(a,key)=>[...new Set(a.map(i=>i[key]).filter(Boolean))]
const button=(act,title)=>'<button data-act="'+act+'">'+esc(title)+'</button>'
const panel=(title,body)=>'<div class="panel"><h2>'+esc(title)+'</h2>'+body+'</div>'
const options=(a,v)=>a.map(x=>'<option '+(x==v?'selected':'')+'>'+esc(x)+'</option>').join('')
const select=(id,a,title,v)=>'<label>'+title+'<select id="'+id+'">'+options(a,v)+'</select></label>'
const input=(id,title,type='text',v='')=>'<label>'+title+'<input id="'+id+'" type="'+type+'" value="'+esc(v)+'"></label>'
const val=id=>$('#'+id).value
async function api(path,p){
 const r=await fetch('/api/'+path,{headers:{'X-Sentinel':'1','Content-Type':'application/json'},method:p?'POST':'GET',body:JSON.stringify(p)})
 const body=await r.json()
 if(!r.ok)throw Error(body.error||'Could not read local data.')
 return body
}
function error(e){$('#message').textContent=e.message||'Local server unavailable.'}
window.onunhandledrejection=e=>error(e.reason)
function statusBar(s){
 busy=!!s.progress
 $('#sync').disabled=busy
 $('#connection').textContent=s.progress||(s.error?'● Check connection':D.connected?'● Token saved':'○ Not connected')
 const stores=c.shops.map(id=>D.shops.find(s=>s.id===id)?.title||id).join(', ')
 $('#storeName').textContent=stores||'No store selected'
 const duration=document.createElement('span')
 duration.textContent=c.history+'-Day'
 $('#windowDays').replaceChildren('Window: ',duration)
 $('#info').textContent='Last successful sync '+date(D.last)+' · Next '+(s.next?date(s.next):busy?'in progress':'unscheduled')+' · '+c.zone
 $('#message').textContent=s.error||D.storageWarning||''
}
const levels=['','Warning','Overdue','Urgent']
function urgencyFirst(a,b){
 const severity=levels.indexOf(b.level)-levels.indexOf(a.level)
 if(severity)return severity
 if(!a.level)return b.created.localeCompare(a.created)
 const age=o=>Math.max(o.days??0,...o.ships.filter(s=>!s.delivered).map(s=>s.age??0))
 return age(b)-age(a)||a.created.localeCompare(b.created)
}
function rowLevel(alerts){
 let rank=0
 for(const [label,action] of Object.entries(alerts)){
  if(!['open','acknowledge'].includes(action))continue
  const severity=label.startsWith('Confirmed')||label.includes('severe')?3:
    /overdue|extended/.test(label)?2:1
  rank=Math.max(rank,severity)
 }
 return levels[rank]
}
function alertsInWindow(o,limit){
 if(o.status==='on-hold')return {}
 // Older running servers may still include age alerts outside the import window.
 const shipment=o.ships.find(s=>!s.delivered&&s.age!=null)
 return Object.fromEntries(Object.entries(o.alerts).filter(([label])=>{
  if(label.startsWith('Inferred ·'))return !(shipment?.age>limit)
  if(/^(Production|Order age) ·/.test(label))return !(o.days>limit)
  return true
 }))
}
function windowOrders(rows,today){
 const start=new Date(today+'T00:00:00Z')
 start.setUTCDate(start.getUTCDate()-c.history)
 const cutoff=start.toISOString().slice(0,10)
 const localDate=new Intl.DateTimeFormat('sv-SE',{timeZone:c.zone})
 return rows.filter(o=>{
  const created=localDate.format(new Date(o.created))
  return created>=cutoff&&created<=today
 })
}
async function load(keepSettings=false){
 D=await api('data'); c=D.cfg
 document.body.classList.toggle('dark',c.theme==='dark')
 for(const radio of $('#appearance').elements)radio.checked=radio.value===(c.theme||'light')
 $('#appearance').disabled=false
 D.windowDay=day(Date.now())
 providerNames=new Map(D.orders.flatMap(o=>o.items).filter(i=>i.providerName).map(i=>[i.provider,i.providerName]))
 orders=windowOrders(D.orders,D.windowDay).map(record=>{
 const o={...record,alerts:alertsInWindow(record,c.history)}
 const labels=Object.keys(o.alerts),level=rowLevel(o.alerts)
 return {...o,store:D.shops.find(s=>s.id===o.shop)?.title||o.shop,
 product:list(o.items,'title').join(', '),qty:o.items.reduce((s,i)=>s+i.qty,0),
 provider:list(o.items,'provider').map(provider=>providerLabel({provider})).join(', '),carrier:list(o.ships,'carrier').join(', '),
 tracking:list(o.ships,'number').join(', '),level,attention:!!level,shippingIssue:['open','acknowledge'].includes(o.alerts['Confirmed · Shipping issue']),shippingWarning:labels.some(l=>l.startsWith('Inferred ·')&&['open','acknowledge'].includes(o.alerts[l])),
 alert:labels.map(l=>l+' ('+o.alerts[l]+')').join(', ')}
 })
 statusBar(D)
 if(!keepSettings||page!==8)render()
}
function go(n){page=n;sort=null;offset=0;render()}
function render(){
 $('h1').textContent=pages[page]
 if(!$('#support')){
  $('nav').insertAdjacentHTML('afterend','<a id="support" href="https://help.printify.com/hc/en-us/requests/new" target="_blank" rel="noopener noreferrer" aria-label="Printify Support (opens in a new window)" title="Printify Support"><b>↗</b><span>Printify Support</span></a>')
 }
 const navButton=i=>'<button title="'+pages[i]+'" class="'+(page===i?'selected':'')+'" data-page="'+i+'"><b>'+['⊞','▤','⚙','△',null,null,'▥',null,'☷','ⓘ','◷','⚠'][i]+'</b><span>'+pages[i]+'</span></button>'
 $('nav').innerHTML=navButton(0)+navButton(1)+
  '<div class="issue-links" role="group" aria-label="Issue categories">'+[3,2,10,11].map(navButton).join('')+'</div>'+
  [6,8,9].map(navButton).join('')
 if(!page)return dashboard()
 if(page===8)return settings()
 if(page===9){view.innerHTML=panel('POD Sentinel · 1.0.3','Order Monitor for Printify<br>Find problems before your customers do.<p>POD Sentinel is an independent application and is not affiliated with, endorsed by, or sponsored by Printify.</p>POD Sentinel uses the Printify API with read-only access.');return}
 view.oninput=null
 if(page===6){
  view.innerHTML='<div id="results"></div>'
  analytics();return
 }
 const filters=page===1?input('search','Search')+input('from','Created from','date')+input('to','Through','date')+providerFilter()+
  select('status',['All',...new Set(orders.map(o=>o.status))],'Status'):''
 const actions='<div class="bar"><label><span><input type="checkbox" id="private" checked> Exclude identifying fields</span></label>'+button('csv','Export CSV')+'</div>'
 view.innerHTML=(page===11?'<p>Orders with a shipping issue reported by Printify on at least one item. Each order is counted once.</p>':page===10?'<p>Delivery remains unconfirmed at least '+c[c.profile][3]+(c.business?' business':'')+' days after fulfillment. See Shipping exceptions for issues reported by Printify. Open an order and select Track to check the carrier.</p>':'')+(filters?panel('Find orders',filters+actions):actions)+'<div id="results"></div>'
 if(page===1)view.oninput=()=>{offset=0;results()}
 results()
}
const cols={num:'Order',days:'Production days',customer:'Customer',store:'Store',product:'Product',qty:'Qty',provider:'Print provider',created:'Created',status:'Status',finish:'Fulfilled',carrier:'Carrier',tracking:'Tracking',alert:'Alerts'}
function orderNumbers(o){
 return o.shopify?'Printify '+o.num+' · Shopify '+o.shopify:String(o.num)
}
function cell(o,k){
 if(['created','finish'].includes(k))return date(o[k])
 if(k==='days'&&o.fallback)return o.days+' (order age)'
 return o[k]===''?'—':o[k]??'—'
}
function rowNumber(index){
 return '<td class="row-index">'+(index+1)+'</td>'
}
function trackingLinks(o,item=null){
 const links=o.ships.map((s,index)=>{
  if(!/^https?:\/\//i.test(s.url))return ''
  if(item&&!(s.ids?item.id&&s.ids.split(',').includes(String(item.id)):o.items.length===1))return ''
  const label=o.ships.length>1?'Track package '+(index+1):'Track shipment'
  return '<a href="'+esc(s.url)+'" target="_blank" rel="noopener noreferrer">'+label+' ↗</a>'
 }).join('')
 return links?'<div class="tracking-links">'+links+'</div>':!item&&o.transit?'<div class="muted">Tracking link unavailable</div>':''
}
function table(rows,keys,sortable=false){
 if(!rows.length)return '<p>No matching orders.</p>'
 return '<table><thead><tr><th scope="col" class="row-index">#</th>'+keys.map(k=>'<th '+(sortable?'data-sort="'+k+'"':'')+'>'+cols[k]+(sortable&&k===sort?(dir>0?' ↑':' ↓'):'')+'</th>').join('')+'</tr></thead><tbody>'+rows.map((o,index)=>'<tr class="'+o.level+'" data-k="'+esc(o.k)+'">'+rowNumber(index+(sortable?offset:0))+keys.map(k=>'<td>'+(k==='num'&&o.level?'<b class="priority">'+o.level+'</b>':'')+'<span class="'+(k==='status'?'badge':k==='alert'?'warn':'')+'">'+esc(k==='num'?orderNumbers(o):cell(o,k))+'</span>'+(k==='num'?trackingLinks(o):'')+(k==='num'&&o.level?'<div class="row-reasons">'+activeReasons(o)+'</div>':'')+'</td>').join('')+'</tr>').join('')+'</tbody></table>'
}
function range(o,a,b){const d=day(o.created);return (!val(a)||d>=val(a))&&(!val(b)||d<=val(b))}
function productionWarning(o){
 return ['open','acknowledge'].includes(o.alerts['Production · warning'])
}
function productionOverdue(o){
 return Object.keys(o.alerts).some(label=>['Production · overdue','Production · severe'].includes(label))
}
function results(){
 const match={1:o=>o.attention,2:productionOverdue,3:productionWarning,10:o=>o.shippingWarning,11:o=>o.shippingIssue}[page]
 filtered=orders.filter(match)
 if(page===1){
  const q=val('search').toLowerCase()
  filtered=filtered.filter(o=>range(o,'from','to')&&
   (!q||orderNumbers(o).toLowerCase().includes(q)||Object.keys(cols).some(k=>String(o[k]).toLowerCase().includes(q)))&&
   (val('status')==='All'||o.status===val('status'))&&
   (val('provider')==='All'||list(o.items,'provider').includes(val('provider'))))
 }
 filtered.sort(sort?(a,b)=>dir*String(a[sort]??'').localeCompare(String(b[sort]??''),undefined,{numeric:true}):urgencyFirst)
 const visibleColumns=Object.keys(cols).filter(k=>k!=='store'
  && !([10,11].includes(page) && k==='days')
  && !([10,11].includes(page) && k==='provider'))
 $('#results').innerHTML=panel(filtered.length+' orders · page '+(1+offset/50),table(filtered.slice(offset,offset+50),visibleColumns,true)+button('prev','Previous')+button('next','Next'))
}
function csv(){
 if(page===6)return downloadCsv([...view.querySelectorAll('#results table tr')].map(row=>Array.from(row.cells,cell=>cell.textContent)),'provider-totals.csv')
 const rows=page===0?urgentOrders():filtered
 const keys=Object.keys(cols).filter(k=>$('#private')?.checked===false||!['customer','tracking','num','product'].includes(k))
 if(keys.includes('num'))keys.splice(1,0,'shopify')
 downloadCsv([keys.map(k=>k==='shopify'?'Shopify order':k==='num'?'Printify order':cols[k]),...rows.map(o=>keys.map(k=>cell(o,k)))],'orders.csv')
}
function downloadCsv(rows,filename){
 const quote=x=>'"'+String(x).replace(/^([\s]*[=+@-])/,"'$1").replaceAll('"','""')+'"'
 const data=rows.map(r=>r.map(quote).join(',')).join('\r\n')
 const link=document.createElement('a');link.href=URL.createObjectURL(new Blob(['\ufeff'+data],{type:'text/csv'}));link.download=filename;link.click();setTimeout(()=>URL.revokeObjectURL(link.href),5000)
}
const mean=a=>a.length?(a.reduce((s,x)=>s+x,0)/a.length).toFixed(1):'—'
let providerNames=new Map()
function providerFilter(){
 const labels=list(orders.flatMap(o=>o.items),'provider').map(provider=>[provider,providerLabel({provider})])
 labels.sort((a,b)=>a[1].localeCompare(b[1]))
 return '<label>Print provider<select id="provider"><option>All</option>'+labels.map(([id,name])=>'<option value="'+esc(id)+'">'+esc(name)+'</option>').join('')+'</select></label>'
}
function providerLabel(i){
 const name=i.providerName||providerNames.get(i.provider)
 return name&&!/^unknown$/i.test(name.trim())?name+' (#'+i.provider+')':i.provider?'Routed-Unknown (#'+i.provider+')':'Provider unavailable'
}
function productionComparison(rows,id){
 const groups=new Map()
 for(const o of rows)for(const i of o.items){
  if(!i.provider||(id!=='All'&&id!==i.provider))continue
  const key=i.provider+'/'+i.blueprint
  if(!groups.has(key))groups.set(key,{item:i,samples:[]})
  if(i.finish&&i.businessDays!=null)groups.get(key).samples.push(i.businessDays)
 }
 const groupsWithData=[...groups.values()].map(({item,samples})=>{
  const actual=mean(samples)
  const delta=samples.length&&item.published!=null?Math.round((Number(actual)-item.published)*10)/10:null
  return {item,samples,actual,delta}
 }).sort((a,b)=>(b.delta??-Infinity)-(a.delta??-Infinity))
 const warning=D.catalogWarning??'Restart POD Sentinel and refresh to enable Printify averages.'
 const note=warning?'<p class="warn">'+esc(warning)+' Cached averages may be out of date.</p>':''
 if(!groupsWithData.length)return note+'<p>No matching provider records.</p>'
 return '<h2>Production by product type · business days</h2>'+note+
 '<p>Slower averages appear first. Your average uses completed items with both timestamps, counting weekdays. Printify reports a catalog average for each provider and product model. A dash means unavailable.</p>'+
 '<table><thead><tr><th>#</th><th>Provider</th><th>Product Model</th><th>Printify</th><th>Your average</th><th>Difference</th><th>Samples</th><th>Catalog checked</th></tr></thead><tbody>'+
 groupsWithData.map(({item,samples,actual,delta},index)=>{
  const difference=delta==null?'—':delta>0?'+'+delta.toFixed(1)+' slower':delta<0?delta.toFixed(1)+' faster':'On average'
  return '<tr>'+rowNumber(index)+[providerLabel(item),item.productModel||(item.blueprint?'Model unavailable (#'+item.blueprint+')':'—'),item.published?.toFixed(1)??'—',actual,difference,samples.length,date(item.checkedAt)].map((v,j)=>'<td class="'+(j===2?'model-name':j===4&&delta>0?'warn':'')+'">'+esc(v)+'</td>').join('')+'</tr>'
 }).join('')+'</tbody></table><h2>Provider totals</h2>'
}
function itemBenchmark(i){
 const actual=i.businessDays==null?'Unavailable':i.businessDays+' business days'
 const published=i.published==null?'Unavailable':i.published.toFixed(1)+' business days'
 return '<br>'+esc(i.finish?'Your production time':i.status==='in-production'?'Time in production':'Production time')+' · '+actual+
  '<br>Printify average · '+published+(i.checkedAt?' · Checked '+esc(date(i.checkedAt)):'')+
  (D.catalogWarning?'<br><span class="warn">'+esc(D.catalogWarning)+'</span>':'')
}
function stats(rows,id='All',includeProducts=true){
 const groups=new Map()
 for(const o of rows)for(const i of o.items){
 if(!i.provider||(id!=='All'&&id!==i.provider))continue
 if(!groups.has(i.provider))groups.set(i.provider,{count:new Set(),qty:0,d:[],back:0,ages:new Set(),monthly:{}})
 const g=groups.get(i.provider);g.count.add(o.k)
 if(i.status==='fulfilled'||i.finish)g.qty+=i.qty
 if(i.status==='in-production')g.back+=i.qty
 if(i.duration!=null){g.d.push(i.duration);(g.monthly[day(i.finish).slice(0,7)]??=[]).push(i.duration)}
 for(const s of o.ships)if(s.age!=null&&!s.delivered&&(s.ids?s.ids.split(',').includes(i.id):list(o.items,'provider').length===1))g.ages.add(s)
 }
 if(!groups.size)return '<p>No provider records for this selection.</p>'
 return (includeProducts?productionComparison(rows,id):'')+'<table><tr><th class="row-index">#</th>'+['Print provider','Orders','Fulfilled units','Backlog units','Samples','Mean days','Median','Overdue %','Open fulfillment age¹','Monthly mean'].map(s=>'<th>'+s+'</th>').join('')+'</tr>'+[...groups].map(([id,g],index)=>{
 const d=g.d.sort((a,b)=>a-b),n=d.length
 return '<tr>'+rowNumber(index)+[providerLabel({provider:id}),g.count.size,g.qty,g.back,n,mean(d),n?(d[Math.floor(n/2)]+d[Math.floor((n-1)/2)])/2:'—',n?(100*d.filter(x=>x>=c[c.profile][1]).length/n).toFixed(1):'—',mean([...g.ages].map(s=>s.age)),Object.keys(g.monthly).sort().map(m=>m+' · '+mean(g.monthly[m])).join(' / ')].map(x=>'<td>'+esc(x)+'</td>').join('')+'</tr>'
 }).join('')+'</table><p>¹ Days since order fulfillment, a proxy. Actual shipment age unavailable. Production samples require both line timestamps.</p>'
}
function productionTrend(rows,provider,from,to,colors){
 const series=new Map()
 for(const order of rows){
  const created=day(order.created)
  for(const item of order.items){
   if(!item.provider||item.duration==null||(provider!=='All'&&item.provider!==provider))continue
   if(!series.has(item.provider))series.set(item.provider,new Map())
   const dates=series.get(item.provider)
   if(!dates.has(created))dates.set(created,[])
   dates.get(created).push(item.duration)
  }
 }
 if(!series.size)return '<p>No completed items with both production timestamps in this period.</p>'
 const start=Date.parse(from),end=Date.parse(to),span=end-start
 const width=Math.max(340,Math.min(1200,view.clientWidth-50))
 const x=t=>span?40+(t-start)/span*(width-80):width/2
 const fmt=new Intl.DateTimeFormat(c.format,{month:'short',day:'numeric',timeZone:'UTC',...(from.slice(0,4)!==to.slice(0,4)?{year:'2-digit'}:{})})
 const lines=[]
 let peak=0
 for(const [id,dates] of series){
  const points=[...dates].sort(([a],[b])=>a.localeCompare(b)).map(([date,values])=>{
   const avg=values.reduce((sum,v)=>sum+v,0)/values.length
   peak=Math.max(peak,avg)
   return {t:Date.parse(date),avg,count:values.length}
  })
  lines.push({name:providerLabel({provider:id}),color:colors.get(id),points})
 }
 const step=Math.max(1,Math.ceil(peak/5)),top=step*Math.max(1,Math.ceil(peak/step))
 const y=n=>225-205*n/top
 let svg='<svg class="trend" role="img" aria-label="Mean production days by order creation date" viewBox="0 0 '+width+' 265">'
 for(let v=0;v<=top;v+=step){
  svg+='<path d="M40 '+y(v)+' H'+(width-40)+'" stroke="var(--line)"/><text x="27" y="'+(y(v)+4)+'" text-anchor="end">'+v+'</text>'
 }
 const ticks=Math.min(Math.floor((width-80)/100),span/86400000)
 for(let i=0;i<=ticks;i++){
  const t=start+(ticks?Math.round(span/86400000*i/ticks)*86400000:0)
  svg+='<text x="'+x(t)+'" y="250" text-anchor="middle">'+esc(fmt.format(t))+'</text>'
 }
 let legend=''
 for(const {name,color,points} of lines){
  legend+='<span><svg width="20" height="12" aria-hidden="true"><path d="M0 6H20" stroke="'+color+'" stroke-width="3"/><circle cx="10" cy="6" r="5" fill="'+color+'"/></svg>'+esc(name)+'</span>'
  svg+='<polyline fill="none" stroke="'+color+'" stroke-width="2.5" stroke-linejoin="round" points="'+points.map(p=>x(p.t)+','+y(p.avg)).join(' ')+'"/>'
  for(const p of points){
   const note=name+' · '+fmt.format(p.t)+' · '+p.avg.toFixed(1)+' days · '+p.count+' samples'
   svg+='<circle cx="'+x(p.t)+'" cy="'+y(p.avg)+'" r="4" stroke="var(--panel)" stroke-width="1.5" fill="'+color+'" tabindex="0" aria-label="'+esc(note)+'"><title>'+esc(note)+'</title></circle>'
  }
 }
 return '<p>Average '+(c.business?'business':'calendar')+' days for completed items, grouped by order creation date. Lines connect available samples.</p><div class="trend-key">'+legend+'</div>'+svg+'</svg><output class="trend-note">Hover over or select a point for details.</output>'
}
function analytics(){
 const ids=list(orders.flatMap(o=>o.items),'provider').sort()
 const palette=c.theme==='dark'?['#45dfad','#79acff','#ffb454','#da9fff','#ff829c','#59d9f5']:['#00825e','#3264d0','#be5800','#8848c6','#ce3156','#007f99']
 const colors=new Map(ids.map((id,i)=>[id,palette[i]||'hsl('+((i*137)%360)+',70%,50%)']))
 const earliest=new Date(Date.parse(D.windowDay)-c.history*86400000).toISOString().slice(0,10)
 const totals=stats(orders,'All',false)
 $('#results').innerHTML=panel('Average production time · '+earliest+' – '+D.windowDay,productionTrend(orders,'All',earliest,D.windowDay,colors))+
  panel('Provider totals',(totals.includes('<table>')?button('csv','Export CSV'):'')+totals)
 for(const svg of view.querySelectorAll('.trend')){
  const showPoint=e=>{
   if(e.target.matches('circle'))svg.nextElementSibling.textContent=e.target.getAttribute('aria-label')
  }
  for(const event of ['pointerover','focusin','click'])svg.addEventListener(event,showPoint)
 }
}
function attentionReason(o,label){
 const unit=c.business?'business day':'day'
 const age=n=>n+' '+unit+(n===1?'':'s')
 if(label==='Confirmed · Shipping issue')return 'Shipping issue · Printify'
 if(label.startsWith('Confirmed')){
  return ({
   'payment-not-received':'Printify could not collect payment.',
   'unfulfillable':'Printify cannot fulfill this order.',
   'source-check-failed':'Printify could not validate the source file.',
   'has-issues':'Printify flagged an issue. Check the order in Printify for details.'
  })[o.status]||label
 }
 if(label.startsWith('Inferred')){
  const n=o.ships.find(s=>!s.delivered&&s.age!=null)?.age
  return n==null?'Delivery unconfirmed.':'Delivery still unconfirmed '+age(n)+' after fulfillment.'
 }
 const reason=o.fallback?'Order is '+age(o.days)+' old. Production start unavailable':'In production for '+age(o.days)
 return reason+'.'
}
function activeReasons(o){
  return Object.entries(o.alerts).filter(([,action])=>['open','acknowledge'].includes(action))
   .map(([label,action])=>'<div>'+esc(attentionReason(o,label))+(action==='acknowledge'?' · Acknowledged':'')+'</div>').join('')
}
function attentionTable(rows){
 if(!rows.length)return '<p>No urgent orders.</p>'
 return '<table class="attention"><thead><tr><th scope="col" class="row-index">#</th><th>Order</th><th>Issue</th><th>Status</th></tr></thead><tbody>'+rows.map((o,index)=>{
  return '<tr class="'+o.level+'" data-k="'+esc(o.k)+'">'+rowNumber(index)+'<td><b class="priority">'+o.level+'</b>'+esc(orderNumbers(o))+trackingLinks(o)+'</td><td>'+activeReasons(o)+'</td><td><span class="badge">'+esc(o.status)+'</span></td></tr>'
 }).join('')+'</tbody></table>'
}
function profilePicker(){
 const selected=c.manual_profile||c.profile
 return '<label class="auto-toggle"><input id="autoHoliday" type="checkbox" role="switch" aria-label="Switch to Holiday automatically" '+(c.automatic?'checked':'')+'>Switch to Holiday automatically <b id="autoState"></b></label>'+
  '<fieldset id="manualMode" class="profiles"><legend>Manual profile</legend>'+
  ['normal','holiday'].map(mode=>'<label><input type="radio" name="monitorMode" value="'+mode+'" '+
   (mode===selected?'checked':'')+'>'+(mode==='normal'?'Normal':'Holiday')+'</label>').join('')+'</fieldset>'+
  '<h3>Holiday date range</h3><div id="holidayDates"></div><p id="holidayHint"></p>'
}
function holidayCalendar(){
 const box=$('#holidayDates'),today=day(Date.now())
 const iso=d=>d.toISOString().slice(0,10)
 const utc=s=>new Date(s+'T00:00:00Z')
 const format=s=>utc(s).toLocaleDateString('en-US',{timeZone:'UTC',month:'short',day:'numeric',year:'numeric'})
 const months=Array.from({length:12},(_,i)=>new Date(2020,i,1).toLocaleString('en-US',{month:'long'}))
 let start=c.holiday_start||'',end=c.holiday_end||''
 let cursor=utc((start||today).slice(0,7)+'-01')
 function month(offset){
  const first=new Date(Date.UTC(cursor.getUTCFullYear(),cursor.getUTCMonth()+offset,1))
  const year=first.getUTCFullYear(),m=first.getUTCMonth()
  const years=Array.from({length:21},(_,i)=>year-10+i)
  let html='<div class="month"><div class="month-title"><select aria-label="Month" data-offset="'+offset+'">'+options(months,months[m])+'</select><select aria-label="Year" data-offset="'+offset+'">'+options(years,year)+'</select></div><div class="date-grid">'
  html+=['Sun','Mon','Tue','Wed','Thu','Fri','Sat'].map(d=>'<small>'+d+'</small>').join('')
  html+='<span></span>'.repeat(first.getUTCDay())
  for(let n=1;n<=new Date(Date.UTC(year,m+1,0)).getUTCDate();n++){
   const key=iso(new Date(Date.UTC(year,m,n)))
   html+='<button data-date="'+key+'" aria-label="'+format(key)+'" '+(key===today?'aria-current="date"':'')+'>'+n+'</button>'
  }
  return html+'</div></div>'
 }
 box.innerHTML='<div class="cal-nav"><button aria-label="Previous month" data-shift="-1">‹</button><button aria-label="Next month" data-shift="1">›</button></div><div class="months"></div><div class="cal-summary"><output aria-live="polite"></output><div class="bar"><button class="primary" id="saveDates">Save</button><button id="resetDates">Reset</button></div></div><div role="status" id="dateStatus"></div>'
 const feedback=box.querySelector('#dateStatus')
 const save=box.querySelector('#saveDates')
 const reset=box.querySelector('#resetDates')
 async function saveSchedule(clear){
  const automatic=!clear&&$('#autoHoliday').checked
  if(!clear&&(automatic||start||end)&&(!start||!end)){feedback.textContent='Select both dates before saving.';return}
  if(c.automatic===undefined){feedback.textContent='Restart POD Sentinel to enable holiday scheduling.';return}
  const profile=clear?(c.manual_profile||c.profile):$('input[name="monitorMode"]:checked').value
  save.disabled=reset.disabled=true
  feedback.textContent='Saving…'
  try{
   await api('settings',{...c,holiday_start:clear?'':start,holiday_end:clear?'':end,automatic,profile})
   if(clear){
    start=end=''
    cursor=utc(today.slice(0,7)+'-01')
    $('#autoHoliday').checked=false
    $('#autoHoliday').onchange()
    draw()
   }
   await load(true)
   feedback.textContent=clear?'Holiday dates cleared. Automatic switching is off.':'Holiday schedule saved.'
  }catch(e){feedback.textContent=e.message}
  finally{save.disabled=reset.disabled=false}
 }
 save.onclick=()=>saveSchedule(false)
 reset.onclick=()=>saveSchedule(true)
 function paint(){
  feedback.textContent=''
  box.dataset.start=start
  box.dataset.end=end
  box.querySelector('output').textContent=!start?'Select the first day':format(start)+' – '+(end?format(end):'Select the last day')
  for(const b of box.querySelectorAll('[data-date]')){
   const d=b.dataset.date
   b.classList.toggle('endpoint',d===start||d===end)
   b.setAttribute('aria-pressed',d===start||(d>start&&d<=end))
  }
 }
 function draw(){
  box.querySelector('.months').innerHTML=month(0)+month(1)
  paint()
 }
 box.onchange=e=>{
  const select=e.target
  const [m,y]=select.parentElement.querySelectorAll('select')
  cursor=new Date(Date.UTC(+y.value,m.selectedIndex-Number(select.dataset.offset),1))
  draw()
 }
 box.onclick=e=>{
  const {date,shift}=e.target.dataset
  if(shift){
   cursor.setUTCMonth(cursor.getUTCMonth()+Number(shift))
   draw()
  }else if(date){
   if(!start||end){start=date;end=''}
   else [start,end]=[start,date].sort()
   paint()
  }
 }
 draw()
}
function urgentOrders(){return orders.filter(o=>o.level==='Urgent').sort(urgencyFirst)}
function attentionPanel(){
 const rows=urgentOrders()
 const [warning,overdue,severe]=c[c.profile]
 const name=(c.automatic?'Automatic · ':'')+(c.profile==='holiday'?'Holiday':'Normal')
 const rules=name+' profile · Production warning at '+warning+', overdue at '+overdue+', severe at '+severe+(c.business?' business days':' calendar days')
 return panel('Immediate attention ('+rows.length+')',
  '<div class="bar"><p>'+esc(rules)+'</p><button data-page="8">Edit profile</button>'+button('csv','Export CSV')+'</div>'+
  '<div class="attention-list">'+attentionTable(rows)+'</div>')
}
function dashboard(){
 view.oninput=null
 const count=f=>orders.filter(f).length
 const overview=[['Active orders',count(o=>o.active)],['On hold',count(o=>o.waiting)],['In production',count(o=>o.prod)],['Shipped',count(o=>o.ships.length)],['Delivered',count(o=>o.delivered)]]
 const metrics=[['Production Warnings',count(productionWarning),3],['Production overdue',count(productionOverdue),2],['Shipping warnings',count(o=>o.shippingWarning),10],['Shipping exceptions',count(o=>o.shippingIssue),11],['All Issues',count(o=>o.attention),1]]
 view.innerHTML=(!c.shops.length?'<div class="hero bar"><div><h2>Connect your first shop</h2>Monitor orders with read-only Printify access.</div><button class="primary" data-page="8">Open settings →</button></div>':'')+
 '<dl class="overview" aria-label="Order overview">'+overview.map(([label,n])=>'<div><dt>'+label+'</dt><dd>'+n+'</dd></div>').join('')+'</dl>'+
 '<div class="grid">'+metrics.map(([s,n,p])=>'<button class="card" data-page="'+p+'">'+s+'<strong class="'+(n>0?'warn':'')+'">'+n+'</strong></button>').join('')+'</div>'+
 attentionPanel()
}
function storePicker(ids){
 const rows=ids.length?ids:['']
 const picker=$('#stores')
 picker.innerHTML=rows.map((id,index)=>
  '<div class="bar"><label>Store'+(rows.length>1?' '+(index+1):'')+
  '<select class="shop" '+(!D.shops.length?'disabled':'')+'><option value="">'+
  (D.shops.length?'Select a store':'Test connection to load stores')+'</option>'+
  D.shops.map(s=>'<option value="'+s.id+'" '+(s.id===id?'selected':ids.includes(s.id)?'disabled':'')+'>'+esc(s.title)+'</option>').join('')+
  '</select></label>'+(rows.length>1?'<button data-remove="'+index+'">Remove</button>':'')+'</div>'
 ).join('')+(ids.length&&ids.length<D.shops.length&&!ids.includes('')?'<button id="addStore">+ Add another store</button>':'')
 picker.onchange=()=>storePicker(selectedStores())
 picker.onclick=e=>{
  if(e.target.id==='addStore'){
   storePicker([...ids,''])
   picker.querySelector('div:last-of-type select').focus()
  }else if(e.target.dataset.remove!==undefined){
   storePicker(ids.filter((_,i)=>i!==Number(e.target.dataset.remove)))
  }
 }
}
function selectedStores(){
 return [...document.querySelectorAll('#stores select')].filter(s=>s.value).map(s=>Number(s.value))
}
$('#appearance').onchange=async e=>{
 const theme=e.target.value,group=e.currentTarget
 group.disabled=true
 document.body.classList.toggle('dark',theme==='dark')
 try{
  await api('settings',{...c,profile:c.manual_profile||c.profile,theme})
  c.theme=theme
 }catch(err){
  document.body.classList.toggle('dark',c.theme==='dark')
  for(const radio of group.elements)radio.checked=radio.value===c.theme
  error(err)
 }finally{group.disabled=false}
}
function settings(){
 view.oninput=null
 view.innerHTML=panel('Printify access',
 '<a class="primary token-link" href="https://printify.com/app/account/api" target="_blank" rel="noopener noreferrer" aria-label="Create a Printify API token (opens in a new tab)">Create a Printify API token ↗</a>'+
 '<p>In Printify, go to <b>Account &amp; Help → Connections</b> to create a token. Select only these four read-only permissions for POD Sentinel. Leave all other permissions unchecked.</p>'+
 '<div class="bar token-scopes"><code>shops.read</code><code>orders.read</code><code>catalog.read</code><code>print_providers.read</code></div>'+
 input('token','Personal access token','password')+button('connect','Test & save token')+'<p>Leave blank to test the saved token. Saved in your operating system’s credential store.</p>'+
 '<div id="stores"></div>'+input('history','Import days','number',c.history)+select('interval',[0,15,30,60,120],'Sync minutes (0 manual)',c.interval))+
 panel('Monitoring',profilePicker()+
 ['normal','holiday'].map(k=>'<h3>'+k+'</h3>'+['Warning','Overdue','Severe','Shipping warning','Extended'].map((s,i)=>input(k+i,s,'number',c[k][i])).join('')).join('')+'<p>Shipping warnings use fulfillment age, not carrier scans.</p>')+
 panel('Preferences',input('zone','IANA time zone','text',c.zone)+select('format',['en-US','en-GB','sv-SE'],'Date format',c.format)+input('company','Business name','text',c.company))+
 panel('Rebuild alerts','<p>Clear all alert decisions for your saved stores and refresh orders from Printify. Only alerts that meet your saved rules will return. Save any settings changes first.</p>'+button('rebuild','Rebuild alerts'))+
 panel('Local storage',button('backup','Create snapshot')+button('restore','Restore snapshot')+button('delete','Delete data and token')+'<p>One local snapshot, excluding credentials. Deletion includes the snapshot.</p>')+
 '<div class="settings-actions"><button class="primary" data-act="save">Save all settings</button></div>'
 storePicker(c.shops)
 holidayCalendar()
 $('#autoHoliday').onchange=()=>{
  $('#dateStatus').textContent=''
  const on=$('#autoHoliday').checked
  $('#autoState').textContent=on?'On':'Off'
  $('#manualMode').disabled=on
  $('#holidayHint').textContent=on?'Holiday runs from the first through the last selected day. Normal applies outside this range.':'Automatic switching is off. You can still save dates for later.'
 }
 $('#autoHoliday').onchange()
}
let current
function offerUndo(order,label,action){
 $('#undoNotice')?.remove()
 const notice=document.createElement('div')
 notice.id='undoNotice'
 notice.className='bar'
 notice.setAttribute('role','status')
 notice.innerHTML='<span>Order '+esc(orderNumbers(order))+' · Alert '+(action==='resolve'?'resolved':'dismissed')+'</span><button class="primary">Undo</button><button aria-label="Close notification">×</button>'
 const [undo,close]=notice.querySelectorAll('button')
 close.onclick=()=>notice.remove()
 undo.onclick=async()=>{
  undo.disabled=true
  try{
   const previous=order.alerts[label]
   await api('action',{k:order.k,label,action:previous==='snooze'?'open':previous})
   notice.remove()
   await load()
  }catch(e){
   undo.disabled=false
   error(e)
  }
 }
 document.body.append(notice)
}
function alertControls(o){
 const states={open:'Open',acknowledge:'Acknowledged',dismiss:'Dismissed',resolve:'Resolved',snooze:'Snoozed for 24 hours'}
 const actions={acknowledge:'Acknowledge',dismiss:'Dismiss',snooze:'Snooze 24h',resolve:'Resolve',open:'Reopen'}
 return Object.entries(o.alerts).map(([label,state],i)=>{
  const buttons=Object.keys(actions).filter(key=>key!==state)
   .map(key=>button(key+'-'+i,actions[key])).join('')
  return '<p>'+esc(attentionReason(o,label))+' <b class="badge">'+esc(states[state])+'</b></p><div class="bar">'+buttons+'</div>'
 }).join('')||'No current alerts.'
}
function detail(k){
 const o=current=orders.find(o=>o.k===k)
 modal.innerHTML='<button class="right" data-act="close">Close</button><h2>Order '+esc(orderNumbers(o))+'</h2>'+button('copy','Copy Printify number')+(o.shopify?button('shopify','Copy Shopify number'):'')+
 (o.prod?'<p class="badge">'+(o.fallback?'Order age (production start unavailable)':'Days in production')+' · '+o.days+'</p>':'')+'<p>'+esc([o.customer,o.store,o.status].join(' · '))+'</p>Created '+date(o.created)+' · Production '+date(o.start)+' · Fulfilled '+date(o.finish)+
 panel('Alerts','<div id="alertControls">'+alertControls(o)+'</div><p id="alertFeedback" role="status"></p><details><summary>What do these buttons do?</summary><p>Acknowledge marks an alert as seen and keeps it visible. Snooze hides it for 24 hours. Dismiss hides it without marking it fixed. Resolve marks it handled. Reopen returns it to All Issues. These changes stay in POD Sentinel.</p></details>')+
 panel('Items','<ol>'+o.items.map(i=>'<li>'+esc([i.qty+' × '+i.title,providerLabel(i),i.status==='shipment_failure'?'Shipping issue':i.status].join(' · '))+'<br>Production '+date(i.start)+' · Fulfilled '+date(i.finish)+itemBenchmark(i)+trackingLinks(o,i)+'</li>').join('')+'</ol>')+
 panel('Shipments',o.ships.map((s,i)=>'<p>'+esc([s.carrier,s.number].join(' '))+' · Delivered '+date(s.delivered)+' '+button('tracking-'+i,'Copy tracking')+(/^https?:\/\//i.test(s.url)?' <a target="_blank" rel="noopener noreferrer" href="'+esc(s.url)+'">Track ↗</a>':'')+'</p>').join('')||'None recorded')
 modal.showModal()
}
$('#menu').onclick=()=>document.body.classList.toggle('compact')
$('#sync').onclick=async()=>{await api('sync',{});statusBar({progress:'Syncing…',error:''})}
async function rebuildAlerts(){
 try{
  await api('rebuild',{confirm:true})
  return 'Alerts rebuilt from cached orders.'
 }catch(e){
  if(e.message!=='Unknown action.')throw e
 }
 // Older servers can reopen current alerts individually but cannot reset inactive rules.
 const data=await api('data')
 for(const order of data.orders){
  for(const [label,action] of Object.entries(alertsInWindow(order,data.cfg.history))){
   if(action!=='open')await api('action',{k:order.k,label,action:'open'})
  }
 }
 return 'Current alerts reopened. Restart POD Sentinel to enable full resets.'
}
document.onclick=async e=>{
 if(e.target.closest('a'))return
 const el=e.target.closest('[data-page],[data-act],[data-sort],[data-k]')
 if(!el)return
 const d=el.dataset
 if(d.page)return go(+d.page)
 if(d.k)return detail(d.k)
 if(d.sort){dir=sort===d.sort?-dir:1;sort=d.sort;offset=0;return results()}
 const [act,i]=d.act.split('-')
 if(act==='close')return modal.close()
 if(act==='rebuild'){
  if(!confirm('Clear all dismissed, resolved, snoozed and acknowledged alerts for your saved stores and recalculate them? This reset cannot be undone with Undo. Orders and settings will be kept.'))return
  el.disabled=true
  try{
   const result=await rebuildAlerts()
   $('#undoNotice')?.remove()
   await load()
   go(0)
   window.scrollTo(0,0)
   await api('sync',{})
   busy=true
   alert(result+' Refreshing from Printify…')
  }catch(e){alert(e.message)}finally{el.disabled=false}
  return
 }
 if(act==='shopify')return navigator.clipboard.writeText(current.shopify)
 if(act==='csv')return csv()
 if(act==='prev'||act==='next'){offset=Math.max(0,offset+(act==='prev'?-50:offset+50<filtered.length?50:0));return results()}
 if(['tracking','copy'].includes(act))return navigator.clipboard.writeText(act==='copy'?current.num:current.ships[i].number||current.ships[i].url||'')
 if(i!=null){
 const order=current,label=Object.keys(order.alerts)[i]
 const controls=$('#alertControls'),feedback=$('#alertFeedback')
 controls.querySelectorAll('button').forEach(b=>b.disabled=true)
 feedback.textContent='Saving alert…'
 let saved=false
 try{
  await api('action',{k:order.k,label,action:act})
  saved=true
  $('#undoNotice')?.remove()
  if(['resolve','dismiss'].includes(act)&&order.alerts[label]!==act)offerUndo(order,label,act)
  await load()
  if(current!==order)return
  const updated=orders.find(o=>o.k===order.k)
  if(!updated||!(label in updated.alerts)){
   controls.textContent='This alert is no longer active.'
   feedback.textContent='Order data changed. Reopen the order for the latest details.'
   return
  }
  current=updated
  controls.innerHTML=alertControls(updated)
  feedback.textContent=updated.alerts[label]===act?
   {acknowledge:'Marked as seen. Still in All Issues.',dismiss:'Dismissed. Select Reopen to restore this alert.',snooze:'Hidden for 24 hours.',resolve:'Marked as resolved. Select Reopen to restore this alert.',open:'Reopened in All Issues.'}[act]:
   'The alert status changed. Check the current status above.'
 }catch(err){
  feedback.textContent=saved?'Saved, but refreshing failed. Reload the dashboard.':'Could not save. '+err.message
 }finally{controls.querySelectorAll('button').forEach(b=>b.disabled=false)}
 return
 }
 if(['restore','delete','backup'].includes(act)&&!confirm({backup:'Replace the local snapshot?',restore:'Replace current data and settings with the snapshot?',delete:'Permanently erase all local orders, settings, snapshot and token?'}[act]))return
 el.disabled=true;$('#message').textContent='Working…'
 try{
 if(act==='save'){
 const mode=$('input[name="monitorMode"]:checked').value
 const automatic=$('#autoHoliday').checked
 const p={...c,automatic,profile:mode,shops:selectedStores(),history:+val('history'),interval:+val('interval')}
 const {start,end}=$('#holidayDates').dataset
 p.holiday_start=start
 p.holiday_end=end
 if(automatic||start||end){
  if(c.automatic===undefined)return alert('Restart POD Sentinel to enable automatic holiday dates.')
  if(!p.holiday_start||!p.holiday_end||p.holiday_end<p.holiday_start){
   $('#message').textContent='Choose both dates with the end on or after the start.'
   return alert($('#message').textContent)
  }
 }
 for(const k of ['company','format','zone'])p[k]=val(k)
 for(const k of ['normal','holiday'])p[k]=c[k].map((_,i)=>+val(k+i))
 await api('settings',p)
 }else await api(act,act==='connect'?{token:val('token')}:{})
 if(['delete','restore'].includes(act))$('#undoNotice')?.remove()
 await load();$('#message').textContent=act==='connect'?'Connection verified. Select shops and save settings.':act==='save'?'Settings saved. Refresh to import orders.':'Completed.'
 }finally{el.disabled=false;window.scrollTo(0,0)}
}
load()
setInterval(async()=>{
 if(!D)return
 const s=await api('state')
 if((busy||s.last!==D.last||D.windowDay!==day(Date.now()))&&!s.progress&&page!==8&&!modal.open)await load()
 else if(s.progress||busy||s.error!==D.error)statusBar(s)
},2500)
