// Offline generic DOM fixture: no private website selectors or account data.
const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict"),path=require("node:path");
const c=vm.createContext({URL});
vm.runInContext(fs.readFileSync(path.join(__dirname,"reader.js"),"utf8"),c);
const rule={url:"https://example.com/",origins:["https://example.com"],fields:{state:{mode:"match",selector:"#state",pattern:"^running$"},total:{mode:"label",selector:".label",label:"^Total",pattern:"^\\d+$"}},required:["state","total"]};
c.rule=rule;assert.equal(vm.runInContext("validSpec(rule)",c),true);
for(const bad of [{...rule,url:"https://example.com/?secret=x"},{...rule,fields:{state:{mode:"match",selector:"input[type=password]",pattern:".*"}},required:[]}]){c.bad=bad;assert.equal(vm.runInContext("validSpec(bad)",c),false);}
const elem=(text,parent=null)=>({innerText:text,parentElement:parent,getClientRects:()=>[{}],closest:()=>null,querySelector:()=>null});
const total=elem("Total",elem("Total\n123"));
c.location={origin:"https://example.com"};c.getComputedStyle=()=>({visibility:"visible"});
c.document={querySelectorAll:s=>s==="#state"?[elem("running")]:s===".label"?[total]:[]};
assert.deepEqual(JSON.parse(vm.runInContext("JSON.stringify(readDOM(rule))",c)),{status:"ok",fields:{state:["running"],total:["123"]}});
c.location={origin:"https://other.example"};assert.equal(vm.runInContext("readDOM(rule).status",c),"unexpected_page");
c.location={origin:"https://example.com"};c.document={querySelectorAll:s=>s.includes("password")?[elem("")]:[]};
assert.equal(vm.runInContext("readDOM(rule).status",c),"login_required");
console.log("Generic reader fixture tests passed");
