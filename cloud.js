/* Private cloud bootstrap and incremental synchronization. */
'use strict';
(()=>{
const settings=['recent','aliases','smart','smartRules','enKeys','templates','symbols','glossary','versions'];
const keyOf=x=>x.kind+':'+x.id;
function uuid(){
 if(typeof crypto.randomUUID==='function')return crypto.randomUUID();
 // getRandomValues is available on ordinary HTTP. Keep cryptographic IDs for sync and retry.
 const bytes=crypto.getRandomValues(new Uint8Array(16));
 bytes[6]=(bytes[6]&15)|64;bytes[8]=(bytes[8]&63)|128;
 const s=Array.from(bytes,byte=>byte.toString(16).padStart(2,'0')).join('');
 return [s.slice(0,8),s.slice(8,12),s.slice(12,16),s.slice(16,20),s.slice(20)].join('-');
}
const clone=x=>structuredClone(x);
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
const status=document.getElementById('saveStatus');
status.setAttribute('role','status');
const cacheOwner=uuid();
let db,client,cacheKey,work,shadow=new Map(),booting=true,timer=0,inflight=null,failure=0,conflict=false,authed=false;
let saveChain=Promise.resolve();
const SAVE_DELAY=750,MAX_SAVE_DELAY=4000;
// Keep each request small without changing the 12-second network timeout.
// A single oversized note/event must remain whole for revision checks and replay.
const SYNC_BATCH_BYTES=256*1024,SYNC_BATCH_OPS=4,LOG_BATCH_EVENTS=32;
const textEncoder=new TextEncoder();
let snapshotPull=null;
const wireOp=({op,kind,id,base,value})=>({op,kind,id,base,value});
function boundedBatch(rows,maxItems,envelope,project=x=>x){
 const batch=[];
 let bytes=textEncoder.encode(JSON.stringify(envelope)).length;
 for(const row of rows){
  if(batch.length>=maxItems)break;
  const extra=textEncoder.encode(JSON.stringify(project(row))).length+(batch.length?1:0);
  if(batch.length&&bytes+extra>SYNC_BATCH_BYTES)break;
  batch.push(row);bytes+=extra;
 }
 return batch;
}
let lastEdit=0,firstEdit=0,draftTimer=0,titleComposing=false;
const normalize=(kind,value)=>{
 if(value==null)return null;
 const out=clone(value);
 if(kind==='note')delete out.updated;
 if(kind==='folder')delete out.collapsed;
 return out;
};
function openDatabase(){
 return new Promise((resolve,reject)=>{
  const request=indexedDB.open('engineeringnote-cloud',2);
  request.onupgradeneeded=event=>{
   if(event.oldVersion===0)request.result.createObjectStore('clients');
   request.result.createObjectStore('leases');
  };
  request.onsuccess=()=>{request.result.onversionchange=()=>request.result.close();resolve(request.result)};
  request.onblocked=()=>reject(Error('이전 버전의 탭이 기기 저장소를 사용 중입니다.'));
  request.onerror=()=>reject(request.error);
 });
}
function dbRequest(mode,fn){
 if(!db)return Promise.resolve();
 return new Promise((resolve,reject)=>{
  const tx=db.transaction('clients',mode),req=fn(tx.objectStore('clients'));
  tx.oncomplete=()=>resolve(req.result);
  tx.onabort=tx.onerror=()=>reject(tx.error||req.error);
 });
}
// Serialize tab ownership in IndexedDB, including browsers without secure-context Web Locks.
function cacheLease(key,snapshot){
 return new Promise((resolve,reject)=>{
  const tx=db.transaction(['leases','clients'],'readwrite'),leases=tx.objectStore('leases'),request=leases.get(key);
  let accepted=false;
  request.onsuccess=()=>{
   const lease=request.result;
   const releaseKey='enCloudReleased:'+key;
   if(lease?.owner!==cacheOwner){
    if(snapshot)return;
    if(lease&&lease.expires>Date.now()&&readStorage('localStorage',releaseKey)!==lease.owner)return;
   }
   if(!snapshot)writeStorage('localStorage',releaseKey,'');
   leases.put({owner:cacheOwner,expires:Date.now()+600000},key);
   if(snapshot)tx.objectStore('clients').put(snapshot,key);
   accepted=true;
  };
  tx.oncomplete=()=>resolve(accepted);
  tx.onabort=tx.onerror=()=>reject(tx.error||request.error);
 });
}
async function claimCache(candidate){
 if(db)while(!await cacheLease(candidate))candidate=uuid();
 cacheKey=candidate;
 writeStorage('sessionStorage','enCloudClient',cacheKey);
 writeStorage('localStorage','enCloudLastClient',cacheKey);
}
function durable(){
 work.saveNumber=(work.saveNumber||0)+1;
 if(!db)return Promise.resolve();
 const snapshot=clone(work);
 const task=saveChain.catch(()=>{}).then(async()=>{
  // Keep the API client ID stable so that replay remains idempotent after an expired cache lease.
  if(!await cacheLease(cacheKey,snapshot)){
   await claimCache(uuid());
   await cacheLease(cacheKey,snapshot);
  }
 });
 saveChain=task;
 task.catch(()=>setStatus('동기화 실패 · 기기 저장 공간 확인'));
 return task;
}
function setStatus(text){
 const saved=work?.lastSaved?new Date(work.lastSaved):null;
 if(!db&&!booting)text=text.replace('이 기기에 저장','메모리에만 보관')+' · 로컬 저장 제한';
 status.textContent=text+(saved&&text.includes('완료')?' '+saved.toLocaleTimeString('ko-KR',{hour12:false}):'');
 status.title=saved?'현재 노트의 최근 서버 저장 '+saved.toLocaleString('ko-KR'):text;
}
const authKey='EngineeringNote-cloud-bearer-v1';
window.EN_AUTH_HEADERS=(headers={})=>{
 const token=readStorage('localStorage',authKey);
 return token?{...headers,Authorization:'Bearer '+token}:headers;
};
async function request(path,init={}){
 const response=await fetch(path,{...init,headers:window.EN_AUTH_HEADERS(init.headers),cache:'no-store',signal:AbortSignal.timeout(12000)});
 if(response.status===401){authed=false;throw Object.assign(Error('로그인이 필요합니다.'),{auth:true})}
 if(!response.ok)throw Error((await response.json().catch(()=>({}))).error||'서버 응답 '+response.status);
 return response.json();
}
function post(path,body){
 return request(path,{method:'POST',headers:{'Content-Type':'application/json','X-Local-Token':window.EN_TOKEN},body:JSON.stringify(body)});
}
async function session(){
 const info=await request('/sync/session');
 window.EN_TOKEN=info.csrf;authed=true;
}
function mergeEntity(item,entities=work.entities){
 if(!item)return;
 const key=keyOf(item),prior=entities[key];
 if(!prior||item.revision>=prior.revision)entities[key]=item;
}
async function pull(){
 let page,received=0;
 do{
  const query=new URLSearchParams({client,paged:'1',pending:work.out.length||work.logs.length?'1':'0'});
  if(snapshotPull?.next)query.set('snapshot',JSON.stringify(snapshotPull.next));
  else if(snapshotPull?.cursor!=null)query.set('since',snapshotPull.cursor);
  else if(work.cursor!=null)query.set('since',work.cursor);
  page=await request('/sync?'+query);
  if(page.reset){
   // Do not replace the visible model or its saved cursor with an incomplete snapshot.
   snapshotPull=Object.hasOwn(page,'snapshot')?{entities:{},next:null,cursor:null}:null;
   if(!snapshotPull)work.entities={}; // Compatibility during rollback to an older server.
  }
  if(snapshotPull){
   for(const item of page.entities)mergeEntity(item,snapshotPull.entities);
   snapshotPull.next=page.snapshot??null;snapshotPull.cursor=page.cursor;
   // Keep staging through the post-snapshot catch-up too, including after a retry.
   if(!page.more&&!snapshotPull.next){
    work.entities=snapshotPull.entities;work.cursor=snapshotPull.cursor;snapshotPull=null;
   }
  }else{
   for(const item of page.entities)mergeEntity(item);
   work.cursor=page.cursor;
  }
  received+=page.entities.length;
  if(page.more)setStatus('동기화 중 · '+received+'개 수신');
 }while(page.more);
}
function visible(){
 const model=new Map(Object.entries(work.entities));
 for(const op of work.out){
  const key=keyOf(op),confirmed=work.entities[key];
  model.set(key,{kind:op.kind,id:op.id,value:op.value,revision:confirmed?.revision,updated:confirmed?.updated,draftBase:op.base});
 }
 return model;
}
const viewRevision=item=>item?.draftBase??item?.revision??0;
function modelState(model){
 const s={docs:[],folders:[],active:work.active,recent:[],aliases:[]};
 for(const item of model.values()){
  if(item.value==null)continue;
  const value=clone(item.value);
  if(item.kind==='note'){
   if(item.updated)value.updated=Date.parse(item.updated);
   s.docs.push(value);
  }else if(item.kind==='folder')s.folders.push(value);
  else s[item.id]=value;
 }
 s.docs.sort((a,b)=>(b.updated||0)-(a.updated||0));
 if(!s.docs.some(d=>d.id===s.active))s.active=s.docs[0]?.id;
 return s;
}
function readView(){
 const model=new Map();
 for(const [kind,rows] of [['note',data.docs],['folder',data.folders||[]]]){
  for(const row of rows)model.set(kind+':'+row.id,{kind,id:row.id,value:normalize(kind,row)});
 }
 for(const id of settings)if(Object.hasOwn(data,id))model.set('setting:'+id,{kind:'setting',id,value:clone(data[id])});
 return model;
}
function capture(){
 if(booting)return;
 const current=readView();
 let changed=work.active!==active.id;
 work.active=active.id;
 for(const key of new Set([...shadow.keys(),...current.keys()])){
  const prior=shadow.get(key),next=current.get(key),value=next?.value??null;
  if(same(prior?.value??null,value))continue;
  const {kind,id}=next||prior;
  const previous=work.out.findLast(x=>keyOf(x)===key);
  const base=prior?.revision??0;
  if(previous&&!previous.sealed)previous.value=clone(value);
  else work.out.push({op:uuid(),kind,id,base,value:clone(value),after:previous?.op||null,sealed:false});
  changed=true;
 }
 shadow=new Map([...current].map(([key,item])=>[key,{...item,revision:shadow.get(key)?.revision??0}]));
 if(changed){
  if(work.out.some(op=>!op.sealed)){
   const now=Date.now();
   firstEdit||=now;
   lastEdit=Math.max(lastEdit,now);
  }
  setStatus(navigator.onLine?'저장 대기 중':'오프라인 · 저장 대기 중');
  durable();schedule(nextSaveDelay());
 }
}
function composingInput(){return composing||titleComposing}
function collectDraft(){
 clearTimeout(draftTimer);draftTimer=0;
 if(booting||composingInput())return;
 snapshotActiveNote();capture();
 if(!work.out.some(op=>!op.sealed)){firstEdit=0;lastEdit=0}
}
function queueDraft(){
 if(booting||composingInput())return;
 lastEdit=Date.now();firstEdit||=lastEdit;
 if(!draftTimer)draftTimer=setTimeout(collectDraft,150);
 schedule(nextSaveDelay());
}
function nextSaveDelay(){
 return firstEdit?Math.max(0,Math.min(lastEdit+SAVE_DELAY,firstEdit+MAX_SAVE_DELAY)-Date.now()):0;
}
function refreshView(){
 if(booting||composingInput())return;
 const model=visible(),next=modelState(model),prior=active;
 const focused=composing||editor.contains(document.activeElement)||document.activeElement===$('docTitle')||!!prior.runningLecture;
 const remote=next.docs.find(d=>d.id===prior.id);
 const priorState=shadow.get('note:'+prior.id);
 const remoteChanged=!same(normalize('note',remote),normalize('note',prior));
 if(focused&&remoteChanged){
  next.docs=next.docs.filter(d=>d.id!==prior.id);
  next.docs.unshift(prior);
 }
 if(!next.docs.length){
  const draft=model.has('note:'+prior.id)?{id:uuid(),title:lectureTitle(),html:'',updated:Date.now()}:prior;
  next.docs.push(draft);
 }
 const selected=next.docs.find(d=>d.id===prior.id)||next.docs[0];
 if(selected.id===prior.id&&(!remoteChanged||focused))next.docs=next.docs.map(d=>d.id===prior.id?prior:d);
 for(const d of next.docs)if(d!==prior)d.html=initialSafeHTML(d.html);
 const oldFolders=new Map((data.folders||[]).map(f=>[f.id,f.collapsed]));
 data.docs=next.docs;
 data.folders=next.folders.map(f=>({...f,collapsed:oldFolders.get(f.id)||false}));
 let aliasesChanged=false;
 for(const id of settings)if(Object.hasOwn(next,id)&&!same(next[id],data[id])){
  if(id==='aliases'||id==='templates')aliasesChanged=true;
  data[id]=next[id];
 }
 if(aliasesChanged)rebuildAliases();
 window.EN_APPLY_KEYS?.();
 $('smartToggle').checked=data.smart!==false;
 if(selected.id!==prior.id||remoteChanged&&!focused){
  const scroll=$('enNotePane').scrollTop;
  loadDoc(selected);$('enNotePane').scrollTop=scroll;
 }else renderDocs();
 shadow=new Map([...readView()].map(([key,item])=>[key,{...item,revision:viewRevision(model.get(key))}]));
 if(focused&&remoteChanged&&priorState)shadow.get('note:'+prior.id).revision=priorState.revision;
}
function schedule(delay){
 clearTimeout(timer);timer=setTimeout(()=>run().catch(()=>{}),delay);
}
function accept(results){
 for(const result of results){
  const old=work.out.find(op=>op.op===result.op);
  if(!old)continue;
  const key=keyOf(old),baseline=shadow.get(key);
  mergeEntity(result.entity);mergeEntity(result.copy);
  if(result.status!=='conflict'&&baseline&&baseline.revision===old.base){
   // Advance the editing baseline in the same turn as the acknowledgement, before any await.
   baseline.revision=result.entity?.revision??old.base;
  }
  if(result.status==='conflict'){
   conflict=true;
   if(result.copy?.kind==='note'){
    const id=result.copy.id;
    const current=data.docs.find(d=>d.id===old.id);
    const original=result.entity?.value;
    data.docs=data.docs.filter(d=>d.id!==old.id);
    if(original){const value={...original,html:initialSafeHTML(original.html)};data.docs.push(value);shadow.set(keyOf(old),{...result.entity,value:normalize('note',value)})}
    else shadow.delete(keyOf(old));
    if(current){
     const fresh=asConflictCopy(current,result.copy,old);
     data.docs.unshift(fresh);
     if(active.id===old.id){
      active=fresh;work.active=id;data.active=id;
      const title=$('docTitle'),start=title.selectionStart,end=title.selectionEnd,direction=title.selectionDirection;
      title.value=fresh.title;
      if(document.activeElement===title)title.setSelectionRange(start,end,direction);
     }
     shadow.set('note:'+id,{kind:'note',id,value:normalize('note',fresh),revision:result.copy.revision});
    }
    renderDocs();
   }
  }
  for(const op of work.out.filter(x=>x.after===old.op)){
   if(op.sealed)throw Error('전송된 요청의 의존 관계가 잘못되었습니다.');
   op.after=null;
   if(result.copy){
    op.id=result.copy.id;
    if(op.value!=null)op.value=op.kind==='note'?asConflictCopy(op.value,result.copy,old):{...op.value,id:op.id};
    op.base=result.copy.revision;
   }
   else op.base=result.status==='conflict'?old.base:(result.entity?.revision??old.base);
  }
  work.out=work.out.filter(x=>x.op!==old.op);
 }
}
function asConflictCopy(value,copy,old){
 const title=value.title===old.value?.title?copy.value.title:value.title+' (충돌 복사본)';
 return {...value,id:copy.id,title};
}
async function exchange(force){
 if(composingInput())return;
 if(!authed)await session();
 collectDraft();
 setStatus('동기화 중');
 while(work.out.length&&!composingInput()){
  const ready=work.out.filter(op=>!op.after);
  if(!ready.length)throw Error('동기화 대기열 순서 오류');
  const batch=boundedBatch(ready.filter(op=>op.sealed||force||!nextSaveDelay()),SYNC_BATCH_OPS,{client,ops:[],pending:true},wireOp);
  if(!batch.length)break;
  for(const op of batch)op.sealed=true;
  if(work.out.every(op=>op.sealed)){firstEdit=0;lastEdit=0}
  await durable();
  const {results}=await post('/sync',{client,ops:batch.map(wireOp),pending:true});
  if(composingInput())return; // Retry the same sealed requests after composition, preserving their payloads.
  collectDraft();
  accept(results);
  await durable();
 }
 while(work.logs.length){
  const sid=work.logs[0].session,events=boundedBatch(work.logs.filter(row=>row.session===sid),LOG_BATCH_EVENTS,{session:sid,events:[]});
  await post('/log',{session:sid,events});
  const ids=new Set(events.map(row=>row.id));
  work.logs=work.logs.filter(row=>!ids.has(row.id));
  await durable();
 }
 await pull();
 collectDraft();
 if(work.out.length||composingInput())return;
 const activeRemote=work.entities['note:'+active.id];
 work.lastSaved=activeRemote?.updated||work.lastSaved;
 await durable();
 collectDraft();
 if(work.out.length||composingInput())return;
 refreshView();
}
async function run(force=false){
 if(inflight)return inflight;
 inflight=(async()=>{
  try{
   await exchange(force);failure=0;
   setStatus(conflict?'충돌 발생 · 복사본 또는 이력 확인':work.out.length?'저장 대기 중':'서버 연결됨 · 동기화 완료');
  }catch(err){
   failure++;
   setStatus(err.auth?'동기화 실패 · 다시 로그인':!navigator.onLine||err instanceof TypeError?'오프라인 · 이 기기에 저장':'동기화 실패 · 변경 보관 중');
   throw err;
  }finally{
   inflight=null;
   schedule(failure?Math.min(60000,3000*2**Math.min(failure,5)):composingInput()?750:work.out.length?Math.max(50,nextSaveDelay()):document.hidden?20000:3000);
  }
 })();
 return inflight;
}
async function flush(){
 do{
  if(composingInput())throw Error('한글 조합을 마친 후 동기화하세요.');
  collectDraft();await run(true);
 }while(work.out.length||work.logs.length);
}
function logs(rows){
 if(!rows.length)return;
 work.logs.push(...clone(rows));durable();schedule(250);
}
function addScript(src){
 return new Promise((resolve,reject)=>{
  const script=document.createElement('script');script.src=src;
  script.onload=resolve;script.onerror=()=>reject(Error(src));document.head.append(script);
 });
}
function textButton(text,fn,parent){
 const b=document.createElement('button');b.textContent=text;b.onclick=fn;parent.append(b);return b;
}
async function conflictUI(root,action){
 await flush();
 root.replaceChildren();
 const copies=data.docs.filter(d=>d.id.startsWith('conflict-'));
 if(!copies.length){root.textContent='확인할 복사본이 없습니다.';return}
 const select=el('select');select.setAttribute('aria-label','비교할 복사본');
 for(const doc of copies)select.add(new Option(doc.title,doc.id));
 const comparison=el('div');root.append(select,comparison);
 const compare=action(async()=>{
  const id=select.value;
  const {original,copy,inferred,duplicate}=await request('/sync/conflict?id='+encodeURIComponent(id));
  if(select.value!==id)return;
  comparison.replaceChildren(el('p','',duplicate?'제목을 제외한 내용과 첨부가 같은 복사본입니다.':inferred?'같은 제목으로 찾은 원본 후보입니다.':'서버에서 확인한 두 버전입니다.'));
  for(const [label,item] of [['원본',original],['복사본',copy]]){
   comparison.append(el('h3','',label));
   if(!item){comparison.append(el('p','','연결된 원본을 찾지 못했습니다.'));continue}
   comparison.append(el('p','',(item.value?.title||'삭제된 노트')+' · '+new Date(item.updated).toLocaleString('ko-KR')));
   const body=el('div');body.innerHTML=initialSafeHTML(item.value?.html);
   const preview=el('pre','',body.textContent);preview.style.whiteSpace='pre-wrap';comparison.append(preview);
   const raw=el('details');raw.append(el('summary','','서식과 첨부 정보'),el('pre','',JSON.stringify(item.value,null,2)));comparison.append(raw);
   const history=await request('/sync/history?id='+encodeURIComponent(item.id));
   const choice=el('select');choice.setAttribute('aria-label',label+'의 복구 버전');
   for(const row of history)choice.add(new Option(new Date(row.updated).toLocaleString('ko-KR')+' · '+row.reason,row.seq));
   if(history.length){
    comparison.append(choice);
    textButton('선택한 버전을 복구 복사본으로 저장',action(async()=>{
     const recovered=await post('/sync/recover',{id:item.id,seq:Number(choice.value)});
     await flush();toast('복구 완료 · '+recovered.value.title);
    }),comparison);
   }
  }
  textButton('이 복사본 삭제',action(async()=>{
   if(!confirm('이 복사본만 삭제하시겠습니까? '+copy.value.title))return;
   await flush();
   const response=await post('/sync',{client,ops:[{op:uuid(),kind:'note',id:copy.id,base:copy.revision,value:null}]});
   if(response.results[0].status==='conflict')throw Error('복사본이 변경됐습니다. 다시 비교한 뒤 선택하세요.');
   await flush();return conflictUI(root,action);
  }),comparison);
 });
 select.onchange=compare;await compare();
}
function adminUI(){
 const dlg=document.createElement('dialog'),title=document.createElement('h2'),detail=document.createElement('pre');
 title.textContent='개인 서버 관리';detail.style.whiteSpace='pre-wrap';
 const tools=document.createElement('div');dlg.append(title,tools,detail);document.body.append(dlg);
 let statusText='',manualCopy=null;
 const copyFeedback=document.createElement('span');copyFeedback.setAttribute('role','status');
 function clearCopy(){statusText='';copyStatus.disabled=true;copyFeedback.textContent='';manualCopy?.remove();manualCopy=null}
 const show=(fn,isStatus=false)=>async()=>{
  clearCopy();
  try{
   const v=await fn();
   if(v!==undefined){
    detail.textContent=JSON.stringify(v,null,2);
    clearCopy();
    if(isStatus){statusText=detail.textContent;copyStatus.disabled=false}
   }
  }catch(e){clearCopy();detail.textContent=e.message}
 };
 const info=show(()=>request('/sync/admin'),true);
 textButton('서버 상태',info,tools);
 const copyStatus=textButton('서버 상태 복사',async()=>{
  if(!statusText)return;
  const value=statusText;
  copyFeedback.textContent='';manualCopy?.remove();manualCopy=null;
  if(navigator.clipboard?.writeText){
   try{await navigator.clipboard.writeText(value);if(value===statusText)copyFeedback.textContent='복사 완료';return}catch{}
  }
  if(value!==statusText)return;
  // Ordinary HTTP has no Clipboard API. Keep the selection in the modal.
  const field=document.createElement('textarea');field.value=value;field.readOnly=true;
  field.setAttribute('aria-label','서버 상태 복사할 텍스트');
  field.style.cssText='position:absolute;left:-9999px;top:0;opacity:0';
  dlg.append(field);field.focus();field.select();field.setSelectionRange(0,value.length);
  let copied=false;
  try{copied=document.execCommand('copy')}catch{}
  if(copied){field.remove();copyFeedback.textContent='복사 완료'}
  else{
   manualCopy=field;field.style.cssText='display:block;width:100%;min-height:140px';
   field.focus();field.select();field.setSelectionRange(0,value.length);
   copyFeedback.textContent='자동 복사가 제한됩니다. 선택된 텍스트를 길게 눌러 복사하세요.';
  }
 },tools);
 copyStatus.disabled=true;tools.append(copyFeedback);
 textButton('지금 동기화',show(async()=>{await flush();return request('/sync/admin')},true),tools);
 textButton('백업 만들기',show(async()=>{await flush();return post('/sync/backup',{})}),tools);
 textButton('백업 다운로드',show(async()=>{await flush();location.assign('/backup')}),tools);
 textButton('ZIP 이전·복원',()=>document.getElementById('enRestoreFile').click(),tools);
 textButton('업데이트 확인',show(()=>post('/sync/update-check',{})),tools);
 textButton('충돌 복사본 비교·정리',show(()=>conflictUI(detail,show)),tools);
 textButton('현재 노트 이력',show(async()=>{
  const id=active.id,rows=await request('/sync/history?id='+encodeURIComponent(id));
  detail.textContent='';
  for(const row of rows){
   const line=document.createElement('div');line.textContent=new Date(row.updated).toLocaleString('ko-KR')+' · '+row.reason+' ';
   textButton('복구 복사본 만들기',show(async()=>{const item=await post('/sync/recover',{id,seq:row.seq});await run();return item.value?.title}),line);
   detail.append(line);
  }
 }),tools);
 textButton('로그인 화면',()=>window.open('/login','_blank','noopener'),tools);
 textButton('로그아웃',show(async()=>{await flush();await post('/auth/logout',{});writeStorage('localStorage',authKey,'');await dbRequest('readwrite',table=>table.delete(cacheKey));location.assign('/login')}),tools);
 textButton('닫기',()=>dlg.close(),tools);
 textButton('서버 관리',()=>{dlg.showModal();info()},$('enLogs').parentElement);
}
function mobileUI(){
 const css=document.createElement('style');
 css.textContent='@media(max-width:740px){header{height:auto;flex-wrap:wrap;min-height:54px;padding:4px}#saveStatus{display:inline}.shell{height:calc(100dvh - 90px)}.workspace{overscroll-behavior:contain}.toolbar button,.en-bar button{min-height:38px}.en-mobile-tools button{min-height:38px}.en-mobile-tools{display:flex;gap:4px;flex-wrap:wrap}}@media(min-width:741px){.en-mobile-tools{display:none}}';
 document.head.append(css);
 const tools=document.createElement('div');tools.className='en-mobile-tools';
 for(const [name,text] of [['math','수식'],['frac','분수'],['sqrt','루트'],['sub','아래첨자'],['cases','조건식'],['pi','π']]){
  const b=textButton(text,()=>execute(byName(name),currentRange()),tools);b.onmousedown=e=>e.preventDefault();
 }
 for(const [kind,label] of [['note','필기'],['pdf','PDF'],['split','분할']])textButton(label,()=>window.EN_SET_LAYOUT(kind),tools);
 $('toolbar').after(tools);
 const pane=$('enPdfScroll');let start=0,scale=1;
 const distance=e=>Math.hypot(e.touches[0].clientX-e.touches[1].clientX,e.touches[0].clientY-e.touches[1].clientY);
 pane.addEventListener('touchstart',e=>{if(e.touches.length===2){start=distance(e);scale=1}},{passive:true});
 pane.addEventListener('touchmove',e=>{if(start&&e.touches.length===2){e.preventDefault();scale=distance(e)/start}},{passive:false});
 pane.addEventListener('touchend',()=>{if(start&&Math.abs(scale-1)>.08)window.EN_ZOOM_PDF(scale);start=0},{passive:true});
 pane.addEventListener('touchcancel',()=>{start=0},{passive:true});
}
function readStorage(which,key){try{return window[which].getItem(key)}catch{return null}}
function writeStorage(which,key,value){try{window[which].setItem(key,value)}catch{}}
function exitDraft(key){
 try{return JSON.parse(readStorage('localStorage','enCloudExit:'+key))}catch{return null}
}
function saveExitDraft(){
 collectDraft();
 const {saveNumber,active,out,logs,syncClient}=work;
 if(out.length||logs.length)
  writeStorage('localStorage','enCloudExit:'+cacheKey,JSON.stringify({saveNumber,active,out,logs,syncClient}));
}
async function start(){
 const candidate=readStorage('sessionStorage','enCloudClient')||readStorage('localStorage','enCloudLastClient')||uuid();
 let saved;
 try{db=await openDatabase();await claimCache(candidate);saved=await dbRequest('readonly',table=>table.get(cacheKey))}
 catch{db=null;await claimCache(candidate)}
 window.addEventListener('pagehide',()=>writeStorage('localStorage','enCloudReleased:'+cacheKey,cacheOwner));
 work=saved||{active:null,cursor:null,entities:{},out:[],logs:[],lastSaved:null};
 const initialKey=cacheKey,journal=exitDraft(initialKey);
 const recover=journal?.saveNumber>(work.saveNumber||0)&&Array.isArray(journal.out)&&Array.isArray(journal.logs);
 if(recover)Object.assign(work,journal);
 client=work.syncClient||cacheKey;work.syncClient=client;
 try{await session();await pull()}
 catch(err){
  if(!saved&&!recover){if(err.auth){location.replace('/login');return}throw err}
  setStatus(err.auth?'다시 로그인 · 초안 보관 중':'오프라인 · 이 기기에 저장');
 }
 window.EN_INITIAL=modelState(visible());
 if(!window.EN_INITIAL.docs.length){const id=uuid();window.EN_INITIAL.docs.push({id,title:'새 노트',html:'',updated:Date.now()});window.EN_INITIAL.active=id}
 for(const d of window.EN_INITIAL.docs)d.html=initialSafeHTML(d.html);
 window.EN_SYNC={capture,flush,logs,queueDraft,composingInput,exportRevision(id){
  const item=work.entities['note:'+id];
  if(!item?.value||work.out.some(op=>op.kind==='note'&&op.id===id)||active.id!==id||!same(normalize('note',active),normalize('note',item.value)))throw Error('현재 노트와 서버 내용이 다릅니다. 동기화 후 다시 내보내세요.');
  return item.revision;
 }};
 await addScript('/cloud-core.js');
 await addScript('/app-extra.js');
 const model=visible();
 shadow=new Map([...readView()].map(([key,item])=>[key,{...item,revision:viewRevision(model.get(key))}]));
 booting=false;
 await durable();
 if(db&&journal)writeStorage('localStorage','enCloudExit:'+initialKey,'');
 adminUI();mobileUI();
 window.addEventListener('online',()=>schedule(0));
 window.addEventListener('offline',()=>setStatus('오프라인 · 이 기기에 저장'));
 document.addEventListener('visibilitychange',()=>{if(document.hidden)collectDraft();else schedule(0)});
 editor.addEventListener('focusout',()=>schedule(0));
 $('docTitle').addEventListener('focusout',()=>schedule(0));
 $('docTitle').addEventListener('compositionstart',()=>{titleComposing=true});
 $('docTitle').addEventListener('compositionend',()=>{titleComposing=false;queueDraft()});
 window.addEventListener('pagehide',saveExitDraft);
 if(window.isSecureContext&&navigator.serviceWorker)navigator.serviceWorker.register('/cloud-sw.js').catch(()=>setStatus('오프라인 앱 설치 실패'));
 schedule(0);
}
function initialSafeHTML(html){
 const t=document.createElement('template');t.innerHTML=String(html||'');
 for(const n of [...t.content.querySelectorAll('*')]){
  if(!['SPAN','DIV','P','BR','B','STRONG','I','EM','U','H1','H2','H3','H4','UL','OL','LI','BLOCKQUOTE','SUP','SUB','FONT','IMG','S','STRIKE','DEL','MARK'].includes(n.tagName)){n.remove();continue}
  for(const a of [...n.attributes])if(/^on/i.test(a.name)||['href','srcdoc','id','formaction'].includes(a.name)||a.name==='src'&&(n.tagName!=='IMG'||!/^\/capture\?id=[a-f0-9]{64}$/.test(a.value))||a.name==='style'&&/url\(|expression\(|@import/i.test(a.value))n.removeAttribute(a.name);
 }
 return t.innerHTML;
}
start().catch(err=>setStatus('클라우드 시작 실패 · '+err.message));
})();
