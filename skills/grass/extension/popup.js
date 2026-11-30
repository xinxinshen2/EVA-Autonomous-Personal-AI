const el=id=>document.getElementById(id);
const status=t=>el("status").textContent=t;
async function connect(){status("Connecting to local EVA host…");try{const r=await chrome.runtime.sendMessage({type:"connect"});status(r?.text||"No response.");}catch(_){status("Connection failed. Run SETUP_GRASS.bat.");}}
el("save").onclick=async()=>{const k=el("key").value.trim();if(!/^[a-f0-9]{64}$/.test(k)){status("Enter the code from SETUP_GRASS.bat.");return;}await chrome.storage.local.set({pairingKey:k});el("key").value="";await connect();};
el("connect").onclick=connect;
chrome.runtime.sendMessage({type:"status"}).then(r=>status(r?.text||"Not connected.")).catch(()=>status("Not connected."));
