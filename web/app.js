const $=q=>document.querySelector(q), view=$('section'), modal=$('dialog')
function backdropDialog(event){
 const dialog=event.target
 if(!(dialog instanceof HTMLDialogElement)||!dialog.open)return null
 const {left,right,top,bottom}=dialog.getBoundingClientRect()
 return event.clientX<left||event.clientX>right||event.clientY<top||event.clientY>bottom?dialog:null
}
// Require both ends of the click outside so dragging text won't close a form.
let backdropStart=null
document.addEventListener('pointerdown',e=>{backdropStart=backdropDialog(e)},true)
document.addEventListener('click',e=>{
 const dialog=backdropDialog(e)
 const dismiss=dialog&&dialog===backdropStart
 backdropStart=null
 if(!dismiss)return
 e.stopPropagation()
 if(dialog.dispatchEvent(new Event('cancel',{cancelable:true})))dialog.close()
},true)
const esc=x=>String(x??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
const pages=['Dashboard','All Issues','Production Overdue','Production Warnings','Alert History','Follow-Up Manager','Provider Analytics','Help & User Guide','Settings','About','Shipping Warnings','Shipping Exceptions']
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
let refreshAt=0,refreshTimer
function refreshButton(){
 clearTimeout(refreshTimer)
 const button=$('#sync')
 const seconds=Math.max(0,Math.ceil((refreshAt-Date.now())/1000))
 button.disabled=!D||busy||seconds>0
 button.textContent=busy?'Syncing…':seconds?'Refresh in '+Math.floor(seconds/60)+':'+String(seconds%60).padStart(2,'0'):'↻ Refresh'
 if(seconds&&!busy)refreshTimer=setTimeout(refreshButton,1000)
}
function statusBar(s){
 busy=!!s.progress
 refreshAt=Date.parse(s.refreshAt)||0
 refreshButton()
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
const issueFilters={1:o=>o.attention,2:productionOverdue,3:productionWarning,10:o=>o.shippingWarning,11:o=>o.shippingIssue}
let issueCounts={}
const dueNotice=document.createElement('div')
dueNotice.id='dueNotice'
dueNotice.hidden=true
dueNotice.innerHTML='<div role="status"><strong></strong><span></span></div><button data-page="5">View</button><button id="dismissDue">Dismiss</button>'
$('main').prepend(dueNotice)
const dismissedDue=new Set()
const duePrefix='pod-sentinel.followup.'
function dueKey(row){return duePrefix+JSON.stringify([row.k,row.added,row.due])}
function isDismissed(row){
 if(row.reminderCleared)return true
 const key=dueKey(row)
 if(dismissedDue.has(key))return true
 try{return localStorage.getItem(key)==='1'}catch{return false}
}
function updateDueNotice(){
 if(!D)return
 const today=day(Date.now())
 const pending=c.followup_reminders===false?[]:(D.followups||[]).filter(row=>row.due&&row.due<=today&&!isDismissed(row))
 dueNotice.hidden=!pending.length
 if(!pending.length)return
 const row=pending[0]
 const title=row.due===today?'Follow-up due today':'Overdue follow-up'
 const label=row.shopify||(row.num?'Printify '+row.num:row.customer||'Manual follow-up')
 const text=label+' · '+new Date(row.due+'T00:00:00Z').toLocaleDateString(c.format,{timeZone:'UTC'})+
  (pending.length>1?' · +'+(pending.length-1)+' more':'')
 const heading=dueNotice.querySelector('strong'),detail=dueNotice.querySelector('span')
 if(heading.textContent!==title)heading.textContent=title
 if(detail.textContent!==text)detail.textContent=text
 dueNotice.querySelector('#dismissDue').onclick=()=>{
  const key=dueKey(row)
  dismissedDue.add(key)
  try{localStorage.setItem(key,'1')}catch{}
  updateDueNotice()
 }
}
window.addEventListener('storage',e=>{if(e.key?.startsWith(duePrefix))updateDueNotice()})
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
 tracking:list(o.ships,'number').join(', '),level,attention:!!level,shippingIssue:['Confirmed · Shipping issue','Confirmed · Return to sender'].some(l=>['open','acknowledge'].includes(o.alerts[l])),shippingWarning:labels.some(l=>l.startsWith('Inferred ·')&&['open','acknowledge'].includes(o.alerts[l])),
 alert:labels.map(l=>l+' ('+o.alerts[l]+')').join(', ')}
 })
 issueCounts=Object.fromEntries(Object.entries(issueFilters).map(([id,match])=>[id,orders.filter(match).length]))
 issueCounts[5]=D.followups?.length??0
 updateDueNotice()
 statusBar(D)
 if(keepSettings&&page===8)renderNav()
 else render()
}
function go(n){
 page=n
 sort=null
 offset=0
 history.replaceState(history.state,'',location.pathname+location.search+pageLinks[n])
 render()
}
const issueCategories=[3,2,10,11]
function renderNav(){
 const navButton=i=>{
  const badge=i in issueCounts?'<span class="issue-count'+(issueCounts[i]===0?' zero':'')+'">'+issueCounts[i]+'</span>':''
  return '<button title="'+pages[i]+'" class="'+(page===i?'selected':'')+'" data-page="'+i+'"><b>'+['⊞','▤','⚙','△','↶','◎','▥','?','☷','ⓘ','◷','⚠'][i]+'</b><span>'+pages[i]+'</span>'+badge+'</button>'
 }
 $('nav').innerHTML=navButton(0)+navButton(1)+
  '<div class="issue-links" role="group" aria-label="Issue categories">'+issueCategories.map(navButton).join('')+'</div>'+
  [4,5,6,8,7,9].map(navButton).join('')
}
const guideTopics=[
 ['Getting Started',
  'Open Settings and connect your Printify store. Select Save all settings at the bottom right, then Refresh in the header. Check the last sync time before reviewing orders.',
  'Start each day with Immediate attention on the Dashboard, then check Follow-Up Manager for customers due today.'],
 ['Connecting Printify',
  'In Settings, under Printify access, choose Create a Printify API token. You can also go to Account & Help → Connections in Printify.',
  'Select only shops.read, orders.read, catalog.read and print_providers.read. Paste the token into Personal access token and choose Test & save token. Select your store and save all settings.',
  'Keep your token private. POD Sentinel stores it in Windows Credential Manager or macOS Keychain.'],
 ['Understanding the Dashboard',
  'The top bar summarizes orders in your import window. Counts can overlap because Shipped includes delivered orders. Orders with issues shows the share of all imported orders in the window with an active issue. Select an issue card to see the orders behind its count.',
  'Estimated Completion Time adds three averages. Processing runs from order placement to production start, production runs to fulfillment, and shipping runs from fulfillment to final confirmed delivery. Hover over the estimate to see each average and its order count.',
  'Each stage counts if it finished during the selected period, even if it began earlier. Times include weekends. A dash means a stage has no data. Ongoing delays only affect the estimate once that stage finishes.',
  'Immediate attention shows urgent issues. For a wider search, open All Issues and enter an order number in Find orders. This includes orders without issues in the import window. Clear the search to return to active issues.'],
 ['Managing Alerts',
  'Click an order row to see the issue and affected items. Acknowledge keeps the alert visible and marks it as reviewed. Snooze hides it for 24 hours.',
  'Dismiss an alert you can ignore. Resolve one you have handled. Use Undo right away or open Alert History and select Restore. The issue returns to All Issues if it still applies.',
  'Permanently Delete removes selected history entries. You cannot restore them individually afterward. Rebuilding alerts can flag the same orders again. These actions leave Printify orders unchanged.'],
 ['Estimated Delivery',
  'Shipping warnings, shipping exceptions and linked follow-ups show the first delivery estimate POD Sentinel receives from Printify. It may differ from the original promise. Open the order to see individual items.',
  'Red shows calendar days past due without confirmed delivery. Amber means due today. Green means upcoming. Estimates are optional and do not change your alert thresholds or follow-up date.'],
 ['Production and Shipping Thresholds',
  'Settings → Monitoring has independent production and shipping limits for US, Extended Transit US Destinations and International orders. The same Normal or Holiday profile applies to every group. Save all settings to keep changes.',
  'Alaska, Hawaii, Puerto Rico, Guam, the U.S. Virgin Islands, American Samoa and the Northern Mariana Islands use Extended Transit US. Orders without a known destination use US thresholds. Refresh to classify previously imported orders.',
  'In Settings, adjust Warning, Overdue and Severe for production. These measure time in production. If the start date is missing, check the order age estimate.',
  'Shipping warning and Extended count days since fulfillment while delivery remains unconfirmed. Shipping Exceptions include shipping issues and returns to sender reported by Printify. Use the tracking link to check the latest carrier updates.'],
 ['Holiday Profile',
  'In Settings, choose Normal or Holiday manually, or enable Switch to Holiday profile automatically. Select the first and last dates on the calendar and save the range. Save all settings.',
  'The range repeats every year and includes both dates. Normal resumes the next day. Reset clears the dates and turns off automatic switching.'],
 ['Follow-Up Manager',
  'Choose Clear reminder under a due or overdue date to keep the follow-up open without further reminders. The date remains visible. Edit the follow-up and set a different date to schedule a new reminder.',
  'In Add Manual Follow-Up, enter either the Shopify or Printify order number. An exact match in the selected store fills the other number and customer name when available, then checks Printify for an email address. You can still enter details manually.',
  'Open an order and choose Add to Follow-Up. For other customers, choose Add Manual Follow-Up in the manager. Enter notes, choose a priority and set a follow-up date for a reminder. Save the entry.',
  'High priority comes first. Click the exclamation point beside an entry to mark it important in red. Click again to remove the mark. The change saves immediately and keeps the same priority. Choose Edit to update an entry. Open in Printify takes you to the matched order in a new tab. Tracking links appear under the order number when available, with separate links for split shipments.',
  'After contacting Printify Support, check Printify ticket submitted. It saves immediately. Adjust the date for an earlier ticket. Select Complete when finished. Follow-ups stay on the list beyond the import window until you complete them.'],
 ['Provider Analytics',
  'Use the graph to compare average production times by provider over the selected period. Small samples can make averages fluctuate.',
  'Average Production Days measures time from production start to fulfillment for completed items. Average Shipping Days measures time from fulfillment to confirmed delivery, including any wait for pickup.',
  'Average Total Days starts when the order is placed and ends at confirmed delivery. It includes time on hold before production, so it can exceed production and shipping days combined. Shipping and total averages count each delivered package once per matched provider when the required dates are available.',
  'Routed-Unknown means the provider name is unavailable. The number in parentheses identifies the provider.'],
 ['Desktop Notifications',
  'When a follow-up is due, a reminder stays at the top of the page. View opens Follow-Up Manager. Dismiss hides only that reminder in this browser and leaves the follow-up open. A new due date gets a new reminder. Use the Follow-up reminders switch to control both header and desktop reminders.',
  'Turn Desktop notifications on or off in Settings → Preferences and save. To control due-date reminders separately, use Follow-up reminders in Follow-Up Manager.',
  'Close just the browser window to keep monitoring and receiving notifications. On Windows, reopen the dashboard from the tray icon or shortcut. Exit POD Sentinel stops monitoring.'],
 ['Settings and Preferences',
  'The import window covers orders created within the selected number of days. Set the sync interval to 0 for manual refresh. Check your time zone and date format, then save all settings. Use the sun or moon in the header to change appearance.',
  'To enable Shopify links, open Shopify Admin Home. For admin.shopify.com/store/example-shop enter example-shop in Shopify store handle beside the matching Printify store. Save all settings.'],
 ['Troubleshooting',
  'Missing an order? Check the selected store, import window and last sync. Clear filters in All Issues and search by order number. Check Alert History for dismissed or resolved issues.',
  'If the dashboard says Failed to fetch, reopen POD Sentinel from its shortcut. If sync fails, check your internet connection and test the token in Settings. If notifications are missing, check the app switches and your computer’s notification settings.'],
 ['Frequently Asked Questions',
  'Does POD Sentinel change orders? Printify access is read-only. Use Open in Printify to manage an order or Printify Support to ask for help.',
  'Does adding a follow-up email the customer? No. You send the message yourself.',
  'Can I share a CSV? Review it first. Use Exclude identifying fields where available. Follow-up exports include customer names, email addresses and notes.']
]
function aboutPage(){
 view.oninput=null
 view.innerHTML=`<article class="panel about">
  <div class="about-brand">
   <img src="logo.svg" alt="" width="64" height="64">
   <div><h2>POD Sentinel <span>Version 1.2.0</span></h2>
   <strong>Order Monitoring for Printify</strong></div>
  </div>
  <p class="about-tagline"><em>Find problems before your customers do.</em></p>
  <p>POD Sentinel is a proactive order monitoring application designed to help print-on-demand merchants identify potential production and shipping issues before they become customer service problems.</p>
  <p>By retrieving the latest available data directly from Printify with every sync, POD Sentinel helps you stay ahead of fulfillment delays, shipping issues, and order irregularities — allowing you to take action before your customers have to reach out.</p>
  <p>No vanity metrics. No unnecessary clutter. Just actionable information that helps you solve real problems, improve customer satisfaction, and protect your brand's reputation.</p>
  <strong>Built for POD merchants, by a POD merchant.</strong>
  <h3>API Access &amp; Security</h3>
  <p>POD Sentinel uses the Printify API with read-only access. It monitors your order data without modifying your orders, products, or store settings.</p>
  <h3>Disclaimer</h3>
  <p>POD Sentinel is an independently developed application and is not affiliated with, endorsed by, or sponsored by Printify.</p>
 </article>`
}
function guidePage(){
 view.oninput=null
 if($('#guideSearch'))return
 view.innerHTML='<section class="panel guide"><label for="guideSearch">Search the guide</label>'+
  '<input type="search" id="guideSearch" placeholder="Try tracking, token or reminders"><p class="muted" role="status"></p>'+
  guideTopics.map(([title,...paragraphs])=>'<details><summary>'+esc(title)+'</summary>'+
   paragraphs.map(text=>'<p>'+esc(text)+'</p>').join('')+'</details>').join('')+'</section>'
 const search=$('#guideSearch'),topics=[...view.querySelectorAll('details')]
 const words=text=>text.toLowerCase().split(/[\s-]+/).filter(Boolean)
 const index=guideTopics.map(topic=>words(topic.join(' ')).join(' '))
 let previous
 search.oninput=()=>{
  const terms=words(search.value)
  if(terms.length&&!previous)previous=topics.map(topic=>topic.open)
  let count=0
  topics.forEach((topic,i)=>{
   topic.hidden=!terms.every(term=>index[i].includes(term))
   topic.open=terms.length?!topic.hidden:!!previous?.[i]
   if(!topic.hidden)count++
  })
  if(!terms.length)previous=null
  view.querySelector('[role="status"]').textContent=!terms.length?'Select a topic to expand it.':
   count?count+(count===1?' matching topic':' matching topics'):'No matching topics. Try fewer words or clear the search.'
 }
 search.oninput()
}
const printifySupportUrl='https://help.printify.com/hc/en-us/requests/new'
function render(){
 $('h1').textContent=pages[page]
 renderNav()
 if(!page)return dashboard()
 if(page===4)return alertHistory()
 if(page===5)return followupPage()
 if(page===7)return guidePage()
 if(page===8)return settings()
 if(page===9)return aboutPage()
 view.oninput=null
 if(page===6){
  view.innerHTML='<div id="results"></div>'
  analytics();return
 }
 const filters=page===1?'<label>Search<input id="search" type="search" placeholder="Search all orders"></label>'+input('from','Created from','date')+input('to','Through','date')+providerFilter()+
  select('status',['All',...new Set(orders.map(o=>o.status))],'Status'):''
 const actions='<div class="bar"><label><span><input type="checkbox" id="private" checked> Exclude identifying fields</span></label>'+button('csv','Export CSV')+'</div>'
 view.innerHTML=(page===11?'<p>Orders with a shipping issue or return to sender reported by Printify on at least one item. Each order is counted once.</p>':page===10?'<p>Delivery remains unconfirmed past the shipping warning for the order’s destination. Days count from fulfillment. See Shipping exceptions for issues reported by Printify. Open an order and select Track to check the carrier.</p>':'')+(filters?panel('Find orders','<p>Search all orders within your import window, including those without issues. Clear the search to show only active issues.</p>'+filters+actions):actions)+'<div id="results"></div>'
 if(page===1)view.oninput=()=>{offset=0;results()}
 results()
}
const cols={num:'Order',days:'Production days',customer:'Customer',store:'Store',product:'Product',qty:'Qty',provider:'Print provider',created:'Created',status:'Status',finish:'Fulfilled',carrier:'Carrier',tracking:'Tracking',alert:'Alerts'}
const ticketDate=o=>o.ticket&&o.ticket_date?new Date(o.ticket_date+'T00:00:00Z').toLocaleDateString(c.format,{timeZone:'UTC'}):''
const ticketText=o=>'Printify ticket submitted<small class="ticket-date">'+esc(ticketDate(o))+'</small>'
const ticketBadge=o=>o.ticket?'<span class="ticket-badge">'+ticketText(o)+'</span>':''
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
function estimateText(order,index=-1){
 const today=day(Date.now())
 const values=new Set()
 order.items.forEach((item,i)=>{
  if(index>=0&&index!==i||!item.estimate||['canceled','cancelled'].includes(item.status))return
  const due=item.estimate
  const dateLabel=new Date(due+'T00:00:00Z').toLocaleDateString(c.format,{timeZone:'UTC'})
  const linked=order.ships.filter(s=>s.ids&&item.id&&s.ids.split(',').includes(String(item.id)))
  const shipments=linked.length?linked:order.ships
  const uncertain=!linked.length&&shipments.some(s=>s.delivered)&&shipments.some(s=>!s.delivered)
  const closed=order.delivered||item.status==='delivered'||['canceled','cancelled'].includes(order.status)||
   (shipments.length&&shipments.every(s=>s.delivered))
  const days=(Date.parse(today)-Date.parse(due))/86400000
  const style=closed||uncertain?'':days>0?'late':days===0?'today':'upcoming'
  const note=style==='late'?' · '+days+(days===1?' day':' days')+' past due':style==='today'?' · Due today':''
  values.add('<span class="delivery-estimate '+style+'" title="First delivery estimate received from Printify">Est. delivery '+esc(dateLabel)+note+'</span>')
 })
 return [...values].join('')
}
const estimateQueue=new Map()
let checkingEstimates=false
async function checkEstimates(){
 if(checkingEstimates)return
 checkingEstimates=true
 try{
  while(estimateQueue.size){
   const [key,o]=estimateQueue.entries().next().value
   estimateQueue.delete(key)
   const nodes=()=>[...document.querySelectorAll('[data-estimate]')].filter(el=>el.dataset.estimate===key)
   if(!nodes().length||!o.items.some(i=>!i.estimate))continue
   try{
    const result=await api('delivery-estimate',{k:key})
    for(const [idx,item] of o.items.entries()){
     item.estimate ||= result.estimates[String(item.id||'index:'+idx)]
    }
   }catch{ /* Missing estimates must never block order actions. */ }
   for(const node of nodes())node.innerHTML=estimateText(o,Number(node.dataset.item))||'Est. delivery unavailable'
  }
 }finally{checkingEstimates=false}
}
function deliveryBlock(o,index=-1){
 if(!o.items?.length)return ''
 const existing=estimateText(o,index)
 const missing=index<0?o.items.some(i=>!i.estimate):!o.items[index].estimate
 if(missing){
  estimateQueue.set(o.k,o)
  queueMicrotask(checkEstimates)
 }
 return '<div class="estimate-block" data-estimate="'+esc(o.k)+'" data-item="'+index+'">'+(existing||'Checking delivery estimate…')+'</div>'
}
function shippingInfo(o){
 return ticketBadge(o)+trackingLinks(o)+(o.shippingIssue||o.shippingWarning?deliveryBlock(o):'')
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
 const productionPage=page===2||page===3
 const heading=k=>productionPage&&k==='created'?'Order Date':cols[k]
 const value=(o,k)=>productionPage&&k==='created'&&o.created
  ?new Date(o.created).toLocaleDateString(c.format,{timeZone:c.zone})
  :k==='num'?orderNumbers(o):cell(o,k)
 if(!rows.length)return '<p>No matching orders.</p>'
 return '<table><thead><tr><th scope="col" class="row-index">#</th>'+keys.map(k=>'<th '+(sortable?'data-sort="'+k+'"':'')+'>'+heading(k)+(sortable&&k===sort?(dir>0?' ↑':' ↓'):'')+'</th>').join('')+'</tr></thead><tbody>'+rows.map((o,index)=>'<tr class="'+o.level+'" data-k="'+esc(o.k)+'">'+rowNumber(index+(sortable?offset:0))+keys.map(k=>'<td>'+(k==='num'&&o.level?'<b class="priority">'+o.level+'</b>':'')+'<span class="'+(k==='status'?'badge':k==='alert'?'warn':'')+'">'+(k==='alert'?esc(cell(o,k)).replaceAll('(acknowledge)',acknowledged):esc(value(o,k)))+'</span>'+(k==='num'?shippingInfo(o):'')+(k==='num'&&o.level?'<div class="row-reasons">'+activeReasons(o)+'</div>':'')+'</td>').join('')+'</tr>').join('')+'</tbody></table>'
}
function range(o,a,b){const d=day(o.created);return (!val(a)||d>=val(a))&&(!val(b)||d<=val(b))}
function productionWarning(o){
 return ['open','acknowledge'].includes(o.alerts['Production · warning'])
}
function productionOverdue(o){
 return ['Production · overdue','Production · severe'].some(label=>['open','acknowledge'].includes(o.alerts[label]))
}
function results(){
 const q=page===1?val('search').trim().toLowerCase():''
 filtered=q?orders:orders.filter(issueFilters[page])
 if(page===1){
  filtered=filtered.filter(o=>range(o,'from','to')&&
   (!q||orderNumbers(o).toLowerCase().includes(q)||Object.keys(cols).some(k=>String(o[k]).toLowerCase().includes(q)))&&
   (val('status')==='All'||o.status===val('status'))&&
   (val('provider')==='All'||list(o.items,'provider').includes(val('provider'))))
 }
 filtered.sort(sort?(a,b)=>dir*String(a[sort]??'').localeCompare(String(b[sort]??''),undefined,{numeric:true}):urgencyFirst)
 const visibleColumns=Object.keys(cols).filter(k=>k!=='store'
  && !([10,11].includes(page) && k==='days')
  && !([10,11].includes(page) && k==='provider'))
 if(page===2||page===3){
  visibleColumns.splice(visibleColumns.indexOf('created'),1)
  visibleColumns.splice(1,0,'created')
 }
 const pagesNeeded=Math.ceil(filtered.length/50)
 offset=Math.min(offset,Math.max(0,pagesNeeded-1)*50)
 const pageLabel=pagesNeeded>1?' · page '+(1+offset/50):''
 const controls=pagesNeeded>1?button('prev','Previous')+button('next','Next'):''
 $('#results').innerHTML=panel((q?'All orders in window · ':'')+filtered.length+' orders'+pageLabel,table(filtered.slice(offset,offset+50),visibleColumns,true)+controls)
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
function deliverySamples(order,groups,dates){
 // Compare local dates so a daylight-saving transition still counts as one day.
 function elapsed(start,end){
  if(!Number.isFinite(start)||start>end)return null
  const a=Date.parse(dates.format(start)),b=Date.parse(dates.format(end))
  const days=(b-a)/86400000
  if(!c.business)return days
  let count=Math.floor(days/7)*5
  const weekday=new Date(a).getUTCDay()
  for(let i=1;i<=days%7;i++)if((weekday+i-1)%7<5)count++
  return count
 }
 for(const shipment of order.ships){
  const end=Date.parse(shipment.delivered)
  if(!Number.isFinite(end))continue
  const ids=new Set(String(shipment.ids||'').split(',').filter(Boolean))
  const items=ids.size?order.items.filter(i=>i.id!=null&&ids.has(String(i.id))):order.items
  if(!items.length||(!ids.size&&new Set(items.map(i=>i.provider)).size!==1))continue
  const total=elapsed(Date.parse(order.created),end)
  for(const provider of list(items,'provider')){
   const group=groups.get(provider)
   if(!group)continue
   // Count a package once per provider, even when it contains several items.
   const finishes=items.filter(i=>i.provider===provider).map(i=>Date.parse(i.finish)).filter(Number.isFinite)
   const start=finishes.length&&(ids.size||order.ships.length===1)?Math.max(...finishes):Date.parse(order.finish)
   const shipping=elapsed(start,end)
   if(shipping!=null)group.shipping.push(shipping)
   if(total!=null)group.total.push(total)
  }
 }
}
function stats(rows,id='All',includeProducts=true){
 const groups=new Map()
 const dates=new Intl.DateTimeFormat('sv-SE',{timeZone:c.zone})
 for(const o of rows){
  for(const i of o.items){
   if(!i.provider||(id!=='All'&&id!==i.provider))continue
   if(!groups.has(i.provider))groups.set(i.provider,{count:new Set(),qty:0,d:[],overdue:0,back:0,shipping:[],total:[]})
   const g=groups.get(i.provider);g.count.add(o.k)
   if(i.status==='fulfilled'||i.finish)g.qty+=i.qty
   if(i.status==='in-production')g.back+=i.qty
   if(i.duration!=null){
    g.d.push(i.duration)
    if(i.duration>=(o.overdueDays??c[c.profile][1]))g.overdue++
   }
  }
  deliverySamples(o,groups,dates)
 }
 if(!groups.size)return '<p>No provider records for this selection.</p>'
 return (includeProducts?productionComparison(rows,id):'')+'<table><tr><th class="row-index">#</th>'+['Print provider','Orders','Fulfilled units','Units in Production','Production Samples','Average Production Days','Average Shipping Days','Average Total Days','Overdue %'].map(s=>'<th>'+s+'</th>').join('')+'</tr>'+[...groups].map(([id,g],index)=>{
 const d=g.d,n=d.length
 return '<tr>'+rowNumber(index)+'<td><b>'+esc(providerLabel({provider:id}))+'</b></td>'+[g.count.size,g.qty,g.back,n,mean(d),mean(g.shipping),mean(g.total),n?(100*g.overdue/n).toFixed(1):'—'].map(x=>'<td>'+esc(x)+'</td>').join('')+'</tr>'
 }).join('')+'</table><p>All averages use '+(c.business?'business':'calendar')+' days. Production uses completed line items. Shipping measures fulfillment to confirmed delivery and can include time awaiting pickup. Total measures order placement to confirmed delivery. Each delivered package counts once per identified provider. A dash means no eligible samples.</p>'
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
 if(label==='Confirmed · Return to sender')return 'Return to sender · Printify'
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
const acknowledged='<b class="acknowledged">Acknowledged</b>'
function activeReasons(o){
  return Object.entries(o.alerts).filter(([,action])=>['open','acknowledge'].includes(action))
   .map(([label,action])=>'<div>'+esc(attentionReason(o,label))+(action==='acknowledge'?acknowledged:'')+'</div>').join('')
}
function attentionTable(rows){
 if(!rows.length)return '<p>No urgent orders.</p>'
 return '<table class="attention"><thead><tr><th scope="col" class="row-index">#</th><th>Order</th><th>Issue</th><th>Status</th></tr></thead><tbody>'+rows.map((o,index)=>{
  return '<tr class="'+o.level+'" data-k="'+esc(o.k)+'">'+rowNumber(index)+'<td><b class="priority">'+o.level+'</b>'+esc(orderNumbers(o))+shippingInfo(o)+'</td><td>'+activeReasons(o)+'</td><td><span class="badge">'+esc(o.status)+'</span></td></tr>'
 }).join('')+'</tbody></table>'
}
const destinations=[
 ['us','US Thresholds','Contiguous United States and Washington, DC. Also used when the destination is unavailable.'],
 ['extended_us','Extended Transit US Destinations','Alaska, Hawaii, Puerto Rico, Guam, U.S. Virgin Islands, American Samoa, Northern Mariana Islands and U.S. Minor Outlying Islands.'],
 ['international','International Thresholds','All other countries and territories.']
]
function destinationFields([key,title,hint]){
 const profiles=key==='us'?c:c[key]
 if(!profiles)return ''
 return '<div class="destination-group"><h3>'+title+'</h3><p>'+hint+'</p>'+
  ['normal','holiday'].map(mode=>thresholdFields(key,mode,profiles[mode])).join('')+'</div>'
}
function thresholdFields(key,mode,values){
 const profile=(key==='us'?'':key+'_')+mode
 const unit=c.business?'Business days':'Calendar days'
 const group=(title,from,labels,offset)=>
  '<fieldset><legend>'+title+'</legend><p>'+unit+' since '+from+'</p><div>'+
  labels.map((label,i)=>input(profile+(offset+i),label,'number',values[offset+i])).join('')+'</div></fieldset>'
 return '<h4>'+(mode==='normal'?'Normal profile':'Holiday profile')+'</h4><div class="thresholds">'+
  group('Production','production started',['Warning','Overdue','Severe'],0)+
  group('Shipping','Printify marked the order fulfilled',['Warning','Extended'],3)+'</div>'
}
function profilePicker(){
 const selected=c.manual_profile||c.profile
 return '<label class="auto-toggle"><input id="autoHoliday" type="checkbox" role="switch" aria-label="Switch to Holiday profile automatically" '+(c.automatic?'checked':'')+'>Switch to Holiday profile automatically <b id="autoState"></b></label>'+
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
 let [start,end]=c.holiday_window||[c.holiday_start||'',c.holiday_end||'']
 let edited=false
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
   await api('settings',{...c,holiday_start:clear?'':box.dataset.start,holiday_end:clear?'':box.dataset.end,automatic,profile})
   if(clear){
    start=end=''
    cursor=utc(today.slice(0,7)+'-01')
    $('#autoHoliday').checked=false
    $('#autoHoliday').onchange()
    draw()
   }
   await load(true)
   edited=false
   ;[start,end]=c.holiday_window||[c.holiday_start||'',c.holiday_end||'']
   cursor=utc((start||today).slice(0,7)+'-01')
   draw()
   feedback.textContent=clear?'Holiday dates cleared. Automatic switching is off.':'Holiday schedule saved.'
  }catch(e){feedback.textContent=e.message}
  finally{save.disabled=reset.disabled=false}
 }
 save.onclick=()=>saveSchedule(false)
 reset.onclick=()=>saveSchedule(true)
 function paint(){
  feedback.textContent=''
  // Keep the original dates when saving unrelated settings, including leap days.
  box.dataset.start=edited?start:c.holiday_start||''
  box.dataset.end=edited?end:c.holiday_end||''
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
   edited=true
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
 const name=(c.automatic?'Automatic · ':'')+(c.profile==='holiday'?'<b>Holiday profile</b>':'Normal profile')
 const rules=' · US production warning at '+warning+', overdue at '+overdue+', severe at '+severe+(c.business?' business days':' calendar days')
 return panel('Immediate attention ('+rows.length+')',
  '<div class="bar"><p>'+name+esc(rules)+'</p><button data-page="8">Edit profile</button>'+button('csv','Export CSV')+'</div>'+
  '<div class="attention-list">'+attentionTable(rows)+'</div>')
}
function completionEstimate(rows,zone,history,now=Date.now()){
 const dates=new Intl.DateTimeFormat('sv-SE',{timeZone:zone})
 const cutoff=new Date(Date.parse(dates.format(now))-(history-1)*86400000).toISOString().slice(0,10)
 const stages=['Processing','Production','Shipping'].map(label=>({label,total:0,count:0}))
 function record(stage,start,end){
  if(!Number.isFinite(start)||!Number.isFinite(end)||end<start||end>now||dates.format(end)<cutoff)return
  stages[stage].total+=(end-start)/86400000
  stages[stage].count++
 }
 for(const o of rows){
  if(['canceled','cancelled'].includes(o.status))continue
  const created=Date.parse(o.created),start=Date.parse(o.start),finish=Date.parse(o.finish)
  record(0,created,start)
  record(1,start,finish)
  if(o.delivered&&o.ships.length){
   // Measure through the last package, once per fully delivered order.
   record(2,finish,Math.max(...o.ships.map(s=>Date.parse(s.delivered))))
  }
 }
 const total=stages.reduce((sum,s)=>sum+s.total/s.count,0)
 const breakdown=stages.map(s=>s.label+': '+(s.count?(s.total/s.count).toFixed(1)+' days ('+s.count+' orders)':'No data'))
 return {
  value:Number.isFinite(total)?total.toFixed(1)+' days':'—',
  hint:['Stages completed in the past '+history+' days, including today',...breakdown,'Estimate includes weekends and uses unrounded averages.'].join('\n')
 }
}
function dashboard(){
 view.oninput=null
 const count=f=>orders.filter(f).length
 const issueRate=orders.length?(100*issueCounts[1]/orders.length).toFixed(1)+'%':'—'
 const estimate=completionEstimate(D.orders,c.zone,c.history)
 const overview=[['Active orders',count(o=>o.active)],['On hold',count(o=>o.waiting)],['In production',count(o=>o.prod)],['Shipped',count(o=>o.ships.length)],['Delivered',count(o=>o.delivered)],['Estimated Completion Time',estimate.value],['Orders with issues',issueRate]]
 const metrics=[1,...issueCategories].map(id=>[pages[id],issueCounts[id],id])
 view.innerHTML=(!c.shops.length?'<div class="hero bar"><div><h2>Connect your first shop</h2>Monitor orders with read-only Printify access.</div><button class="primary" data-page="8">Open settings →</button></div>':'')+
 '<dl class="overview" aria-label="Order overview">'+overview.map(([label,n])=>'<div><dt>'+label+'</dt><dd>'+n+'</dd></div>').join('')+'</dl>'+
 '<div class="grid">'+metrics.map(([s,n,p])=>'<button class="card" data-page="'+p+'">'+s+'<strong class="'+(n===0?'zero':'')+'">'+n+'</strong></button>').join('')+'</div>'+
 attentionPanel()
 $('.overview>div:nth-last-child(2)').title=estimate.hint
 $('.overview>div:last-child').title=issueCounts[1]+' of '+orders.length+' orders in this window currently have an issue. Each order counts once.'
}
function storePicker(ids,handles={...c.shopify_handles}){
 const rows=ids.length?ids:['']
 const picker=$('#stores')
 picker.innerHTML=rows.map((id,index)=>
  '<div class="bar"><label>Store'+(rows.length>1?' '+(index+1):'')+
  '<select class="shop" '+(!D.shops.length?'disabled':'')+'><option value="">'+
  (D.shops.length?'Select a store':'Test connection to load stores')+'</option>'+
  D.shops.map(s=>'<option value="'+s.id+'" '+(s.id===id?'selected':ids.includes(s.id)?'disabled':'')+'>'+esc(s.title)+'</option>').join('')+
  '</select></label>'+(id?'<label>Shopify store handle<input data-store-handle="'+id+'" aria-describedby="handleHelp" placeholder="my-store" value="'+esc(handles[id]||'')+'"></label>':'')+
  (rows.length>1?'<button data-remove="'+index+'">Remove</button>':'')+'</div>'
 ).join('')+(ids.length&&ids.length<D.shops.length&&!ids.includes('')?'<button id="addStore">+ Add another store</button>':'')
 if(ids.some(Boolean))picker.insertAdjacentHTML('beforeend',
  '<p id="handleHelp">Click Home in Shopify Admin. From your browser’s address bar, copy only the store handle after <code>/store/</code>, as highlighted below.<br>'+
  '<code>https://admin.shopify.com/store/<mark>my-store</mark></code></p>')
 picker.oninput=e=>{
  if(e.target.dataset.storeHandle)handles[e.target.dataset.storeHandle]=e.target.value
 }
 picker.onchange=e=>{if(e.target.matches('select'))storePicker(selectedStores(),handles)}
 picker.onclick=e=>{
  if(e.target.id==='addStore'){
   storePicker([...ids,''],handles)
   picker.querySelector('div:last-of-type select').focus()
  }else if(e.target.dataset.remove!==undefined){
   storePicker(ids.filter((_,i)=>i!==Number(e.target.dataset.remove)),handles)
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
 '<p>In Printify, go to <b>Account &amp; Help → Connections</b> to create a token. Select only these four read-only permissions for POD Sentinel. Leave all other permissions unchecked.</p>'+
 '<div class="bar token-scopes"><code>shops.read</code><code>orders.read</code><code>catalog.read</code><code>print_providers.read</code></div>'+
 '<a class="primary token-link" href="https://printify.com/app/account/api" target="_blank" rel="noopener noreferrer" aria-label="Create a Printify API token (opens in a new tab)">Create a Printify API token ↗</a>'+
 '<div class="token-row">'+input('token','Personal access token','password')+button('connect','Test & save token')+'</div><p>Leave blank to test the saved token. Saved in your operating system’s credential store.</p>'+
 '<div id="stores"></div>'+input('history','Import days','number',c.history)+select('interval',[0,15,30,60,120],'Sync minutes (0 manual)',c.interval))+
 panel('Monitoring',profilePicker()+
 '<p>One Holiday date range applies to all destinations. Save all settings to apply threshold changes.</p>'+
 destinations.map(destinationFields).join('')+'<p>If the production start is unavailable, alerts use the order creation date. Shipping alerts start at fulfillment and do not depend on carrier scans.</p>')+
 panel('Preferences',input('zone','IANA time zone','text',c.zone)+select('format',['en-US','en-GB','sv-SE'],'Date format',c.format)+input('company','Business name','text',c.company)+
  '<label class="auto-toggle"><input id="notifications" type="checkbox" role="switch" '+(c.notifications!==false?'checked':'')+'>Desktop notifications</label>'+
  '<p>Get notifications for new urgent issues and due follow-ups, even when the browser is closed.</p>'+
  (D.windowsStartup==='unavailable'?'<p>Windows startup settings are unavailable.</p>':
   typeof D.windowsStartup==='boolean'?'<label class="auto-toggle"><input id="windowsStartup" type="checkbox" role="switch" '+(D.windowsStartup?'checked':'')+'>Start POD Sentinel in the background when I sign in to Windows</label>'+
   '<p>The browser stays closed. Click the shield in the system tray to open the dashboard.</p>':''))+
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
  $('#holidayHint').textContent=on?'The Holiday profile repeats every year, including both selected days. Normal applies outside this range.':'Automatic switching is off. Turn it on to repeat the selected dates every year.'
 }
 $('#autoHoliday').onchange()
}
let current
const historyStates={dismiss:'Dismissed',resolve:'Resolved',snooze:'Snoozed'}
function historyRows(){
 return orders.flatMap(o=>Object.entries(o.alertHistory??o.alerts)
  .filter(([,action])=>Object.hasOwn(historyStates,action))
  .map(([label,action])=>({o,label,action,state:historyStates[action],current:o.alerts[label]===action})))
}
function alertHistory(){
 view.oninput=null
 const rows=historyRows()
 const help='<p>Use Alert History to review alerts you dismissed, resolved, or snoozed for orders in your import window. Select <b>Restore</b> to undo a decision. If the issue still applies, the alert returns to All Issues.</p>'
 const table=rows.length?'<table class="history-table"><thead><tr><th><input id="selectHistory" type="checkbox" aria-label="Select all alerts" title="Select all alerts"></th><th>#</th><th>Order</th><th>Issue</th><th>Decision</th><th>Action</th></tr></thead><tbody>'+
  rows.map(({o,label,state,current},i)=>'<tr data-k="'+esc(o.k)+'"><td class="history-check"><input type="checkbox" aria-label="Select alert '+(i+1)+' for '+esc(orderNumbers(o))+'"></td>'+rowNumber(i)+
   '<td>'+esc(orderNumbers(o))+ticketBadge(o)+'<br>'+esc(o.customer||'')+'</td><td>'+esc(label)+'<br><small>'+
   (current?esc(attentionReason(o,label)):'No longer active')+'</small></td><td><span class="badge">'+state+
   '</span></td><td>'+button('reopen-'+i,'Restore')+'</td></tr>').join('')+'</tbody></table>':
  '<p>No dismissed, resolved, or snoozed alerts in this window.</p>'
 view.innerHTML=panel('Saved alerts ('+rows.length+')',help+'<div class="bar"><button id="deleteHistory" disabled>Permanently Delete</button>'+button('historycsv','Export CSV')+
  '<output id="historyStatus" role="status"></output></div>'+table)
 if(!rows.length)return
 const all=$('#selectHistory'),remove=$('#deleteHistory'),checks=[...view.querySelectorAll('.history-check input')]
 function selection(){
  const count=checks.filter(box=>box.checked).length
  all.checked=count===rows.length
  all.indeterminate=count>0&&count<rows.length
  remove.disabled=!count
  $('#historyStatus').textContent=count?count+' selected':''
 }
 all.onchange=()=>{checks.forEach(box=>box.checked=all.checked);selection()}
 for(const box of checks){
  box.parentElement.onclick=e=>e.stopPropagation()
  box.onchange=selection
 }
 remove.onclick=async()=>{
  const entries=rows.filter((_,i)=>checks[i].checked).map(({o,label,action})=>({k:o.k,label,action}))
  if(!entries.length||!confirm('Permanently delete '+entries.length+' selected alert'+(entries.length===1?'':'s')+'?\n\nYou cannot restore these entries. The orders will stay intact. These alerts, including snoozed ones, will stay hidden unless you rebuild alerts.'))return
  remove.disabled=true
  try{
   await api('delete-history',{entries,confirm:true})
   $('#undoNotice')?.remove()
   await load()
   if(page===4)$('#historyStatus').textContent=entries.length+' deleted.'
  }catch(err){remove.disabled=false;error(err)}
 }
 view.querySelectorAll('[data-act^="reopen-"]').forEach((el,i)=>{
  el.onclick=async e=>{
   e.stopPropagation()
   const {o,label}=rows[i]
   el.disabled=true
   try{
    await api('action',{k:o.k,label,action:'open'})
    $('#undoNotice')?.remove()
    await load()
    const active=orders.find(row=>row.k===o.k)?.alerts[label]==='open'
    if(page===4)$('#historyStatus').textContent=orderNumbers(o)+(active?' restored in All Issues.':' decision cleared. This issue is no longer active.')
   }catch(err){el.disabled=false;error(err)}
  }
 })
}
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
 const actions={acknowledge:'Acknowledge',dismiss:'Dismiss',snooze:'Snooze 24h',resolve:'Resolve',open:'Restore'}
 return Object.entries(o.alerts).map(([label,state],i)=>{
  const buttons=Object.keys(actions).filter(key=>key!==state)
   .map(key=>button(key+'-'+i,actions[key])).join('')
  return '<p>'+esc(attentionReason(o,label))+' '+(state==='acknowledge'?acknowledged:'<b class="badge">'+esc(states[state])+'</b>')+'</p><div class="bar">'+buttons+'</div>'
 }).join('')||'No current alerts.'
}
function shopifyHandle(value){
 const raw=value.trim().toLowerCase()
 if(/^[a-z0-9-]+$/.test(raw))return raw
 const prefix='https://admin.shopify.com/store/'
 return raw.startsWith(prefix)?raw.slice(prefix.length).match(/^([a-z0-9-]+)(?:[/?#]|$)/)?.[1]||'':''
}
function shopifyLink(o,compact=false){
 if(!o.shopify)return ''
 const handle=c.shopify_handles?.[o.shop]
 if(!handle||!/^[a-z0-9-]+$/.test(handle))return compact?esc(o.shopify):'<button data-act="shopifySetup">Set up Shopify link</button>'
 const base='https://admin.shopify.com/store/'+handle+'/orders'
 const direct=/^\d+$/.test(o.shopify_id)
 const url=base+(direct?'/'+o.shopify_id:'?query='+encodeURIComponent(o.shopify))
 if(compact)return '<a href="'+url+'" target="_blank" rel="noopener noreferrer">'+esc(o.shopify)+' ↗</a>'
 return '<a class="primary" href="'+url+'" target="_blank" rel="noopener noreferrer">'+(direct?'Open in Shopify':'Search in Shopify')+' ↗</a>'
}
const followPriority=o=>'<label>Priority<select name="priority">'+options(['High','Normal','Low'],o?.priority||'Normal')+'</select></label>'
function followDate(o,today){
 if(!o.due)return '<span class="muted">Not set</span>'
 const due=new Date(o.due+'T00:00:00Z').toLocaleDateString(c.format,{timeZone:'UTC'})
 if(o.reminderCleared)return '<span class="muted" title="Reminder cleared">'+esc(due)+'</span>'
 const label=o.due<today?'Overdue':o.due===today?'Due today':''
 return '<b class="'+(o.due<today?'late':o.due===today?'today':'')+'">'+esc(due)+(label?'<br>'+label:'')+'</b>'+
  (label?'<button data-clear-reminder title="Keep this follow-up and silence its reminder">Clear reminder</button>':'')
}
function printifyOrderLink(order,style='primary',label='Open in Printify'){
 const [shopId,orderId]=order.k.split('/')
 if(!shopId||!orderId||shopId==='manual')return ''
 const url='https://printify.com/app/store/'+encodeURIComponent(shopId)+'/order/'+encodeURIComponent(orderId)
 return '<a class="'+style+'" href="'+esc(url)+'" target="_blank" rel="noopener noreferrer">'+esc(label)+' ↗</a>'
}
function followupPage(){
 view.oninput=null
 if(!D.followups){view.innerHTML=panel('Follow-Up Manager','Restart POD Sentinel to enable follow-ups.');return}
 const rows=D.followups
 const linkedOrders=new Map(rows.map(row=>[row.k,[]]))
 const packages=new Map(rows.map(row=>[row.k,new Map()]))
 for(const order of D.orders){
  const links=packages.get(order.followup_key||order.k)
  if(links)linkedOrders.get(order.followup_key||order.k).push(order)
  if(links)for(const shipment of order.ships||[]){
   if(shipment.url)links.set(shipment.url,shipment)
  }
 }
 const today=day(Date.now())
 const html=rows.map((o,i)=>'<tr><td class="row-index">'+(i+1)+
  '<button class="follow-important" aria-label="Important follow-up '+(i+1)+'" aria-pressed="'+!!o.important+'" title="'+(o.important?'Remove important mark':'Mark as important')+'">!</button></td>'+
  '<td>'+(o.shopify?shopifyLink(o,true)+'<br>':'')+(o.num?'Printify '+esc(o.num):'')+(o.manual?'<small>Manual</small>':'')+
  linkedOrders.get(o.k).map((order,i,list)=>printifyOrderLink(order,'follow-printify','Open in Printify'+(list.length>1?' · '+(order.num||i+1):''))).join('')+
  trackingLinks({ships:[...packages.get(o.k).values()]})+followPriority(o)+'</td><td>'+esc(o.customer||'—')+'</td>'+
  '<td>'+esc(o.email||'—')+(o.email?'<br><button data-copy-email>Copy email</button>':'')+'</td>'+
  '<td><div class="follow-reason">'+esc(o.reason)+'</div>'+ticketBadge(o)+'<small class="follow-added">Added '+esc(new Date(o.added).toLocaleDateString(c.format,{timeZone:c.zone}))+'</small></td>'+
  '<td class="follow-dates">'+followDate(o,today)+linkedOrders.get(o.k).map(order=>deliveryBlock(order)).join('')+'</td>'+
  '<td><div class="follow-actions"><button data-edit-follow>Edit</button><button class="primary" data-resolve-follow>Complete</button></div></td></tr>').join('')
 view.innerHTML=panel('Outstanding follow-ups ('+rows.length+')',
  '<div class="bar"><button class="primary" id="manualFollow">+ Add Manual Follow-Up</button><button id="exportFollow" title="Includes customer names, emails and notes">Export CSV</button>'+
  '<label class="auto-toggle" id="reminderToggle"><input type="checkbox" role="switch" id="followReminders" aria-label="Follow-up reminders">Follow-up reminders <b></b></label></div>'+
  (c.notifications===false?'<p>To receive reminders, turn on Desktop notifications in Settings → Preferences.</p>':'')+
  '<p>Use Follow-Up Manager to track customers you need to contact. Add a follow-up from an order or create one manually, record the reason, and set a priority. Choose a follow-up date for a desktop reminder.</p>'+
  '<p>High priority first, then Normal and Low. Oldest first within each priority. Follow-ups stay here until you complete them, even outside your import window.</p>'+
  (rows.length?'<table class="follow-table"><thead><tr><th>#</th><th>Order</th><th>Customer</th><th>Email</th><th>Notes</th><th>Follow-up date</th><th>Action</th></tr></thead><tbody>'+html+'</tbody></table>':
  '<p>No outstanding follow-ups. Add one here or from an order.</p>'))
 const toggle=$('#followReminders'),status=$('#reminderToggle b')
 function showReminderState(){
  toggle.checked=c.followup_reminders!==false
  status.textContent=toggle.checked?'On':'Off'
 }
 showReminderState()
 toggle.onchange=async()=>{
  toggle.disabled=true
  try{
   await api('followup-reminders',{enabled:toggle.checked})
   c.followup_reminders=toggle.checked
   updateDueNotice()
  }catch(err){error(err)}
  finally{showReminderState();toggle.disabled=false}
 }
 $('#manualFollow').onclick=()=>followupForm({manual:true,shop:c.shops[0]})
 $('#exportFollow').onclick=()=>downloadCsv([
  ['Date added','Store','Source','Shopify order','Printify order','Customer','Email','Reason','Priority','Follow-up date','Printify ticket submitted'],
  ...rows.map(o=>[day(o.added),D.shops.find(s=>s.id===o.shop)?.title??o.shop??'',
   o.manual?'Manual':'Printify',o.shopify??'',o.num??'',o.customer??'',o.email??'',o.reason??'',o.priority||'Normal',o.due||'',o.ticket?'Yes':'No'])
 ],'customer-follow-ups.csv')
 view.querySelectorAll('.follow-table tbody tr').forEach((row,i)=>{
  const o=rows[i],copy=row.querySelector('[data-copy-email]')
  const clear=row.querySelector('[data-clear-reminder]')
  if(clear)clear.onclick=async()=>{
   clear.disabled=true
   try{
    await api('followup',{action:'clear-reminder',k:o.k,added:o.added,due:o.due})
    o.reminderCleared=true
    updateDueNotice()
    followupPage()
   }catch(err){clear.disabled=false;error(err)}
  }
  const mark=row.querySelector('.follow-important')
  mark.onclick=async()=>{
   const important=!o.important
   mark.disabled=true
   try{
    await api('followup',{action:'important',k:o.k,added:o.added,important})
    o.important=important
    mark.setAttribute('aria-pressed',String(important))
    mark.title=important?'Remove important mark':'Mark as important'
   }catch(err){error(err)}
   finally{mark.disabled=false}
  }
  if(copy)copy.onclick=async()=>{
   try{await navigator.clipboard.writeText(o.email);copy.textContent='Copied'}
   catch{error(new Error('Select the email address and copy it manually.'))}
  }
  row.querySelector('select[name=priority]').onchange=async e=>{
   const select=e.currentTarget
   select.disabled=true
   try{await api('followup',{action:'priority',k:o.k,added:o.added,priority:select.value});await load()}
   catch(err){select.value=o.priority||'Normal';select.disabled=false;error(err)}
  }
  row.querySelector('[data-edit-follow]').onclick=()=>followupForm(o,o)
  row.querySelector('[data-resolve-follow]').onclick=()=>confirmFollowup(o)
 })
}
function confirmFollowup(o){
 const dialog=document.createElement('dialog')
 dialog.id='completeDialog'
 dialog.setAttribute('aria-labelledby','completeTitle')
 const name=o.manual?[o.customer,o.shopify||o.num].filter(Boolean).join(' · '):orderNumbers(o)
 dialog.innerHTML='<h2 id="completeTitle">Complete follow-up?</h2><strong>'+esc(name)+'</strong>'+
  '<p>This permanently removes the follow-up. Orders and alerts stay unchanged.</p>'+
  '<div role="alert"></div><div class="bar"><button autofocus>Cancel</button><button class="primary">Complete</button></div>'
 const [cancel,submit]=dialog.querySelectorAll('button')
 cancel.onclick=()=>dialog.close()
 dialog.oncancel=e=>{if(submit.disabled)e.preventDefault()}
 dialog.onclose=()=>dialog.remove()
 submit.onclick=async()=>{
  cancel.disabled=submit.disabled=true
  submit.textContent='Completing…'
  const feedback=dialog.querySelector('[role=alert]')
  feedback.textContent=''
  try{
   await api('followup',{action:'resolve',k:o.k,added:o.added})
   await load()
   if(D.followups.some(row=>row.k===o.k))throw Error('This follow-up changed. Cancel and review the updated entry.')
   dialog.close()
   $('#message').textContent='Follow-up completed for '+name+'.'
  }catch(err){
   feedback.textContent=err.message||'Could not verify completion. Refresh the list and try again.'
   cancel.disabled=submit.disabled=false
   submit.textContent='Complete'
  }
 }
 document.body.append(dialog)
 dialog.showModal()
}
function ticketControls(o,field){
 return '<div class="ticket-controls"><label class="ticket-check"><input type="checkbox" '+field+' '+(o.ticket?'checked':'')+'>Printify ticket submitted</label>'+
  '<input type="date" class="ticket-calendar" title="Ticket submission date" aria-label="Ticket submission date" max="'+day(Date.now())+'" value="'+esc(o.ticket_date||'')+'" '+(o.ticket?'':'hidden')+'></div>'
}
function bindTicket(ticket,o,feedback,button,existing=null,instant=true){
 const calendar=ticket.closest('.ticket-controls').querySelector('.ticket-calendar')
 calendar.onfocus=()=>calendar.max=day(Date.now())
 ticket.onchange=calendar.onchange=async e=>{
  const checked=ticket.checked,editing=e.target===calendar
  if(editing&&!calendar.value){calendar.value=o.ticket_date||'';return}
  if(editing&&!calendar.checkValidity()){
   calendar.reportValidity()
   calendar.value=o.ticket_date||''
   feedback.textContent='Choose today or an earlier ticket date.'
   return
  }
  if(!instant){
   calendar.hidden=!checked
   if(!editing)calendar.value=checked?day(Date.now()):''
   o.ticket_date=calendar.value
   return
  }
  const payload={k:o.k,ticket:checked}
  if(editing)payload.ticket_date=calendar.value
  ticket.disabled=calendar.disabled=button.disabled=true
  feedback.textContent='Saving…'
  try{
   const saved=existing?await api('followup',{...payload,action:'ticket',added:o.added}):await api('order-ticket',payload)
   if(editing&&saved.ticket_date!==payload.ticket_date)throw Error('Restart POD Sentinel to edit ticket dates.')
   calendar.hidden=!checked
   calendar.value=saved.ticket_date||''
   feedback.textContent=editing?'Ticket date saved.':'Ticket status saved.'
   updateTicket(o.followup_key||o.k,checked,saved.ticket_date)
  }catch(err){
   ticket.checked=!!o.ticket
   calendar.value=o.ticket_date||''
   feedback.textContent='Not saved. '+err.message
  }finally{ticket.disabled=calendar.disabled=button.disabled=false}
 }
}
function updateTicket(key,checked,stamp){
 const state={ticket:checked,ticket_date:stamp}
 const linked=D.followups?.find(f=>f.k===key)
 if(linked)Object.assign(linked,state)
 const matches=row=>row&&(row.followup_key||row.k)===key
 for(const row of orders)if(matches(row))Object.assign(row,state)
 if(modal.open&&matches(current)){
  Object.assign(current,state)
  $('#orderTicket').checked=checked
  const calendar=modal.querySelector('.ticket-calendar')
  calendar.hidden=!checked
  calendar.value=stamp||''
  modal.querySelector('h2').innerHTML='Order '+esc(orderNumbers(current))+ticketBadge(current)
 }
 if(page===1)results()
 else render()
}
function bindOrderLookup(dialog,form,o,status){
 const {shopify,num,customer,email,shop}=form.elements
 const normalize=value=>String(value??'').trim().replace(/^#+/,'').trim().toLowerCase()
 const filled=new Set()
 let timer,revision=0,pending=false
 const submit=form.querySelector('[type=submit]')
 function checking(value){
  pending=value
  if(!o.k)submit.disabled=value
 }
 function lookup(changed){
  const request=++revision
  clearTimeout(timer)
  checking(false)
  if(filled.has(changed)&&changed.value.trim()){
   // Switching from one lookup field to the other starts a new search.
   const other=changed===num?shopify:num
   other.value=''
  }
  filled.delete(changed)
  for(const field of filled)field.value=''
  filled.clear()
  status.textContent=''
  const label=normalize(shopify.value),number=normalize(num.value)
  if(!label&&!number)return
  const store=shop?Number(shop.value):o.shop
  const matches=D.orders.filter(order=>order.shop===store&&
   (!label||normalize(order.shopify)===label)&&(!number||normalize(order.num)===number))
  if(matches.length!==1){
   status.textContent=matches.length?'Multiple matches. Enter the Printify number to narrow the search.':
    'No matching imported order in this store. You can still enter details manually.'
   return
  }
  const order=matches[0]
  function fill(field,value){
   if(!field.value.trim()&&value){field.value=value;filled.add(field)}
  }
  fill(shopify,order.shopify)
  fill(num,order.num)
  fill(customer,order.customer)
  if(email.value.trim()){status.textContent='Order matched. Check the email before saving.';return}
  status.textContent='Checking Printify for an email address…'
  checking(true)
  timer=setTimeout(async()=>{
   try{
    const result=await api('followup-email',{k:order.k})
    if(request!==revision||!dialog.open)return
    fill(email,result.email)
    status.textContent=email.value?'From Printify. Check the address before saving.':'No email provided. You can enter it manually.'
   }catch{
    if(request===revision&&dialog.open)status.textContent='Email unavailable. You can enter it manually.'
   }finally{if(request===revision)checking(false)}
  },350)
 }
 for(const field of [shopify,num])field.oninput=()=>lookup(field)
 if(shop)shop.onchange=()=>lookup(shop)
 customer.oninput=()=>filled.delete(customer)
 email.oninput=()=>{revision++;clearTimeout(timer);checking(false);filled.delete(email);status.textContent=''}
 dialog.addEventListener('close',()=>clearTimeout(timer))
 return ()=>pending
}
async function followupForm(source,existing){
 const o=existing||source
 const instantTicket=!!existing||!o.manual
 const dialog=document.createElement('dialog')
 dialog.className='follow-form'
 const storeField=o.manual&&!existing&&c.shops.length>1?'<label>Store<select name="shop">'+
  c.shops.map(id=>'<option value="'+id+'">'+esc(D.shops.find(s=>s.id===id)?.title||id)+'</option>').join('')+'</select></label>':''
 dialog.innerHTML='<h2>'+(existing?'Edit follow-up':o.manual?'Add Manual Follow-Up':'Add to Follow-Up')+'</h2>'+
  (o.manual?'':'<p>'+esc(orderNumbers(o))+'</p>')+
  '<form>'+storeField+
  (o.manual?'<div class="follow-numbers"><label>Shopify order number (optional)<input name="shopify" maxlength="100" placeholder="#1234" value="'+esc(o.shopify||'')+'"></label>'+
   '<label>Printify order number (optional)<input name="num" maxlength="100" placeholder="12345678.123" value="'+esc(o.num||'')+'"></label></div>':'')+
  '<label>Customer<input name="customer" '+(o.manual?'required ':'')+'maxlength="250" value="'+esc((existing||o).customer||'')+'"></label>'+
  '<label>Email (optional)<input name="email" type="email" maxlength="320" value="'+esc(existing?.email||'')+'"></label>'+
  '<small role="status"></small><div class="bar">'+followPriority(existing)+
  '<label>Follow-up date (optional)<input type="date" name="due" value="'+esc(existing?.due||'')+'"></label></div>'+
  '<label>Notes<textarea name="reason" required maxlength="4000" rows="4" autofocus placeholder="What needs follow-up?">'+esc(existing?.reason||'')+'</textarea></label>'+
  '<label class="ticket-check"><input type="checkbox" name="important" '+(existing?.important?'checked':'')+'><b class="important-symbol">!</b> Mark as important</label>'+
  ticketControls(o,'name="ticket"')+
  '<small class="ticket-status" role="status">'+(instantTicket?'Ticket status saves immediately.':'Ticket status saves when you add this manual follow-up.')+'</small>'+
  '<p role="alert"></p><div class="bar"><button type="button">Cancel</button><button class="primary" type="submit">'+(existing?'Save changes':'Add follow-up')+'</button></div></form>'
 document.body.append(dialog)
 const form=dialog.querySelector('form'),email=form.elements.email,status=form.querySelector('small')
 const checkingEmail=o.manual?bindOrderLookup(dialog,form,o,status):()=>false
 if(o.manual&&!existing){
  form.elements.reason.autofocus=false
  form.elements.shopify.autofocus=true
 }
 dialog.onclose=()=>dialog.remove()
 form.querySelector('[type=button]').onclick=()=>dialog.close()
 const ticket=form.elements.ticket,feedback=form.querySelector('.ticket-status')
 bindTicket(ticket,o,feedback,form.querySelector('[type=submit]'),existing,instantTicket)
 form.onsubmit=async e=>{
  e.preventDefault()
  const submit=form.querySelector('[type=submit]')
  if(submit.disabled||checkingEmail())return
  submit.disabled=true
  try{
   const fields=Object.fromEntries(new FormData(form))
   fields.important=form.elements.important.checked
   if(form.elements.ticket.checked&&!D.followupTickets&&!Object.hasOwn(existing||{},'ticket')){
    throw Error('Ticket status was not saved. Exit POD Sentinel with the red power button, reopen it and try again.')
   }
   if(instantTicket)delete fields.ticket
   else{
    fields.ticket=ticket.checked
    if(ticket.checked)fields.ticket_date=form.querySelector('.ticket-calendar').value
   }
   await api('followup',{...fields,manual:!!o.manual,shop:fields.shop?Number(fields.shop):o.shop,k:o.k,added:existing?.added,action:existing?'edit':'add'})
  }catch(err){form.querySelector('[role=alert]').textContent=err.message;submit.disabled=false;return}
  dialog.close()
  await load()
  if(modal.open&&current?.k===source.k){
   detail(source.k)
   $('#followStatus').textContent=existing?'Follow-up updated.':'Added to Follow-Up Manager.'
  }
 }
 dialog.showModal()
 if(!existing&&!o.manual){
  status.textContent='Checking Printify for an email address…'
  let edited=false
  email.oninput=()=>{edited=true;status.textContent=''}
  try{
   const result=await api('followup-email',{k:o.k})
   if(!edited&&dialog.open){
    email.value=result.email||''
    status.textContent=email.value?'From Printify. Check the address before saving.':'No email provided. You can enter it manually.'
   }
  }catch{if(!edited)status.textContent='Email unavailable. You can enter it manually.'}
 }
}
function detail(k){
 const o=current=orders.find(o=>o.k===k)
 modal.innerHTML='<button class="right" data-act="close">Close</button><h2>Order '+esc(orderNumbers(o))+ticketBadge(o)+'</h2>'+
 '<div class="order-actions">'+
 printifyOrderLink(o)+
 shopifyLink(o)+
 '<button class="primary" data-act="follow">'+(o.followup_key||D.followups?.some(f=>f.k===k)?'Edit Follow-Up':'+ Add to Follow-Up')+'</button></div>'+
 '<div class="printify-actions"><button data-act="copyPrintify" aria-live="polite">Copy Printify number</button>'+
 '<a href="'+printifySupportUrl+'" target="_blank" rel="noopener noreferrer">Printify Support ↗</a>'+
 ticketControls(o,'id="orderTicket"')+'</div><output id="followStatus" role="status"></output>'+
 (o.prod?'<p class="badge">'+(o.fallback?'Order age (production start unavailable)':'Days in production')+' · '+o.days+'</p>':'')+'<p>'+esc([o.customer,o.store,o.status].join(' · '))+'</p>'+
 '<p>Thresholds · '+(o.destination==='extended_us'?'Extended Transit US':o.destination==='international'?'International':'US')+' · '+(c.profile==='holiday'?'Holiday':'Normal')+'</p>Created '+date(o.created)+' · Production '+date(o.start)+' · Fulfilled '+date(o.finish)+
 panel('Alerts','<div id="alertControls">'+alertControls(o)+'</div><p id="alertFeedback" role="status"></p><details><summary>What do these buttons do?</summary><p>Acknowledge marks an alert as seen and keeps it visible. Snooze hides it for 24 hours. Dismiss hides it without marking it fixed. Resolve marks it handled. Restore returns it to All Issues. These changes stay in POD Sentinel.</p></details>')+
 panel('Items','<ol>'+o.items.map((i,index)=>'<li>'+esc([i.qty+' × '+i.title,providerLabel(i),i.status==='shipment_return_to_sender'?'Return to sender':i.status==='shipment_failure'?'Shipping issue':i.status].join(' · '))+'<br>Production '+date(i.start)+' · Fulfilled '+date(i.finish)+itemBenchmark(i)+trackingLinks(o,i)+deliveryBlock(o,index)+'</li>').join('')+'</ol>')+
 panel('Shipments',o.ships.map((s,i)=>'<p>'+esc([s.carrier,s.number].join(' '))+' · Delivered '+date(s.delivered)+' '+button('tracking-'+i,'Copy tracking')+(/^https?:\/\//i.test(s.url)?' <a target="_blank" rel="noopener noreferrer" href="'+esc(s.url)+'">Track ↗</a>':'')+'</p>').join('')||'None recorded')
 const ticket=$('#orderTicket'),feedback=$('#followStatus'),follow=modal.querySelector('[data-act="follow"]')
 bindTicket(ticket,o,feedback,follow)
 modal.showModal()
}
$('#menu').onclick=()=>document.body.classList.toggle('compact')
const exitDialog=$('#exitDialog')
$('#exitApp').onclick=()=>{
 exitDialog.querySelector('[role=alert]').textContent=''
 exitDialog.showModal()
}
$('#cancelExit').onclick=()=>exitDialog.close()
exitDialog.oncancel=e=>{if($('#confirmExit').disabled)e.preventDefault()}
$('#confirmExit').onclick=async()=>{
 $('#cancelExit').disabled=$('#confirmExit').disabled=true
 try{
  const result=await api('exit',{confirm:true})
  clearInterval(pollTimer)
  exitDialog.close()
  document.body.innerHTML='<main>'+panel('POD Sentinel is shutting down',
   '<p>'+(result.syncing?'The current sync will finish before shutdown. ':'')+'You can close this tab.</p>')+'</main>'
 }catch(err){
  exitDialog.querySelector('[role=alert]').textContent=err.message
  $('#cancelExit').disabled=$('#confirmExit').disabled=false
 }
}
$('#sync').onclick=async()=>{
 busy=true
 refreshButton()
 try{await api('sync',{});statusBar(await api('state'))}
 catch(err){busy=false;refreshButton();error(err)}
}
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
 return 'Current alerts restored. Restart POD Sentinel to enable full resets.'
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
 if(act==='follow'){
  if(!D.followups)return alert('Restart POD Sentinel to enable follow-ups.')
  return followupForm(current,D.followups.find(f=>f.k===(current.followup_key||current.k)))
 }
 if(act==='rebuild'){
  if(!confirm('Clear all dismissed, resolved, snoozed and acknowledged alerts for your saved stores and recalculate them? This reset cannot be undone with Undo. Orders and settings will be kept.'))return
  el.disabled=true
  try{
   const result=await rebuildAlerts()
   $('#undoNotice')?.remove()
   await load()
   go(0)
   window.scrollTo(0,0)
   if(refreshAt>Date.now()){
    alert(result+' You can refresh from Printify when the countdown ends.')
    return
   }
   await api('sync',{})
   statusBar({progress:'Syncing…',error:''})
   alert(result+' Refreshing from Printify…')
  }catch(e){alert(e.message)}finally{el.disabled=false}
  return
 }
 if(act==='copyPrintify'){
  const number=String(current.num)
  try{
   await navigator.clipboard.writeText(number)
   el.textContent='Copied!'
   setTimeout(()=>{el.textContent='Copy Printify number'},1800)
  }catch{prompt('Copy this Printify order number:',number)}
  return
 }
 if(act==='shopifySetup'){
  modal.close()
  go(8)
  view.querySelector('[data-store-handle="'+current.shop+'"]')?.focus()
  return
 }
 if(act==='csv')return csv()
 if(act==='historycsv')return downloadCsv([['Order created','Issue','Decision','Still active'],
  ...historyRows().map(({o,label,state,current})=>[day(o.created),label,state,current?'Yes':'No'])],'alert-history.csv')
 if(act==='prev'||act==='next'){offset=Math.max(0,offset+(act==='prev'?-50:offset+50<filtered.length?50:0));return results()}
 if(act==='tracking')return navigator.clipboard.writeText(current.ships[i].number||current.ships[i].url||'')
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
   feedback.textContent='Order data changed. Open the order again for the latest details.'
   return
  }
  current=updated
  controls.innerHTML=alertControls(updated)
  feedback.textContent=updated.alerts[label]===act?
   {acknowledge:'Marked as seen. Still in All Issues.',dismiss:'Dismissed. Select Restore to bring this alert back.',snooze:'Hidden for 24 hours.',resolve:'Marked as resolved. Select Restore to bring this alert back.',open:'Restored in All Issues.'}[act]:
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
 p.notifications=$('#notifications').checked
 p.shopify_handles={...c.shopify_handles}
 for(const field of view.querySelectorAll('[data-store-handle]')){
  const handle=shopifyHandle(field.value)
  if(field.value.trim()&&!handle){
   field.focus()
   return alert('Enter only the store handle from your Shopify Admin URL, for example my-store.')
  }
  if(handle)p.shopify_handles[field.dataset.storeHandle]=handle
  else delete p.shopify_handles[field.dataset.storeHandle]
 }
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
 const startup=$('#windowsStartup')
 if(startup&&startup.checked!==D.windowsStartup)p.windowsStartup=startup.checked
 for(const [key] of destinations){
  const prefix=key==='us'?'':key+'_'
  if(prefix&&!c[key])continue
  const target=prefix?(p[key]={}):p
  for(const mode of ['normal','holiday'])target[mode]=Array.from({length:5},(_,i)=>+val(prefix+mode+i))
 }
 await api('settings',p)
 }else await api(act,act==='connect'?{token:val('token')}:{})
 if(['delete','restore'].includes(act))$('#undoNotice')?.remove()
 await load();$('#message').textContent=act==='connect'?'Connection verified. Select shops and save settings.':act==='save'?'Settings saved. Refresh to import orders.':'Completed.'
 }finally{el.disabled=false;window.scrollTo(0,0)}
}
const pageLinks=['','#all-issues','#production-overdue','#production-warnings','#alert-history','#followups','#provider-analytics','#help','#settings','#about','#shipping-warnings','#shipping-exceptions']
page=Math.max(0,pageLinks.indexOf(location.hash))
refreshButton()
load()
const pollTimer=setInterval(async()=>{
 if(!D)return
 updateDueNotice()
 const s=await api('state')
 if((busy||s.last!==D.last||D.windowDay!==day(Date.now()))&&!s.progress&&page!==8&&!modal.open)await load()
 else if(s.progress||busy||s.error!==D.error||(Date.parse(s.refreshAt)||0)!==refreshAt)statusBar(s)
},2500)
