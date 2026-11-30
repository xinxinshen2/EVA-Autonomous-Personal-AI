const el=id=>document.getElementById(id);
const status=t=>el("status").textContent=t;
async function poll(){status("Checking local EVA request…");try{const r=await chrome.runtime.sendMessage({type:"poll"});status(r?.text||"No response.");}catch(_){status("Could not reach extension worker.");}}
el("save").onclick=async()=>{const k=el("key").value.trim();if(!/^[a-f0-9]{64}$/.test(k)){status("Enter the code from SETUP_GRASS.bat.");return;}await chrome.storage.local.set({pairingKey:k});el("key").value="";await poll();};
el("check").onclick=poll;
chrome.storage.local.get("pairingKey").then(({pairingKey})=>status(pairingKey?"Paired. Waiting for EVA checks.":"Not paired."));
