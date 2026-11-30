// No cookies, token extraction, account actions or arbitrary URL commands.
const HOST = "com.eva.grass_reader";
let port = null, ready = false, connecting = null, lastError = "";
const DASH = "https://app.grass.io/dashboard";
let busy = false;
const sleep = ms => new Promise(r => setTimeout(r, ms));

async function arm() {
  await chrome.storage.local.setAccessLevel({accessLevel:"TRUSTED_CONTEXTS"});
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

async function readTab() {
  let tab, previous, originalWindow, created=false;
  try {
    // The dashboard has been observed to defer data loading in inactive tabs.
    // Reuse a dashboard in the current Chrome window when possible; otherwise
    // open a fresh active tab. Never close an existing user tab.
    originalWindow=await chrome.windows.getLastFocused();
    [previous]=await chrome.tabs.query({active:true,windowId:originalWindow.id});
    const candidates=await chrome.tabs.query({windowId:originalWindow.id,
      url:["https://app.grass.io/dashboard*","https://app.getgrass.io/dashboard*"]});
    tab=candidates.find(t=>t.active)||candidates[0];
    if(tab){
      tab=await chrome.tabs.update(tab.id,{active:true});
      // Refresh a reused dashboard to avoid reporting stale account values.
      await chrome.tabs.reload(tab.id);
    }else{
      tab=await chrome.tabs.create({windowId:originalWindow.id,url:DASH,active:true});
      created=true;
    }
    // An active tab in a minimized or unfocused Chrome window may still be
    // treated as hidden. Bring the same Chrome window forward if necessary.
    if(originalWindow.state==="minimized"){
      await chrome.windows.update(originalWindow.id,{state:"normal",focused:true});
    }else if(!originalWindow.focused){
      await chrome.windows.update(originalWindow.id,{focused:true});
    }
    const deadline=Date.now()+22000;
    let last={status:"dashboard_unrecognized"};
    while(Date.now()<deadline){
      const current=await chrome.tabs.get(tab.id);
      if(current.status==="complete"){
        if(current.url && !/^https:\/\/app\.(?:grass|getgrass)\.io(?:\/|$)/i.test(current.url))
          return {status:"unexpected_page"};
        if(current.url){
          try{
            const [r]=await chrome.scripting.executeScript({target:{tabId:tab.id},func:readGrass});
            const value=r?.result;
            if(value && ["login_required","access_blocked"].includes(value.status))return value;
            // Retain the last meaningful result if a subsequent render is empty.
            if(value?.status==="partial"||last.status!=="partial")last=value||last;
            if(last.status==="partial"&&last.networks?.every(n=>n.status!=="unknown")&&last.points?.epoch_network_points!=null&&last.points?.epoch_uptime_points!=null)return last;
          }catch(_){/* loading or inaccessible tab; never inject outside the granted sites */}
        }
      }
      await sleep(1000);
    }
    return last;
  }catch(_){return {status:"browser_error"};}
  finally{
    if(tab?.id!==undefined){
      try{
        const current=await chrome.tabs.get(tab.id);
        // Do not override the user's own tab switch while a check is running.
        if(current.active&&previous?.id!==undefined&&previous.id!==tab.id){
          try{await chrome.tabs.update(previous.id,{active:true});}catch(_){}
        }
      }catch(_){}
      if(created){try{await chrome.tabs.remove(tab.id);}catch(_){}}
    }
  }
}

async function connect(){
  if(ready && port)return "Connected. Waiting for EVA requests.";
  if(connecting)return connecting;
  connecting=(async()=>{
    await arm();
    const {pairingKey}=await chrome.storage.local.get("pairingKey");
    if(!/^[a-f0-9]{64}$/.test(pairingKey||""))return "Not paired.";
    if(port){try{port.disconnect();}catch(_){}}
    ready=false;
    lastError="";
    return await new Promise(resolve=>{
      let p;
      try{p=chrome.runtime.connectNative(HOST);port=p;}
      catch(_){resolve("Could not start the native host. Run SETUP_GRASS.bat.");return;}
      const finish=t=>{clearTimeout(timer);resolve(t);};
      const timer=setTimeout(()=>{
        if(!ready && port===p){try{p.disconnect();}catch(_){}}
        finish("Native host connection timed out. Run setup and reconnect.");
      },8000);
      p.onDisconnect.addListener(()=>{
        const error=chrome.runtime.lastError?.message||"Native host disconnected.";
        if(port===p){port=null;ready=false;lastError=error;}
        finish("Disconnected: "+error);
      });
      p.onMessage.addListener(async msg=>{
        if(port!==p)return;
        if(msg?.type==="ready"){
          ready=true;
          finish("Connected. Waiting for EVA requests.");
          return;
        }
        if(!ready||msg?.type!=="check"||!/^[a-f0-9]{32}$/.test(msg.id||""))return;
        if(busy){try{p.postMessage({type:"result",id:msg.id,result:{status:"browser_error"}});}catch(_){}return;}
        busy=true;
        try{
          const data=await readTab();
          if(port===p)p.postMessage({type:"result",id:msg.id,result:data});
        }catch(_){
          try{p.postMessage({type:"result",id:msg.id,result:{status:"browser_error"}});}catch(_){}
        }finally{busy=false;}
      });
      try{p.postMessage({type:"hello",key:pairingKey});}
      catch(_){try{p.disconnect();}catch(_){}finish("Native host connection failed.");}
    });
  })();
  try{return await connecting;}finally{connecting=null;}
}

chrome.runtime.onInstalled.addListener(()=>{connect().catch(()=>{});});
chrome.runtime.onStartup.addListener(()=>{connect().catch(()=>{});});
chrome.runtime.onMessage.addListener((msg,sender,respond)=>{
  if(sender.id!==chrome.runtime.id || sender.url!==chrome.runtime.getURL("popup.html"))return;
  if(msg?.type==="connect"){
    connect().then(text=>respond({text})).catch(()=>respond({text:"Connection failed."}));
    return true;
  }
  if(msg?.type==="status"){
    respond({text:ready?"Connected. Waiting for EVA requests.":lastError?"Disconnected: "+lastError:"Not connected. Click Connect."});
  }
});
connect().catch(()=>{});
