// No cookies, token extraction, account actions or arbitrary URL commands.
const HOST = "com.eva.grass_reader";
const PROTOCOL = 4;
const VERSION = chrome.runtime.getManifest().version;
let port = null, ready = false, connecting = null, lastError = "";
let busy = false;
let protocolError = "";
const sleep = ms => new Promise(r => setTimeout(r, ms));

async function arm() {
  await chrome.storage.local.setAccessLevel({accessLevel:"TRUSTED_CONTEXTS"});
}

importScripts("reader.js");

async function connect(){
  if(ready && port)return "Connected (v"+VERSION+"). Waiting for EVA requests.";
  if(connecting)return connecting;
  connecting=(async()=>{
    await arm();
    const {pairingKey}=await chrome.storage.local.get("pairingKey");
    if(!/^[a-f0-9]{64}$/.test(pairingKey||""))return "Not paired.";
    if(port){try{port.disconnect();}catch(_){}}
    ready=false;
    lastError="";
    protocolError="";
    return await new Promise(resolve=>{
      let p;
      try{p=chrome.runtime.connectNative(HOST);port=p;}
      catch(_){resolve("Could not start the native host. Run SETUP_BRIDGE.bat.");return;}
      const finish=t=>{clearTimeout(timer);resolve(t);};
      const timer=setTimeout(()=>{
        if(!ready && port===p){try{p.disconnect();}catch(_){}}
        finish("Native host connection timed out. Run setup and reconnect.");
      },8000);
      p.onDisconnect.addListener(()=>{
        const error=protocolError||chrome.runtime.lastError?.message||"Native host disconnected.";
        if(port===p){port=null;ready=false;lastError=error;}
        finish("Disconnected: "+error);
      });
      p.onMessage.addListener(async msg=>{
        if(port!==p)return;
        if(msg?.type==="ready"){
          if(msg.protocol!==PROTOCOL){
            protocolError="Protocol mismatch. Update EVA, close Chrome completely and run SETUP_BRIDGE.bat.";
            lastError=protocolError;
            finish(protocolError);
            try{p.disconnect();}catch(_){}
            return;
          }
          ready=true;
          finish("Connected (v"+VERSION+"). Waiting for EVA requests.");
          return;
        }
        if(!ready||!/^[a-f0-9]{32}$/.test(msg.id||""))return;
        if(msg.type==="ping"){
          p.postMessage({type:"pong",id:msg.id,protocol:PROTOCOL,version:VERSION});
          return;
        }
        if(msg.type!=="read")return;
        p.postMessage({type:"ack",id:msg.id});
        if(busy){try{p.postMessage({type:"result",id:msg.id,result:{status:"browser_error"}});}catch(_){}return;}
        busy=true;
        try{
          const data=await readTab(msg.spec);
          if(port===p)p.postMessage({type:"result",id:msg.id,result:data});
        }catch(_){
          try{p.postMessage({type:"result",id:msg.id,result:{status:"browser_error"}});}catch(_){}
        }finally{busy=false;}
      });
      try{p.postMessage({type:"hello",key:pairingKey,protocol:PROTOCOL,version:VERSION});}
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
    respond({text:ready?"Connected (v"+VERSION+"). Waiting for EVA requests.":lastError?"Disconnected: "+lastError:"Not connected. Click Connect."});
  }
});
connect().catch(()=>{});
