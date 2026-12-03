const el=id=>document.getElementById(id);
const status=t=>el("status").textContent=t;
async function connect(){status("Connecting to local EVA host…");try{const r=await chrome.runtime.sendMessage({type:"connect"});status(r?.text||"No response.");}catch(_){status("Connection failed. Run SETUP_BRIDGE.bat.");}}
el("save").onclick=async()=>{const k=el("key").value.trim();if(!/^[a-f0-9]{64}$/.test(k)){status("Enter the code from SETUP_BRIDGE.bat.");return;}await chrome.storage.local.set({pairingKey:k});el("key").value="";await connect();};
el("connect").onclick=connect;
chrome.runtime.sendMessage({type:"status"}).then(r=>status(r?.text||"Not connected.")).catch(()=>status("Not connected."));

async function sites(){
  const {allowedOrigins=[]}=await chrome.storage.local.get("allowedOrigins");
  el("sites").textContent="Allowed: "+(allowedOrigins.join(", ")||"none");
}
function enteredOrigin(){
  const u=new URL(el("origin").value.trim());
  if(u.username||u.password||u.pathname!=="/"||u.search||u.hash||
     !(u.protocol==="https:"||(u.protocol==="http:"&&["127.0.0.1","localhost"].includes(u.hostname))))throw Error("Invalid origin");
  return u;
}
el("allow").onclick=async()=>{
  try{
    const u=enteredOrigin();
    if(!await chrome.permissions.request({origins:[u.protocol+"//"+u.hostname+"/*"]})){status("Permission not granted.");return;}
    const {allowedOrigins=[]}=await chrome.storage.local.get("allowedOrigins");
    await chrome.storage.local.set({allowedOrigins:[...new Set([...allowedOrigins,u.origin])]});
    await sites();status("Website allowed.");
  }catch(_){status("Enter an exact HTTPS origin or local HTTP origin.");}
};
el("revoke").onclick=async()=>{
  try{
    const u=enteredOrigin();
    const {allowedOrigins=[]}=await chrome.storage.local.get("allowedOrigins");
    const next=allowedOrigins.filter(o=>o!==u.origin);
    await chrome.storage.local.set({allowedOrigins:next});
    if(!next.some(o=>{const a=new URL(o);return a.protocol===u.protocol&&a.hostname===u.hostname;}))
      await chrome.permissions.remove({origins:[u.protocol+"//"+u.hostname+"/*"]});
    await sites();status("Website removed.");
  }catch(_){status("Enter an exact origin.");}
};
sites().catch(()=>{});
