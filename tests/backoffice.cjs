const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");

test("operator lookup, download and independent fingerprint", async () => {
  const elements = {}, requests = [], downloads = [];
  const node = () => ({ value: "", append() {}, replaceChildren() {}, click() {downloads.push(this.download);} });
  const doc = {getElementById: id => elements[id] ||= node(), createElement: node, querySelectorAll: () => []};
  const form = fs.readFileSync("tools/backoffice.html","utf8");
  const script = fs.readFileSync("tools/office.js","utf8");
  for (const [, id] of script.matchAll(/\$\("([\w-]+)"\)/g)) assert.ok(form.includes('id="'+id+'"'), id);
  const row = {call:"CT1ABC",ref:"0123456789abcdef"};
  const ctx = {document:doc, history:{replaceState(){}}, location:{hash:"#secret"},
    sessionStorage:{setItem(){}}, URL, atob,btoa,Blob,setTimeout(){}, confirm:()=>true,
    fetch: async (url, opts) => {
      assert.equal(opts.headers.Authorization,"Bearer secret");
      const data = JSON.parse(opts.body);
      requests.push(data);
      let result = {};
      if(data.action==="list") result={station:"Test",enabled:true,rows:[{...row}]};
      if(data.action==="issue") result={html:btoa("test"),sha:"abc",deadline:row.deadline=2000000000};
      if(data.action==="import") {row.deadline=null;row.enrolled=true;}
      return {ok:true,json:async()=>result};
    }};
  vm.runInNewContext(script,ctx);
  await new Promise(setImmediate);
  elements.search.value=row.ref;
  elements.search.oninput();
  await elements.issue.onclick();
  assert.equal(downloads[0],"WebDV-"+row.ref+".html");
  assert.equal(elements.hash.textContent,"abc");
  elements.file.files=[{name:"reply.webdv",size:1,arrayBuffer:async()=>new Uint8Array([1]).buffer}];
  elements.fingerprint.value=row.ref;
  await elements.import.onclick();
  assert.equal(requests.some(r=>r.action==="import"),false);
  elements.fingerprint.value="a".repeat(32);
  await elements.import.onclick();
  assert.equal(elements.status.textContent,"Enrolled");
  assert.equal(elements.fingerprint.value,"");
});
