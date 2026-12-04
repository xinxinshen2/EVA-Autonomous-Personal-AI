// Simulated Chrome native connection: verify handshake, ping and request acknowledgement.
const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict"),path=require("node:path");
const listeners=()=>({fn:null,addListener(fn){this.fn=fn;}});
(async()=>{
  const messages=[], onMessage=listeners(), onDisconnect=listeners();
  const port={onMessage,onDisconnect,postMessage(msg){messages.push(msg);},disconnect(){onDisconnect.fn?.();}};
  const chrome={runtime:{getManifest:()=>({version:"3.1.0"}),connectNative:()=>port,onInstalled:listeners(),onStartup:listeners(),onMessage:listeners()},
    storage:{local:{setAccessLevel:async()=>{},get:async()=>({pairingKey:"a".repeat(64)})}}};
  const c=vm.createContext({chrome,setTimeout,clearTimeout,importScripts:()=>{},readTab:async()=>({status:"ok",fields:{state:["online"]}})});
  vm.runInContext(fs.readFileSync(path.join(__dirname,"worker.js"),"utf8"),c);
  await new Promise(r=>setImmediate(r));
  assert.equal(messages[0].type,"hello");assert.equal(messages[0].protocol,4);
  await onMessage.fn({type:"ready",protocol:4});
  const id="b".repeat(32);
  await onMessage.fn({type:"ping",id});
  assert.equal(messages.at(-1).type,"pong");assert.equal(messages.at(-1).version,"3.1.0");
  await onMessage.fn({type:"read",id,spec:{}});
  assert.equal(messages.at(-2).type,"ack");assert.equal(messages.at(-1).result.status,"ok");
  console.log("Native worker protocol tests passed");
})().catch(e=>{console.error(e);process.exitCode=1;});
