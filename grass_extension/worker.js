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
    const m = String(s||"").match(/^\s*(\d[\d,]*(?:\.\d+)?)\s*(?:points?|pts|%)?\s*$/i);
    if (!m) return null;
    const v=Number(m[1].replace(/,/g,""));
    return Number.isFinite(v)&&v>=0&&v<=1e15?v:null;
  };
  const state = s => {
    const v=clean(s).replace(/[_-]+/g," ");
    if (["connected","online","active","network connected","status connected"].includes(v)) return "connected";
    if (["disconnected","offline","inactive","not connected","network disconnected","status disconnected"].includes(v)) return "disconnected";
    return "unknown";
  };
  const text = document.body?.innerText || "";
  if (/verify you are human|captcha|checking your browser|access denied|too many requests/i.test(text))
    return {status:"access_blocked"};
  const loginPath = /\/(?:login|sign-in|signin)(?:\/|$)/i.test(location.pathname);
  const loginForm = Array.from(document.querySelectorAll('input[type="password"]')).some(vis);
  const loginButton = Array.from(document.querySelectorAll('button,a')).some(e=>vis(e)&&/^(?:sign in|log in|login|continue with google|sign in with google)$/i.test(e.innerText.trim()));
  const hasNetworks = /\byour networks\b/i.test(text);
  if (loginPath || loginForm || (!hasNetworks && loginButton)) return {status:"login_required"};
  if (!hasNetworks) return {status:"dashboard_unrecognized"};
  const labels = {
    epoch_points:/^epoch(?:\s+\d+)?\s+(?:total\s+)?(?:earnings|points)\s*:?\s*(.*)$/i,
    today_points:/^(?:today(?:['’]s)?\s+(?:total\s+)?(?:earnings|points)|(?:earnings|points)\s+today)\s*:?\s*(.*)$/i,
    epoch_network_points:/^epoch(?:\s+\d+)?\s+network\s+(?:earnings|points)\s*:?\s*(.*)$/i,
    epoch_uptime_points:/^epoch(?:\s+\d+)?\s+uptime\s+(?:earnings|points)\s*:?\s*(.*)$/i,
    today_network_points:/^(?:today(?:['’]s)?\s+network\s+(?:earnings|points)|network\s+(?:earnings|points)\s+today)\s*:?\s*(.*)$/i,
    today_uptime_points:/^(?:today(?:['’]s)?\s+uptime\s+(?:earnings|points)|uptime\s+(?:earnings|points)\s+today)\s*:?\s*(.*)$/i
  };
  const points={}, lines=text.split(/\r?\n/).map(x=>x.trim()).filter(Boolean);
  for(let i=0;i<lines.length;i++){
    for(const [k,re] of Object.entries(labels)){
      const m=lines[i].match(re);
      if(m){const n=number(m[1].trim()||lines[i+1]);if(n!==null)points[k]=n;}
    }
  }
  let networks=null;
  for(const table of Array.from(document.querySelectorAll('table,[role="table"],[role="grid"]')).filter(vis).slice(0,20)){
    const h=Array.from(table.querySelectorAll('thead th,[role="columnheader"]')).map(e=>clean(e.innerText));
    const si=h.indexOf("network score");
    if(si<0||!h.some(x=>["ip","ip address"].includes(x)))continue;
    const pi=h.findIndex(x=>["uptime points earned","points earned","uptime points"].includes(x));
    const ci=h.findIndex(x=>["status","connection","connection status"].includes(x));
    const rows=[];
    for(const row of Array.from(table.querySelectorAll('tbody tr,[role="row"]')).filter(vis).slice(0,500)){
      const cells=Array.from(row.querySelectorAll('td,[role="cell"],[role="gridcell"]'));
      if(!cells.length)continue;
      if(cells.length!==h.length){rows.length=0;break;}
      const statusLabels=Array.from(row.querySelectorAll('[aria-label],[title],[data-state]'))
        .flatMap(e=>["aria-label","title","data-state"].map(a=>e.getAttribute(a)));
      if(ci>=0)statusLabels.push(cells[ci].innerText);
      const known=new Set(statusLabels.map(state).filter(x=>x!=="unknown"));
      const score=number(cells[si].innerText);
      rows.push({status:known.size===1?[...known][0]:"unknown",
        network_score:score!==null&&score<=100?score:null,
        uptime_points:pi<0?null:number(cells[pi].innerText)});
    }
    if(rows.length){if(networks!==null)return {status:"dashboard_unrecognized"};networks=rows;}
  }
  if(networks===null&&!Object.keys(points).length)return {status:"dashboard_unrecognized"};
  return {status:"partial",networks,points};
}

async function readTab() {
  let tab;
  try {
    // Keep the user's existing tabs untouched. This uses their normal Chrome session.
    tab=await chrome.tabs.create({url:DASH,active:false});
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
            if(last.status==="partial"&&last.networks&&Object.keys(last.points||{}).length)return last;
          }catch(_){/* loading or inaccessible tab; never inject outside the granted sites */}
        }
      }
      await sleep(1000);
    }
    return last;
  }catch(_){return {status:"browser_error"};}
  finally{if(tab?.id!==undefined){try{await chrome.tabs.remove(tab.id);}catch(_){}}}
}

async function poll(){
  if(busy)return "Already checking.";
  busy=true;
  try{
    const {pairingKey}=await chrome.storage.local.get("pairingKey");
    if(!/^[a-f0-9]{64}$/.test(pairingKey||""))return "Not paired.";
    let job;
    try{job=await request("/job",pairingKey);}catch(_){return "No EVA check waiting (or pairing key incorrect).";}
    if(!job.id)return "No pending check.";
    if(!/^[a-f0-9]{32}$/.test(job.id))return "Invalid job.";
    const data=await readTab();
    await request("/result",pairingKey,{id:job.id,result:data});
    return "Result sent: "+data.status;
  }catch(_){return "Check failed; try again.";}
  finally{busy=false;}
}
chrome.runtime.onInstalled.addListener(()=>{arm().catch(()=>{});});
chrome.runtime.onStartup.addListener(()=>{arm().catch(()=>{});});
chrome.alarms.onAlarm.addListener(a=>{if(a.name===ALARM)poll().catch(()=>{});});
chrome.runtime.onMessage.addListener((msg,sender,respond)=>{
  if(sender.id!==chrome.runtime.id || msg?.type!=="poll")return;
  arm().then(poll).then(text=>respond({text})).catch(()=>respond({text:"Extension setup failed."}));
  return true;
});
arm().catch(()=>{});
