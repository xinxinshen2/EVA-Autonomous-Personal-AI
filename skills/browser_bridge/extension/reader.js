// Generic bounded DOM reader. No supplied JavaScript, storage, cookies, forms or clicks.
function validOrigin(value) {
  try {
    const u=new URL(value);
    return u.origin===value && !u.username && !u.password &&
      (u.protocol==="https:" || (u.protocol==="http:" && ["127.0.0.1","localhost"].includes(u.hostname)));
  } catch(_) { return false; }
}
function permissionPattern(origin) {
  const u=new URL(origin);
  return u.protocol+"//"+u.hostname+"/*";
}
function validSelector(s) {
  return typeof s==="string" && s.length>0 && s.length<=350 &&
    !/(?:^|[\s,>+~])(?:html|body|script|style|textarea|input|iframe|object|embed)(?:$|[\s.#[:>+~,])|\*|password|token|cookie|secret|credential|contenteditable/i.test(s);
}
function validSpec(spec) {
  try {
    if(!spec || Object.keys(spec).sort().join(",")!=="fields,origins,required,url" ||
       !Array.isArray(spec.origins)||spec.origins.length<1||spec.origins.length>5||
       !spec.origins.every(validOrigin)||typeof spec.url!=="string"||spec.url.length>500) return false;
    const u=new URL(spec.url);
    if(!spec.origins.includes(u.origin)||u.username||u.password||u.search||u.hash)return false;
    const fields=Object.entries(spec.fields||{});
    if(!fields.length||fields.length>12||!Array.isArray(spec.required)||!spec.required.every(k=>Object.hasOwn(spec.fields,k)))return false;
    for(const [k,f] of fields){
      if(!/^[a-z][a-z0-9_]{0,47}$/.test(k)||!f||typeof f.pattern!=="string"||!f.pattern.length||f.pattern.length>240)return false;
      new RegExp(f.pattern,"i");
      if(f.mode==="match" || f.mode==="label"){
        if(Object.keys(f).sort().join(",")!==(f.mode==="match"?"mode,pattern,selector":"label,mode,pattern,selector")||!validSelector(f.selector))return false;
        if(f.mode==="label"){if(typeof f.label!=="string"||!f.label.length||f.label.length>240)return false;new RegExp(f.label,"i");}
      }else if(f.mode==="column"){
        if(Object.keys(f).sort().join(",")!=="columns,fallback,headers,mode,pattern"||
           !Array.isArray(f.headers)||!f.headers.length||f.headers.length>5||
           !f.headers.every(g=>Array.isArray(g)&&g.length>0&&g.length<=8&&g.every(x=>typeof x==="string"&&x.length<=60))||
           !Array.isArray(f.columns)||!f.columns.length||f.columns.length>8||!f.columns.every(x=>typeof x==="string"&&x.length<=60)||
           !Number.isInteger(f.fallback)||f.fallback<0||f.fallback>10)return false;
      }else return false;
    }
    return JSON.stringify(spec).length<=24000;
  }catch(_){return false;}
}
function readDOM(spec) {
  // Function is serialized into isolated world; no closure or site-specific logic.
  if(!spec.origins.includes(location.origin)) return {status:"unexpected_page"};
  const visible=e=>e&&e.getClientRects().length&&getComputedStyle(e).visibility!=="hidden";
  const safe=e=>visible(e)&&!e.closest("input,textarea,script,style,iframe,object,embed,[contenteditable]") &&
    !e.querySelector("input,textarea,[contenteditable]");
  const clean=s=>String(s||"").replace(/\s+/g," ").trim();
  const lines=e=>String(e.innerText||"").slice(0,1400).split(/\r?\n/).map(x=>x.trim()).filter(Boolean);
  const match=(s,re)=>{const m=String(s||"").slice(0,200).match(re);return m?m[0].trim().slice(0,200):"";};
  // Generic login guard: inspect presence only, never input values.
  if(Array.from(document.querySelectorAll('input[type="password"]')).some(visible)) return {status:"login_required"};
  const output={};
  for(const [name,f] of Object.entries(spec.fields)){
    const re=new RegExp(f.pattern,"i"), values=[];
    if(f.mode==="column"){
      let found=false, ambiguous=false;
      for(const t of Array.from(document.querySelectorAll('table,[role="table"],[role="grid"]')).filter(visible).slice(0,20)){
        const h=Array.from(t.querySelectorAll('thead th,[role="columnheader"]')).map(x=>clean(x.innerText).toLowerCase());
        if(!f.headers.every(g=>g.some(x=>h.includes(x.toLowerCase()))))continue;
        if(found){ambiguous=true;break;}found=true;
        let ci=h.findIndex(x=>f.columns.includes(x));if(ci<0)ci=f.fallback;
        for(const row of Array.from(t.querySelectorAll('tbody tr,[role="row"]')).filter(visible).slice(0,500)){
          const cells=Array.from(row.querySelectorAll('td,[role="cell"],[role="gridcell"]'));
          if(!cells.length)continue;
          if(cells.length!==h.length||!cells[ci]){ambiguous=true;break;}
          const cell=cells[ci];
          if(!safe(cell)){values.push("");continue;}
          const direct=match(clean(cell.innerText),re);
          if(direct){values.push(direct);continue;}
          const attrs=[cell,...Array.from(cell.querySelectorAll('[aria-label],[title],[data-state]')).slice(0,30)]
            .flatMap(el=>["aria-label","title","data-state"].map(a=>match(clean(el.getAttribute(a)),re))).filter(Boolean);
          const uniq=[...new Set(attrs.map(x=>x.toLowerCase()))];values.push(uniq.length===1?uniq[0]:"");
        }
      }
      output[name]=ambiguous?[]:values;continue;
    }
    const label=f.mode==="label"?new RegExp(f.label,"i"):null;
    for(const el of Array.from(document.querySelectorAll(f.selector)).slice(0,12000)){
      if(!safe(el))continue;
      const text=String(el.innerText||"").trim();
      if(f.mode==="match"){
        if(text.length<=200){const v=match(clean(text),re);if(v&&!values.includes(v))values.push(v);}
      }else if(text.length<=200&&label.test(text)){
        let parent=el;
        for(let depth=0;parent&&depth<4;depth++,parent=parent.parentElement){
          if(!safe(parent))break;
          const ls=lines(parent);if(ls.length>12)break;
          for(let j=0;j<ls.length;j++){
            const lm=ls[j].match(label);if(!lm)continue;
            const suffix=ls[j].slice(lm.index+lm[0].length).trim().replace(/^:\s*/,"");
            const first=suffix||ls[j+1]||"";
            const next=ls[j+(suffix?1:2)]||"";
            const v=match(/^[kmb]$/i.test(next)?first+next:first,re);
            if(v&&!values.includes(v))values.push(v);
          }
          if(values.length)break;
        }
      }
      if(values.length>=30)break;
    }
    output[name]=values;
  }
  return {status:"ok",fields:output};
}
async function readTab(spec) {
  if(!validSpec(spec))return {status:"invalid_rule"};
  const stored=await chrome.storage.local.get("allowedOrigins");
  const approved=Array.isArray(stored.allowedOrigins)?stored.allowedOrigins:[];
  const allowed=[];
  for(const o of spec.origins){
    if(approved.includes(o)&&await chrome.permissions.contains({origins:[permissionPattern(o)]}))allowed.push(o);
  }
  if(!allowed.includes(new URL(spec.url).origin))return {status:"permission_required"};
  const effective={...spec,origins:allowed};
  let tab,previous,win,created=false;
  try{
    win=await chrome.windows.getLastFocused();
    [previous]=await chrome.tabs.query({active:true,windowId:win.id});
    const candidates=(await chrome.tabs.query({windowId:win.id,url:allowed.map(permissionPattern)}))
      .filter(t=>{try{const u=new URL(t.url), target=new URL(spec.url);return allowed.includes(u.origin)&&u.pathname===target.pathname;}catch(_){return false;}});
    tab=candidates.find(t=>t.active)||candidates[0];
    if(tab){tab=await chrome.tabs.update(tab.id,{active:true});await chrome.tabs.reload(tab.id);}
    else{tab=await chrome.tabs.create({windowId:win.id,url:spec.url,active:true});created=true;}
    if(win.state==="minimized")await chrome.windows.update(win.id,{state:"normal",focused:true});
    else if(!win.focused)await chrome.windows.update(win.id,{focused:true});
    const deadline=Date.now()+22000;let last=null,lastKey="",stable=false;
    while(Date.now()<deadline){
      const current=await chrome.tabs.get(tab.id);
      if(current.status==="complete"&&current.url){
        const actual=new URL(current.url), target=new URL(spec.url);
        if(!allowed.includes(actual.origin))return {status:"unexpected_page"};
        if(actual.pathname.replace(/\/$/,"")!==target.pathname.replace(/\/$/,""))
          return {status:/\/(?:login|sign-in|signin)(?:\/|$)/i.test(actual.pathname)?"login_required":"unexpected_page"};
        try{
          const [r]=await chrome.scripting.executeScript({target:{tabId:tab.id},func:readDOM,args:[effective]});
          const v=r?.result;
          if(v?.status==="login_required"||v?.status==="unexpected_page")return v;
          if(v?.status==="ok"){
            const score=Object.values(v.fields).filter(a=>a.some(Boolean)).length;
            const key=JSON.stringify(v);
            stable=score>0&&key===lastKey;
            if(stable&&spec.required.every(k=>v.fields[k]?.length&&v.fields[k].every(Boolean)))return v;
            last=v;lastKey=key;
          }
        }catch(_){last=null;lastKey="";stable=false;}
      }else{last=null;lastKey="";stable=false;}
      await sleep(700);
    }
    // Return latest observation only: do not reuse stale successful observations.
    return stable&&last?last:{status:"dashboard_unrecognized"};
  }catch(_){return {status:"browser_error"};}
  finally{
    if(tab?.id!==undefined){
      try{const current=await chrome.tabs.get(tab.id);if(current.active&&previous?.id!==undefined&&previous.id!==tab.id)await chrome.tabs.update(previous.id,{active:true});}catch(_){}
      if(created){try{await chrome.tabs.remove(tab.id);}catch(_){}}
    }
  }
}
