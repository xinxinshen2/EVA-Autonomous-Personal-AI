// Only a one-time job ID is exposed in the local URL, never the pairing secret.
const match=location.href.match(/^http:\/\/127\.0\.0\.1:8766\/wake\/([a-f0-9]{32})$/);
if(match && window===window.top){
  chrome.runtime.sendMessage({type:"wake",id:match[1]}).catch(()=>{});
}
