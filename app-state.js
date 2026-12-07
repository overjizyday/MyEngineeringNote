/* Serialized server saves, per-tab recovery drafts and connectivity. */
'use strict';
(()=>{
 const E=id=>document.getElementById(id);
 const prefix='EngineeringNote-draft-v1:';
 const client=Date.now().toString(36)+'-'+Math.random().toString(36).slice(2,12);
 const key=prefix+client;
 let ready=false, stopped=false, base='', busy=null, conflict=false, connected=true, localOK=true, queued=false, lastPeers=0, lastBackup='', saveGeneration=0;
 function status(message){E('saveStatus').textContent=message;E('saveStatus').title=lastPeers+'개 활성 탭 · '+(lastBackup?'최근 자동 백업 '+lastBackup:'자동 백업 기록 없음');}
 function localDraft(raw){
  try{localStorage.setItem(key,JSON.stringify({version:1,time:Date.now(),revision:window.EN_REVISION,state:JSON.parse(raw),pendingLogs:window.EN_PENDING_LOGS?.()||[]}));localOK=true}
  catch{localOK=false}
 }
 function clearDraft(){
  if(window.EN_PENDING_LOGS?.().length){localDraft(JSON.stringify(data));return}
  try{localStorage.removeItem(key)}catch{}
 }
 function current(){snapshotActiveNote();return JSON.stringify(data)}
 function markFailure(message){status(message+(localOK?' · 임시 보존':' · 복구 파일 저장 필요'))}
 function pending(){return ready&&!stopped&&!window.EN_LOAD_FAILED&&current()!==base}
 function request(){
  if(!ready||stopped||window.EN_LOAD_FAILED)return Promise.resolve(false);
  const raw=JSON.stringify(data);
  if(raw===base&&!busy){clearDraft();if(connected&&!conflict)status('✓ 서버 저장됨');return Promise.resolve(true)}
  localDraft(raw);
  if(conflict){markFailure('다른 기기에서 변경됨');return Promise.resolve(false)}
  queued=true;
  if(!busy)busy=drain().finally(()=>{busy=null});
  return busy;
 }
 async function drain(){
  while(queued&&!stopped){
   queued=false;
   const raw=JSON.stringify(data);
   if(raw===base){clearDraft();continue}
   localDraft(raw);saveGeneration++;status('서버 저장 중…');
   try{
    const r=await fetch('/state',{method:'POST',headers:{'Authorization':'Bearer '+window.EN_TOKEN,'X-State-Revision':window.EN_REVISION,'Content-Type':'application/json'},body:raw,signal:AbortSignal.timeout(30000)});
    if(r.status===409){conflict=true;markFailure('다른 기기에서 변경됨');return false}
    if(!r.ok)throw Error('저장 실패 '+r.status);
    const result=await r.json();
    if(typeof result.revision!=='string')throw Error('저장 응답 오류');
    window.EN_REVISION=result.revision;base=raw;connected=true;
    if(JSON.stringify(data)!==base){localDraft(JSON.stringify(data));queued=true}
    else{clearDraft();status('✓ 서버 저장됨')}
   }catch{connected=false;markFailure('서버 미저장');return false}
  }
  return !stopped&&!conflict&&JSON.stringify(data)===base;
 }
 function stash(){if(!ready||stopped||window.EN_LOAD_FAILED)return;const raw=current();if(raw!==base||busy||window.EN_PENDING_LOGS?.().length)localDraft(raw)}
 async function flush(){
  clearTimeout(saveTimer);
  snapshotActiveNote();
  const ok=await request();
  if(!ok)throw Error(conflict?'다른 기기와 저장 충돌 · 긴급 복구 파일을 저장하세요.':'서버에 저장하지 못했습니다. 긴급 복구 파일을 저장하세요.');
  return true;
 }
 async function health(){
  if(!ready||stopped||window.EN_LOAD_FAILED)return;
  const generation=saveGeneration;
  try{
   const r=await fetch('/health',{headers:{'Authorization':'Bearer '+window.EN_TOKEN,'X-Client-ID':client},cache:'no-store',signal:AbortSignal.timeout(8000)});
   if(!r.ok)throw Error('연결 오류');
   const info=await r.json();connected=true;lastPeers=info.active_tabs;lastBackup=info.last_backup||'';
   if(generation!==saveGeneration)return;
   if(!busy&&info.revision!==window.EN_REVISION&&pending()){
    // Retry first: the previous request might have succeeded but its response was lost.
    if(!conflict)await request();
   }else if(!busy&&info.revision!==window.EN_REVISION){
    status('새 서버 데이터 있음 · 새로고침');
   }else if(!busy&&pending()&&!conflict)await request();
   else if(conflict)markFailure('다른 기기에서 변경됨');
   else if(!busy)status('✓ 서버 연결됨');
  }catch{connected=false;status('서버 연결 끊김'+(pending()?(localOK?' · 임시 보존':' · 복구 파일 저장 필요'):''))}
 }
 function recoveryFile(snapshot){
  const payload={format:'mathnote-v1',...snapshot.state,engineeringNoteRecovery:{version:1,revision:snapshot.revision,time:snapshot.time,pendingLogs:snapshot.pendingLogs||[]}};
  download('EngineeringNote-recovery-'+new Date(snapshot.time).toISOString().replace(/[:.]/g,'-')+'.json',JSON.stringify(payload,null,2),'application/json');
 }
 function emergency(){const raw=current();recoveryFile({state:JSON.parse(raw),revision:window.EN_REVISION,time:Date.now(),pendingLogs:window.EN_PENDING_LOGS?.()||[]})}
 function drafts(){
  const found=[];
  try{for(let i=0;i<localStorage.length;i++){const k=localStorage.key(i);if(!k?.startsWith(prefix))continue;try{const d=JSON.parse(localStorage.getItem(k));if(d?.version===1&&Array.isArray(d.state?.docs))found.push({k,...d})}catch{}}}catch{}
  return found.sort((a,b)=>b.time-a.time);
 }
 function recoveryDialog(){
  const dlg=el('dialog');dlg.append(el('h2','','서버 연결 / 필기 복구'),el('p','',E('saveStatus').textContent),el('p','','미저장 필기는 이 브라우저에 임시 보존됩니다. 복구 JSON에는 필기와 연결 정보만 포함되며 PDF/이미지 원본은 서버에 남아 있습니다. 공용 기기에서는 복구 파일을 저장한 후 임시 보존본을 삭제하세요.'));
  const save=el('button','','현재 상태 긴급 JSON 저장');save.onclick=emergency;dlg.append(save);
  const retry=el('button','','서버 다시 연결 / 저장');retry.onclick=()=>{health();dlg.close()};dlg.append(retry);
  for(const d of drafts()){
   const row=el('div','en-logrow'),label=el('p','',new Date(d.time).toLocaleString()+' · '+d.state.docs.length+'개 노트');
   const down=el('button','','JSON 다운로드');down.onclick=()=>recoveryFile(d);
   const restore=el('button','','현재 노트 복사본으로 복구');
   restore.onclick=()=>{
    const note=d.state.docs.find(n=>n.id===d.state.active)||d.state.docs[0];
    if(!note||!confirm('임시 보존된 현재 노트를 새 노트로 복사할까요? 기존 노트는 변경하지 않습니다.'))return;
    if(conflict||window.EN_LOAD_FAILED){toast('먼저 복구 JSON을 다운로드하고 최신 서버 화면으로 새로고침하세요.');return}
    persist();
    const copy=JSON.parse(JSON.stringify(note));copy.id=uid();copy.title=(copy.title||'노트')+' (복구)';copy.html=sanitize(copy.html);copy.folderId=null;copy.lectures=[];copy.runningLecture=null;copy.updated=Date.now();
    data.docs.unshift(copy);loadDoc(copy);persist();dlg.close();
   };
   const del=el('button','','임시 보존본 삭제');del.onclick=()=>{if(confirm('이 브라우저의 임시 보존본을 삭제할까요?')){try{localStorage.removeItem(d.k)}catch{}row.remove()}};
   row.append(label,down,restore,del);dlg.append(row);
  }
  const close=el('button','','닫기');close.onclick=()=>dlg.close();dlg.append(close);document.body.append(dlg);dlg.addEventListener('close',()=>dlg.remove(),{once:true});dlg.showModal();
 }
 function start(){
  clearTimeout(saveTimer);snapshotActiveNote();base=JSON.stringify(data);ready=true;
  const btn=el('button','side-action','서버 연결 / 필기 복구');E('enBackup').before(btn);btn.onclick=recoveryDialog;
  if(drafts().length)toast('이 브라우저에 미저장 필기 복구본이 있습니다. 사이드바에서 확인하세요.');
  status(window.EN_LOAD_FAILED?'서버 연결 실패':'✓ 서버 연결됨');
  health();setInterval(health,15000);
  window.addEventListener('online',health);
  window.addEventListener('offline',()=>{stash();connected=false;status('서버 연결 끊김')});
  document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='hidden')stash();else health()});
  window.addEventListener('beforeunload',e=>{stash();if(pending()||busy){e.preventDefault();e.returnValue=''}});
 }
 window.EN_SAVE={request,flush,start,stash,emergency,logsChanged(){if(!ready||stopped)return;if(window.EN_PENDING_LOGS?.().length||pending()||busy)stash();else clearDraft()},stop(){stopped=true},health};
})();
