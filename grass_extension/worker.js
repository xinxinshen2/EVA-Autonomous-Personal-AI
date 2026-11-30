// No cookies, token extraction, account actions or arbitrary URL commands.
const BASE = "http://127.0.0.1:8766";
const DASH = "https://app.grass.io/dashboard";
const ALARM = "eva-grass-poll";
let busy = false;
const sleep = ms => new Promise(r => setTimeout(r, ms));

async function arm() {
  await chrome.storage.local.setAccessLevel({accessLevel:"TRUSTED_CONTEXTS"});
  if (!(await chrome.alarms.get(ALARM))) {
    await chrome.alarms.create(ALARM, {periodInMinutes:0.5});
  }
}

async function request(path, token, payload) {
  const opts = {method:payload ? "POST" : "GET",
    headers:{"X-EVA-Grass-Key":token}, cache:"no-store",
    credentials:"omit", redirect:"error", signal:AbortSignal.timeout(5000)};
  if (payload) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(payload);
  }
  const r = await fetch(BASE+path, opts);
  if (!r.ok) throw new Error("Local bridge unavailable");
  return r.json();
}

// Serialized into an isolated scripting world. Return only allowlisted numbers,
// statuses and aggregate labels. Never return page text, names, IPs or credentials.
function readGrass() {
  const vis = el => el && el.getClientRects().length && getComputedStyle(el).visibility !== "hidden";
  const clean = s => String(s||"").replace(/\s+/g," ").trim().toLowerCase();
  const number = s => {
    const m = String(s??"").replace(/\u00a0/g," ").match(/^\s*(\d[\d,]*(?:\.\d+)?)\s*([kmb])?\s*(?:points?|pts)?\s*$/i);
    if (!m) return null;
    const v=Number((Number(m[1].replace(/,/g,""))*({k:1e3,m:1e6,b:1e9}[String(m[2]||"").toLowerCase()]||1)).toPrecision(15));
    return Number.isFinite(v)&&v>=0&&v<=1e15?v:null;
  };
  const state = s => {
    const v=clean(s).replace(/[_-]+/g," ");
    // A device icon or device type may follow the explicit leading status text.
    if (/^(?:not connected|disconnected|offline|inactive|network disconnected|status disconnected)(?:\b|$)/.test(v)) return "disconnected";
    if (/^(?:connected|online|active|network connected|status connected)(?:\b|$)/.test(v)) return "connected";
    return "unknown";
  };
  const text = document.body?.innerText || "";
  if (/verify you are human|captcha|checking your browser|access denied|too many requests/i.test(text))
    return {status:"access_blocked"};
  const loginPath = /\/(?:login|sign-in|signin)(?:\/|$)/i.test(location.pathname);
  const loginForm = Array.from(document.querySelectorAll('input[type="password"]')).some(vis);
  const loginButton = Array.from(document.querySelectorAll('button,a')).some(e=>vis(e)&&/^(?:sign in|log in|login|continue with google|sign in with google)$/i.test(String(e.innerText||'').trim()));
  const hasNetworks = /\byour networks\b/i.test(text);
  if (loginPath || loginForm || loginButton) return {status:"login_required"};
  if (!hasNetworks) return {status:"dashboard_unrecognized"};
  const labels = {
    epoch_network_points:/^epoch(?:\s+\d+)?\s+network\s+(?:earnings|points)\s*:?\s*(.*)$/i,
    epoch_uptime_points:/^epoch(?:\s+\d+)?\s+uptime\s+(?:earnings|points)\s*:?\s*(.*)$/i
  };
  const points={};
  function extract(lines, re) {
    for(let i=0;i<lines.length;i++){
      const m=lines[i].match(re);
      if(!m)continue;
      const first=m[1].trim()||lines[i+1]||"";
      const next=lines[i+(m[1].trim()?1:2)]||"";
      const combined=/^[kmb]$/i.test(next)?first+next:first;
      const n=number(combined);
      if(n!==null)return n;
    }
    return null;
  }
  const split=s=>String(s||"").split(/\r?\n/).map(x=>x.trim()).filter(Boolean);
  const lines=split(text);
  for(const [key,re] of Object.entries(labels)){
    let n=extract(lines,re);
    // A label/value may be separate DOM nodes rather than adjacent innerText lines.
    // Walk up only a few ancestors of a matching label and require a bounded card.
    if(n===null){
      const candidates=Array.from(document.querySelectorAll("h1,h2,h3,h4,h5,h6,span,p,div,label,strong"))
        .filter(el=>vis(el)&&el.childElementCount<=2&&re.test(String(el.innerText||"").trim()));
      for(const el of candidates.slice(0,30)){
        let parent=el;
        for(let depth=0;parent&&depth<4;depth++,parent=parent.parentElement){
          const local=split(parent.innerText);
          if(local.length>12)break;
          n=extract(local,re);
          if(n!==null)break;
          // Handle inline split numeric text, e.g. 73.5306 <span>K</span>.
          const match=String(parent.innerText||"").trim().match(re);
          if(match){n=number(match[1]);if(n!==null)break;}
        }
        if(n!==null)break;
      }
    }
    if(n!==null)points[key]=n;
  }
  let networks=null;
  for(const table of Array.from(document.querySelectorAll('table,[role="table"],[role="grid"]')).filter(vis).slice(0,20)){
    const h=Array.from(table.querySelectorAll('thead th,[role="columnheader"]')).map(e=>clean(e.innerText));
    const si=h.indexOf("network score");
    if(si<0||!h.some(x=>["ip","ip address"].includes(x)))continue;
    let ci=h.findIndex(x=>["status","connection","connection status"].includes(x));
    // This is a verified network table; its icon-only connection column is first.
    if(ci<0)ci=0;
    const rows=[];
    for(const row of Array.from(table.querySelectorAll('tbody tr,[role="row"]')).filter(vis).slice(0,500)){
      const cells=Array.from(row.querySelectorAll('td,[role="cell"],[role="gridcell"]'));
      if(!cells.length)continue;
      if(cells.length!==h.length){rows.length=0;break;}
      const cell=cells[ci];
      // Read the first cell, not labels from other columns or the entire row.
      let explicit=state(cell.innerText);
      if(explicit==="unknown")explicit=state(cell.textContent);
      const statusLabels=[cell,...cell.querySelectorAll('[aria-label],[title],[data-state]')]
        .flatMap(e=>["aria-label","title","data-state"].map(a=>e.getAttribute(a)));
      const known=new Set(statusLabels.map(state).filter(x=>x!=="unknown"));
      if(explicit!=="unknown"){known.clear();known.add(explicit);}
      rows.push({status:known.size===1?[...known][0]:"unknown"});
    }
    if(rows.length){if(networks!==null)return {status:"dashboard_unrecognized"};networks=rows;}
  }
  if(networks===null&&!Object.keys(points).length)return {status:"dashboard_unrecognized"};
  return {status:"partial",networks,points};
}

async function readTab(wakeTabId) {
  let tab;
  try {
    // Keep the user's existing tabs untouched. This uses their normal Chrome session.
    tab=wakeTabId===undefined ? await chrome.tabs.create({url:DASH,active:false}) : await chrome.tabs.update(wakeTabId,{url:DASH});
    const deadline=Date.now()+22000;
    let last={status:"dashboard_unrecognized"};
    while(Date.now()<deadline){
      const current=await chrome.tabs.get(tab.id);
      // Without host permission, non-Grass redirects have no readable URL.
      if(current.status==="complete"){
        if(current.url && !/^https:\/\/app\.(?:grass|getgrass)\.io(?:\/|$)/i.test(current.url))
          return {status:"unexpected_page"};
        if(current.url){
          try{
            const [r]=await chrome.scripting.executeScript({target:{tabId:tab.id},func:readGrass});
            last=r?.result||last;
            if(["login_required","access_blocked"].includes(last.status))return last;
            if(last.status==="partial"&&last.networks?.every(n=>n.status!=="unknown")&&last.points?.epoch_network_points!=null&&last.points?.epoch_uptime_points!=null)return last;
          }catch(_){/* loading or inaccessible tab; never inject outside the granted sites */}
        }
      }
      await sleep(1000);
    }
    return last;
  }catch(_){return {status:"browser_error"};}
  finally{if(tab?.id!==undefined){try{await chrome.tabs.remove(tab.id);}catch(_){}}}
}

async function poll(wake){
  if(busy && wake){for(let i=0;i<12&&busy;i++)await sleep(250);}
  if(busy)return "Already checking.";
  busy=true;
  try{
    const {pairingKey}=await chrome.storage.local.get("pairingKey");
    if(!/^[a-f0-9]{64}$/.test(pairingKey||""))return "Not paired.";
    let job;
    try{job=await request(wake?"/job?wake="+wake.id:"/job",pairingKey);}catch(_){return "No EVA check waiting (or pairing key incorrect).";}
    if(!job.id){if(wake&&job.matched){try{await chrome.tabs.remove(wake.tabId);}catch(_){}}return "No pending check.";}
    if(!/^[a-f0-9]{32}$/.test(job.id))return "Invalid job.";
    if(wake&&job.id!==wake.id)return "Wake request mismatch.";
    const data=await readTab(wake?.tabId);
    data.reader_version=chrome.runtime.getManifest().version;
    await request("/result",pairingKey,{id:job.id,result:data});
    return "Result sent: "+data.status;
  }catch(_){return "Check failed; try again.";}
  finally{busy=false;}
}
chrome.runtime.onInstalled.addListener(()=>{arm().catch(()=>{});});
chrome.runtime.onStartup.addListener(()=>{arm().catch(()=>{});});
chrome.alarms.onAlarm.addListener(a=>{if(a.name===ALARM)poll().catch(()=>{});});
chrome.runtime.onMessage.addListener((msg,sender,respond)=>{
  if(sender.id!==chrome.runtime.id)return;
  if(msg?.type==="wake"){
    const match=String(sender.url||"").match(/^http:\/\/127\.0\.0\.1:8766\/wake\/([a-f0-9]{32})$/);
    if(!match||sender.tab?.id===undefined||sender.frameId!==0||msg.id!==match[1])return;
    poll({id:match[1],tabId:sender.tab.id}).then(text=>respond({text})).catch(()=>respond({text:"Wake failed."}));
    return true;
  }
  if(msg?.type!=="poll")return;
  arm().then(()=>poll()).then(text=>respond({text})).catch(()=>respond({text:"Extension setup failed."}));
  return true;
});

arm().catch(()=>{});
