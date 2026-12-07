const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const code=fs.readFileSync('app-state.js','utf8');
function setup(){
 const storage=new Map(),status={},posts=[],events={};
 let fail=false,revision='r0',remoteRevision='r0',hold=null;
 const el=()=>({append(){},before(){},addEventListener(){}});
 const context={console,Date,Math,JSON,Promise,AbortSignal,localStorage:{setItem:(k,v)=>storage.set(k,v),getItem:k=>storage.get(k),removeItem:k=>storage.delete(k),key:i=>[...storage.keys()][i],get length(){return storage.size}},document:{getElementById:id=>id==='saveStatus'?status:el(),addEventListener(){}},setInterval(){},clearTimeout(){},saveTimer:null,el,toast(){},snapshotActiveNote(){},data:{docs:[{id:'a',html:'original'}],active:'a'},EN_REVISION:revision,EN_TOKEN:'csrf',addEventListener:(n,f)=>events[n]=f,
 fetch:async(path,opts)=>{
  if(path==='/health')return {ok:true,json:async()=>({revision:remoteRevision,active_tabs:1})};
  posts.push(JSON.parse(opts.body));
  if(hold)await hold;
  if(fail==='network')throw Error('offline');
  if(fail==='conflict')return {ok:false,status:409};
  remoteRevision='r'+posts.length;return {ok:true,json:async()=>({revision:remoteRevision})};
 }};
 context.window=context;
 vm.createContext(context);vm.runInContext(code,context);context.EN_SAVE.start();
 return {context,storage,status,posts,fail:v=>{fail=v},hold:v=>{hold=v}};
}
test('initial and unchanged state do not write; sequential saves preserve newest edit',async()=>{
 const {context:c,posts,storage,hold}=setup();
 assert.equal(await c.EN_SAVE.request(),true);
 assert.equal(posts.length,0);
 let release;hold(new Promise(r=>release=r));
 c.data.docs[0].html='one';const first=c.EN_SAVE.request();
 c.data.docs[0].html='two';const second=c.EN_SAVE.request();
 assert.equal(posts.length,1);release();
 assert.equal(await first,true);assert.equal(await second,true);
 assert.deepEqual(posts.map(p=>p.docs[0].html),['one','two']);
 assert.equal(storage.size,0);
});
test('network failure retains draft, retry clears it',async()=>{
 const {context:c,storage,fail}=setup();
 fail('network');c.data.docs[0].html='offline';assert.equal(await c.EN_SAVE.request(),false);
 assert.equal(storage.size,1);assert.equal(JSON.parse([...storage.values()][0]).state.docs[0].html,'offline');
 fail(false);assert.equal(await c.EN_SAVE.request(),true);assert.equal(storage.size,0);
});
test('conflict keeps draft and blocks automatic overwrite',async()=>{
 const {context:c,posts,storage,fail}=setup();
 fail('conflict');c.data.docs[0].html='mine';assert.equal(await c.EN_SAVE.request(),false);
 fail(false);c.data.docs[0].html='mine again';assert.equal(await c.EN_SAVE.request(),false);
 assert.equal(posts.length,1);assert.equal(JSON.parse([...storage.values()][0]).state.docs[0].html,'mine again');
});
