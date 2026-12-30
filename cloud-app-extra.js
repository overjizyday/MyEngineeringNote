/* EngineeringNote v0.3.6: local PDF workspace and lecture journal. */
'use strict';
(()=>{
const E=id=>document.getElementById(id), svgNS='http://www.w3.org/2000/svg';
const st=E('enStage'), overlay=E('enOverlay'), scroll=E('enPdfScroll');
let pdf=null, meta=null, requestNo=0, tool='select', drag=null, pending=false, restoreRange=null, showMarks=true, hitId=null, searchHits=[], searchIndex=-1, searchTerm='', filterMode=false, layout='split';
let session=null, baseline='', baselinePlain='', baselineHTML='', editTimer=0, editTime=0, sessionRows=[], logFailed=false, pageTagPending=false;
const now=()=>Date.now(), stamp=t=>new Date(t).toISOString(), safeName=s=>(s||'lecture').replace(/[\\/:*?"<>|]/g,'_');
function fmt(ms){const s=Math.max(0,Math.floor(ms/1000));return [Math.floor(s/3600),Math.floor(s/60)%60,s%60].map(x=>String(x).padStart(2,'0')).join(':')}
function url(path,params){return path+'?'+new URLSearchParams(params)}
async function api(path,body,raw=false){const options=body===undefined?{}:{method:'POST',headers:{'X-Local-Token':window.EN_TOKEN,'Content-Type':body instanceof Blob?'application/octet-stream':'application/json'},body:body instanceof Blob?body:JSON.stringify(body)};const r=await fetch(path,{...options,headers:window.EN_AUTH_HEADERS?window.EN_AUTH_HEADERS(options.headers):options.headers});if(!r.ok){let e;try{e=(await r.json()).error}catch{}throw Error(e||'요청 실패 '+r.status)}return raw?r.blob():r.json()}
function syncPost(path,obj){const x=new XMLHttpRequest();x.open('POST',path,false);x.setRequestHeader('X-Local-Token',window.EN_TOKEN);x.setRequestHeader('Content-Type','application/json');x.send(JSON.stringify(obj));if(x.status!==200)throw Error('저장 오류')}
function dlBlob(name,blob){const a=el('a');a.href=URL.createObjectURL(blob);a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),3000)}
function gotoDownload(path,name){const a=el('a');a.href=path;a.download=name;a.click()}
function say(t){E('enPdfStatus').textContent=t}
function filesOf(d=active){return d.pdfs||(d.pdfs=[])}
function marksOf(p=pdf){return p?(p.marks||(p.marks=[])):[]}
function noteLatex(){try{return childrenLatex(editor,false)}catch{return clean(editor.innerText)}}
function plainNote(){return clean(editor.innerText)}
function delta(a,b){let i=0,j=0;while(i<a.length&&i<b.length&&a[i]===b[i])i++;while(j<a.length-i&&j<b.length-i&&a[a.length-1-j]===b[b.length-1-j])j++;return {offset:i,removed:a.slice(i,a.length-j),inserted:b.slice(i,b.length-j)}}
function cursorInfo(){const r=liveRange()||savedRange;if(!validRange(r))return null;const n=r.startContainer.nodeType===1?r.startContainer:r.startContainer.parentElement;return {path:pathFor(r.startContainer),offset:r.startOffset,slot:n?.closest('.slot')?.dataset.slot||null}}
function event(type,details={},t=now(),deferLog=false){
 if(!session)return;sessionRows.push({id:uid(),session:session.id,at:stamp(t),elapsed_ms:Math.max(0,t-session.start),type,note_id:active.id,note_title:E('docTitle').value,pdf_id:pdf?.id||null,pdf_name:pdf?.name||null,page:pdf?.page||null,...details});if(!deferLog)flushRows();
}
let exportWritingLogs=false;
function flushRows(){if(exportWritingLogs||!sessionRows.length)return;if(window.EN_SYNC){window.EN_SYNC.logs(sessionRows);sessionRows=[];return}try{const groups={};for(const r of sessionRows)(groups[r.session]||(groups[r.session]=[])).push(r);for(const [sid,rows] of Object.entries(groups)){syncPost('/log',{session:sid,events:rows});sessionRows=sessionRows.filter(r=>r.session!==sid)}logFailed=false}catch(e){logFailed=true;E('saveStatus').textContent='로그 저장 실패';console.error(e)}}
function flushEdit(deferLog=false){clearTimeout(editTimer);editTimer=0;if(!session){editTime=0;return}const tex=noteLatex(),plain=plainNote(),html=cleanEditorHTML();if(tex!==baseline||plain!==baselinePlain||html!==baselineHTML){event('note_edit',{latex_delta:delta(baseline,tex),text_delta:delta(baselinePlain,plain),html_delta:delta(baselineHTML,html),cursor:cursorInfo()},editTime||now(),deferLog);baseline=tex;baselinePlain=plain;baselineHTML=html}editTime=0}
function queueEdit(){if(!session)return;if(!editTime)editTime=now();clearTimeout(editTimer);editTimer=setTimeout(flushEdit,900)}
const clockLabel=el('span','en-start-clock');E('enTimer').after(clockLabel);function sessionUI(){const last=session||(active.lectures||[]).at(-1);clockLabel.hidden=!last;if(last){const d=new Date(last.start);clockLabel.textContent='시작 '+[d.getHours(),d.getMinutes(),d.getSeconds()].map(x=>String(x).padStart(2,'0')).join(':');clockLabel.title=d.toLocaleString('ko-KR',{hour12:false})} E('enStart').disabled=!!session;E('enStop').disabled=!session;E('enTimer').classList.toggle('live',!!session);E('enTimer').textContent=session?'● '+fmt(now()-session.start):'00:00:00'}
setInterval(()=>{sessionUI();if(logFailed)flushRows()},1000);
function startLecture(){if(session)return;session={id:uid(),start:now(),title:E('docTitle').value};(active.lectures||(active.lectures=[])).push(session);active.runningLecture=session.id;baseline=noteLatex();baselinePlain=plainNote();baselineHTML=cleanEditorHTML();event('lecture_start',{latex:baseline,text:baselinePlain,html:baselineHTML});if(pdf)event('page_view');persist();sessionUI();toast('강의 기록을 시작했습니다.')}
function stopLecture(reason='user'){if(!session)return;flushEdit();event('lecture_end',{reason,latex:noteLatex(),text:plainNote()});session.end=now();active.runningLecture=null;session=null;persist();sessionUI();toast('강의 기록을 종료했습니다.')}
E('enStart').onclick=startLecture;E('enStop').onclick=()=>stopLecture();
const originalSchedule=scheduleSave;scheduleSave=function(){originalSchedule();queueEdit()};
const originalLoadEN=loadDoc;loadDoc=function(d){if(session&&d!==active)stopLecture('note_switch');originalLoadEN(d);openNotePdf();filterMode=false;updateFilter();resumeLecture()};
function resumeLecture(){session=(active.lectures||[]).find(x=>x.id===active.runningLecture&&!x.end)||null;baseline=noteLatex();baselinePlain=plainNote();baselineHTML=cleanEditorHTML();editTime=0;if(session)event('lecture_resume',{latex:baseline,text:baselinePlain,html:baselineHTML});sessionUI()}
document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='hidden'){flushEdit();flushRows();persist()}});window.addEventListener('pagehide',()=>{try{flushEdit();flushRows()}catch{} });
function openNotePdf(){cancelTool(false);pdf=filesOf().find(x=>x.id===active.pdfActive)||filesOf()[0]||null;active.pdfActive=pdf?.id||null;meta=null;searchHits=[];searchIndex=-1;searchTerm='';E('enQuery').value='';E('enSearchCount').textContent='';refreshSelect();pageTagPending=!!pdf;renderPage();}
function refreshSelect(){const s=E('enPdfSelect');s.replaceChildren();if(!filesOf().length)s.append(new Option('PDF 없음',''));for(const p of filesOf())s.append(new Option(p.name,p.id));s.value=pdf?.id||'';}
function choosePdf(id){if(pdf?.id===id)return;flushEdit();pdf=filesOf().find(x=>x.id===id)||null;active.pdfActive=pdf?.id||null;pageTagPending=true;searchHits=[];searchIndex=-1;E('enSearchCount').textContent='';refreshSelect();event('pdf_switch');persist();renderPage()}
E('enPdfSelect').onchange=e=>choosePdf(e.target.value);E('enOpen').onclick=E('enEmptyOpen').onclick=()=>E('enFile').click();
E('enFile').onchange=async e=>{const d=active;try{for(const file of e.target.files){say('PDF 가져오는 중: '+file.name);const result=await api('/upload',file);if(active!==d)throw Error('노트가 전환되었습니다. 다시 열어 주세요.');let p=filesOf().find(x=>x.id===result.id);if(!p){p={...result,name:file.name,page:1,zoom:0,marks:[],nextNum:1};filesOf().push(p)}choosePdf(p.id);event('pdf_open',{name:file.name});persist()}toast('PDF 가져오기 완료')}catch(err){toast(err.message);say(err.message)}finally{e.target.value=''}};
let sizedPage=null,sizedWidth=0;
function pageSize(){
 if(!meta||!pdf||!scroll.clientWidth)return false;
 st.style.width=pdf.zoom?meta.width*pdf.zoom+'px':'100%';
 const width=st.getBoundingClientRect().width;
 if(meta===sizedPage&&width===sizedWidth)return false;
 sizedPage=meta;sizedWidth=width;
 st.style.height=width*meta.height/meta.width+'px';
 E('enZoom').textContent=pdf.zoom?Math.round(pdf.zoom*100)+'%':'폭 맞춤';
 layoutWords();
 return true;
}
// PDF line metadata comes from the normal text extraction, not from style spans.
function pdfWordSeparator(left,right){
 return left.line!=null&&right.line!=null&&left.line!==right.line?'\n':' ';
}
function joinPDFWords(words){
 return words.map((word,i)=>word.t+(i+1<words.length?pdfWordSeparator(word,words[i+1]):'')).join('');
}
function layoutWords(){
 if(!meta||st.hidden)return;
 const h=st.clientHeight,frag=document.createDocumentFragment();
 meta.words.forEach((word,i)=>{
  const [a,b,c,d]=word.r;
  const s=el('span','',word.t+(i+1<meta.words.length?pdfWordSeparator(word,meta.words[i+1]):''));
  s.style.left=a*100+'%';s.style.top=b*100+'%';
  s.style.width=Math.max(0,(c-a)*100)+'%';s.style.height=Math.max(0,(d-b)*100)+'%';
  s.style.fontSize=Math.max(3,(d-b)*h*.83)+'px';
  frag.append(s);
 });
 E('enText').replaceChildren(frag);
}
async function renderPage({keepScroll=false}={}){const req=++requestNo;cancelTool(false);meta=null;overlay.replaceChildren();E('enText').replaceChildren();E('enStage').hidden=true;E('enEmpty').hidden=!!pdf;E('enPage').disabled=!pdf;for(const id of ['enPrev','enNext','enPlus','enMinus','enFit','enSearch','enThumb','enExport','enOrig','enImportant','enMarks'])E(id).disabled=!pdf;if(!pdf){E('enTotal').textContent='/ 0';say('PDF 없음');updateFilter();return}const p=pdf,n=p.page;E('enPage').value=n;E('enPage').max=p.pages;E('enTotal').textContent='/ '+p.pages;E('enPrev').disabled=n<=1;E('enNext').disabled=n>=p.pages;say('페이지 불러오는 중…');try{const m=await api(url('/page',{id:p.id,p:n}));if(req!==requestNo)return;meta=m;st.hidden=false;pageSize();const display=st.clientWidth;const scale=Math.max(1.25,Math.min(3.5,display/m.width*(window.devicePixelRatio||1)));const img=E('enImage');img.src=url('/render',{id:p.id,p:n,scale:scale.toFixed(2)});img.onload=()=>{if(req===requestNo)say(`${p.name} · p.${n} · ${marksOf().filter(x=>x.page===n).length}개 주석${m.words.length?'':' · 텍스트 레이어 없음'}`)};img.onerror=()=>{if(req===requestNo)say('PDF 렌더링 실패')};if(!keepScroll)scroll.scrollTo(0,0);drawMarks();updateFilter()}catch(err){if(req===requestNo){say(err.message);toast('PDF 읽기 실패: '+err.message)}}}
function setPage(n,{force=false}={}){if(!pdf)return;n=Math.max(1,Math.min(pdf.pages,Math.round(Number(n)||1)));if(n===pdf.page&&!force)return;flushEdit();pdf.page=n;pageTagPending=true;hitId=null;event('page_view');persist();renderPage()}
E('enPrev').onclick=()=>setPage(pdf.page-1);E('enNext').onclick=()=>setPage(pdf.page+1);E('enPage').onchange=e=>setPage(e.target.value);E('enPage').onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();setPage(e.target.value)}};
function zoom(factor){if(!pdf||!meta)return;pdf.zoom=Math.min(4,Math.max(.35,(pdf.zoom||st.clientWidth/meta.width)*factor));persist();renderPage({keepScroll:true})}
E('enPlus').onclick=()=>zoom(1.25);E('enMinus').onclick=()=>zoom(.8);E('enFit').onclick=()=>{if(!pdf)return;pdf.zoom=0;persist();renderPage({keepScroll:true})};let resizeTimer;new ResizeObserver(()=>{clearTimeout(resizeTimer);resizeTimer=setTimeout(()=>{if(pageSize())drawMarks()},80)}).observe(scroll);
function makeSvg(tag,attrs={}){const n=document.createElementNS(svgNS,tag);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,String(v));return n}
function rectAttrs(r){return {x:1000*Math.min(r[0],r[2]),y:1000*Math.min(r[1],r[3]),width:1000*Math.abs(r[2]-r[0]),height:1000*Math.abs(r[3]-r[1])}}
function shape(a,preview=false){const g=makeSvg('g',{class:preview?'preview':'mark','data-id':a.id||''});const [x0,y0,x1,y1]=a.rect.map(x=>x*1000);const r=rectAttrs(a.rect),c=a.color||'#2563eb';let node;const style={stroke:c,'stroke-width':2.2,'vector-effect':'non-scaling-stroke',fill:'none'};switch(a.type){case'circle':node=makeSvg('ellipse',{cx:r.x+r.width/2,cy:r.y+r.height/2,rx:r.width/2,ry:r.height/2,...style});break;case'arrow':{const line=makeSvg('line',{x1:x0,y1:y0,x2:x1,y2:y1,...style});g.append(line);const w=st.clientWidth||500,h=st.clientHeight||500,dx=(x1-x0)*w/1000,dy=(y1-y0)*h/1000,ang=Math.atan2(dy,dx),l=12;const pts=[[x1,y1],[x1-1000/w*l*Math.cos(ang-.5),y1-1000/h*l*Math.sin(ang-.5)],[x1-1000/w*l*Math.cos(ang+.5),y1-1000/h*l*Math.sin(ang+.5)]];node=makeSvg('polygon',{points:pts.map(p=>p.join(',')).join(' '),fill:c});break}case'highlight':node=makeSvg('rect',{...r,fill:c,'fill-opacity':.28,stroke:'none'});break;case'underline':node=makeSvg('line',{x1:r.x,y1:r.y+r.height,x2:r.x+r.width,y2:r.y+r.height,...style});break;case'point':node=makeSvg('circle',{cx:x0,cy:y0,r:2,fill:c});break;default:node=makeSvg('rect',{...r,...style,'stroke-dasharray':a.type==='capture'||a.type==='ref'||a.type==='quote'?'5 3':'none'});}g.append(node);if(a.linked||a.important||a.type==='point'){const x=Math.max(14,Math.min(986,r.x)),y=Math.max(14,Math.min(986,r.y));const w=st.clientWidth||500,h=st.clientHeight||500,rx=11*1000/w,ry=11*1000/h;g.append(makeSvg('ellipse',{cx:x,cy:y,rx,ry,fill:c,stroke:'#fff','stroke-width':1,'vector-effect':'non-scaling-stroke'}));const label=makeSvg('text',{x,y,'text-anchor':'middle','dominant-baseline':'central','font-size':12*1000/h,fill:'white','font-weight':'bold'});label.textContent=a.important?'★':String(a.num||'');g.append(label)}if(!preview){if(a.id===hitId)g.classList.add('en-hit');g.addEventListener('click',e=>{if(tool==='select'){e.stopPropagation();if(a.linked)jumpNote(a.id);else toast('주석 · '+a.type)}else if(tool==='erase'){e.stopPropagation();deleteMark(a.id)}})}return g}
function drawMarks(preview=null){overlay.replaceChildren();if(!pdf||!meta)return;if(showMarks){for(const a of marksOf().filter(x=>x.page===pdf.page))overlay.append(shape(a))}const hit=searchHits.find(x=>x.page===pdf.page);if(hit)for(const r of hit.rects)overlay.append(makeSvg('rect',{...rectAttrs(r),fill:'#f59e0b','fill-opacity':.3,stroke:'#c47b0d','stroke-width':1,'vector-effect':'non-scaling-stroke',class:'mark-search'}));if(preview)overlay.append(shape(preview,true));}
function setTool(t){if(!pdf||!meta){toast('먼저 PDF를 열어 주세요.');return}if(pending)return;if(filterMode){filterMode=false;updateFilter()}if(t!=='select'&&t!=='erase'){if(layout==='note')setLayout('split');restoreRange=currentRange();restoreRange.collapse(false);closeMenu()}tool=t;drag=null;overlay.classList.toggle('draw',t!=='select');for(const b of E('enTools').querySelectorAll('button'))b.classList.toggle('active',b.dataset.tool===t);say(t==='select'?'텍스트 선택 / 이동':t==='erase'?'삭제할 주석 위치를 클릭하세요.':'PDF에서 영역을 드래그하세요. Esc 취소');drawMarks()}
function cancelTool(restore=true){const r=restoreRange;tool='select';drag=null;overlay.classList.remove('draw');for(const b of E('enTools').querySelectorAll('button'))b.classList.toggle('active',b.dataset.tool==='select');if(restore&&validRange(r))place(r);restoreRange=null;drawMarks()}
for(const b of E('enTools').querySelectorAll('button')){b.addEventListener('mousedown',e=>e.preventDefault());b.onclick=()=>setTool(b.dataset.tool)}
function coords(e){const r=overlay.getBoundingClientRect();return [Math.max(0,Math.min(1,(e.clientX-r.left)/r.width)),Math.max(0,Math.min(1,(e.clientY-r.top)/r.height))]}
function nearestMark(x,y){const w=st.clientWidth||500,h=st.clientHeight||500;let best=null,dist=30;for(const a of marksOf().filter(x=>x.page===pdf.page).reverse()){const r=rectAttrs(a.rect),l=r.x/1000,t=r.y/1000,rgt=(r.x+r.width)/1000,b=(r.y+r.height)/1000;const d=Math.hypot(Math.max(l-x,0,x-rgt)*w,Math.max(t-y,0,y-b)*h);if(d<dist){dist=d;best=a}}return best}
overlay.addEventListener('pointerdown',e=>{if(e.button!==0||tool==='select'||pending)return;e.preventDefault();const [x,y]=coords(e);if(tool==='erase'){const a=nearestMark(x,y);if(a)deleteMark(a.id);return}drag={tool,from:[x,y],to:[x,y]};overlay.setPointerCapture(e.pointerId)});
overlay.addEventListener('pointermove',e=>{if(!drag)return;drag.to=coords(e);drawMarks({type:drag.tool,rect:[...drag.from,...drag.to],color:E('enColor').value,linked:false})});
overlay.addEventListener('pointerup',async e=>{if(!drag)return;const d=drag;drag=null;d.to=coords(e);let r=[...d.from,...d.to];const w=st.clientWidth,h=st.clientHeight;if(d.tool!=='point'&&Math.hypot((r[2]-r[0])*w,(r[3]-r[1])*h)<6){drawMarks();return}if(d.tool!=='arrow'&&d.tool!=='point')r=[Math.min(r[0],r[2]),Math.min(r[1],r[3]),Math.max(r[0],r[2]),Math.max(r[1],r[3])];if(d.tool==='point')r=[r[0],r[1],r[0],r[1]];await finishMark(d.tool,r)});
overlay.addEventListener('pointercancel',()=>{drag=null;drawMarks()});
function getWords(r){const [a,b,c,d]=r;return joinPDFWords((meta?.words||[]).filter(w=>{const x=(w.r[0]+w.r[2])/2,y=(w.r[1]+w.r[3])/2;return x>=a&&x<=c&&y>=b&&y<=d}))}
function safeInsertRange(r){if(!validRange(r))r=endRange();r=r.cloneRange();r.collapse(false);const n=r.startContainer.nodeType===1?r.startContainer:r.startContainer.parentElement;let w=n?.closest('.math,.theorem');while(w&&w.parentElement.closest('.math,.theorem'))w=w.parentElement.closest('.math,.theorem');return w?boundary(w,true):r}
let lastRef=null;function addRefNode(a,p,r,text=''){lastRef={doc:active.id,pdf:p.id,id:a.id};const n=el('span','en-ref'+(a.capture?' en-image':''));n.contentEditable='false';n.dataset.enRef=a.id;n.dataset.pdf=p.id;n.dataset.page=a.page;n.dataset.important=a.important?'1':'0';n.title=p.name+' · p.'+a.page+' · 클릭하여 원본 위치 이동';const label=el('span','en-ref-label',`${a.important?'★ ':''}#${a.num} · p.${a.page}`);n.append(label);if(a.capture){const im=el('img');im.src=url('/capture',{id:a.capture});im.alt='PDF 캡처 #'+a.num;im.draggable=false;n.append(im)}const f=document.createDocumentFragment();f.append(n,document.createTextNode(text?' '+text+' ':' '));insertFragment(f,safeInsertRange(r));pageTagPending=false;}
async function finishMark(t,r,quoteText=null){const p=pdf,d=active,range=restoreRange||currentRange();pending=true;flushEdit();let a={id:uid(),page:p.page,type:t,rect:r,color:E('enColor').value,linked:['ref','capture','point','quote'].includes(t)||E('enLinkShape').checked,created:stamp(now()),important:false};try{if(t==='capture'){say('캡처 이미지 저장 중…');const res=await api('/crop',{id:p.id,page:p.page,rect:r,annotations:showMarks?marksOf(p).filter(m=>m.page===p.page):[]});a.capture=res.id}if(t==='quote'){a.quote=quoteText??getWords(r);if(!a.quote){toast('텍스트를 추출할 수 없는 영역입니다. 캡처 기능을 이용하세요.');return}}if(active!==d||pdf!==p||p.page!==a.page)throw Error('페이지 또는 노트가 바뀌었습니다. 다시 시도하세요.');if(a.linked){a.num=p.nextNum||1;p.nextNum=a.num+1}record(true);enHistoryHold=true;marksOf(p).push(a);event('annotation_add',{annotation:a});if(a.linked){addRefNode(a,p,range,a.quote||'');event('note_reference',{annotation_id:a.id,number:a.num});flushEdit()}enHistoryHold=false;change(true);persist();hitId=a.id;toast(a.linked?`#${a.num} 연결 완료 · 바로 필기하세요.`:'PDF 주석 추가');}catch(e){toast(e.message)}finally{enHistoryHold=false;pending=false;cancelTool(false);drawMarks();say('p.'+p.page+' · '+marksOf(p).filter(x=>x.page===p.page).length+'개 주석');updateFilter()}}
function deleteMark(id){if(!pdf)return;flushEdit();const a=marksOf().find(x=>x.id===id);if(!a)return;record(true);for(const n of [...editor.querySelectorAll('[data-en-ref]')])if(n.dataset.enRef===id&&n.dataset.pdf===pdf.id)n.remove();pdf.marks=marksOf().filter(x=>x.id!==id);enMarkArchive.set(markArchiveKey(pdf,id),a);event('annotation_delete',{annotation_id:id,annotation:a});change(true);persist();drawMarks();toast('주석 및 연결 참조 삭제 · Ctrl+Z 복원');updateFilter()}
window.enHistoryEvent=event;window.enHistoryRefresh=()=>{drawMarks();updateFilter()};
E('enUndoMark').onclick=()=>{const a=marksOf().at(-1);if(a)deleteMark(a.id)};E('enHide').onclick=()=>{showMarks=!showMarks;E('enHide').textContent=showMarks?'주석 숨기기':'주석 표시';drawMarks()};E('enImportant').onclick=()=>{if(!pdf)return;const a=marksOf().find(x=>x.id===hitId)||marksOf().filter(x=>x.page===pdf.page).at(-1);if(!a){toast('먼저 주석을 만들거나 선택하세요.');return}record(true);a.important=!a.important;for(const n of editor.querySelectorAll('[data-en-ref]'))if(n.dataset.enRef===a.id){n.dataset.important=a.important?'1':'0';n.querySelector('.en-ref-label').textContent=`${a.important?'★ ':''}#${a.num} · p.${a.page}`}event('annotation_importance',{annotation_id:a.id,important:a.important});change(true);persist();drawMarks()};
function jumpNote(id){hitId=id;drawMarks();if(filterMode){filterMode=false;updateFilter()}const n=[...editor.querySelectorAll('[data-en-ref]')].find(x=>x.dataset.enRef===id);if(n){n.scrollIntoView({block:'center',behavior:'smooth'});n.classList.add('en-flash');setTimeout(()=>n.classList.remove('en-flash'),1500);place(boundary(n,true));}else toast('연결 필기가 삭제되었거나 다른 위치에 있습니다.')}
function jumpPdf(n){const p=filesOf().find(x=>x.id===n.dataset.pdf);if(!p){toast('연결된 PDF가 없습니다.');return}if(layout==='note')setLayout('split');if(pdf!==p)choosePdf(p.id);const id=n.dataset.enRef;if(id)lastRef={doc:active.id,pdf:p.id,id};const a=marksOf().find(x=>x.id===id);if(id&&!a)toast('원본 페이지로 이동합니다. 주석은 삭제되었습니다.');const target=Number(n.dataset.page)||1;if(target!==pdf.page)setPage(target);hitId=id||null;showMarks=true;E('enHide').textContent='주석 숨기기';drawMarks();const jump=()=>{if(a&&meta&&pdf===p&&pdf.page===target){const rr=rectAttrs(a.rect);scroll.scrollTo({top:Math.max(0,st.offsetTop+rr.y/1000*st.clientHeight-scroll.clientHeight*.4),left:Math.max(0,st.offsetLeft+rr.x/1000*st.clientWidth-scroll.clientWidth*.4),behavior:'smooth'})}};if(meta)jump();else setTimeout(jump,350)}
editor.addEventListener('click',e=>{const n=e.target.closest('.en-ref,.en-pagetag');if(n){e.preventDefault();e.stopPropagation();jumpPdf(n)}},true);
function pdfTextSelection(){
 const s=getSelection(),root=E('enText');
 if(!s?.rangeCount||s.isCollapsed||!root.contains(s.anchorNode)||!root.contains(s.focusNode))return null;
 const range=s.getRangeAt(0),text=range.toString().trim();
 return text?{range,text}:null;
}
// Handle PDF selections before editor/browser copy handlers, even if the
// last focused element belongs to the note editor.
document.addEventListener('copy',e=>{
 if(!e.clipboardData)return;
 const selected=pdfTextSelection();
 if(!selected)return;
 e.preventDefault();
 e.stopImmediatePropagation();
 e.clipboardData.setData('text/plain',selected.text);
},true);
E('enQuoteSelection').onmousedown=e=>e.preventDefault();
E('enQuoteSelection').onclick=()=>{
 if(!pdf||!meta)return;
 const selected=pdfTextSelection();
 if(!selected){toast('PDF의 글자를 드래그하거나 인용 도구로 영역을 선택하세요.');return}
 const r=selected.range.getBoundingClientRect(),b=st.getBoundingClientRect();
 const rect=[(r.left-b.left)/b.width,(r.top-b.top)/b.height,(r.right-b.left)/b.width,(r.bottom-b.top)/b.height].map(x=>Math.max(0,Math.min(1,x)));
 restoreRange=currentRange();
 finishMark('quote',rect,selected.text);
};
// Automatically tag the first new text at a PDF page transition, without interfering with IME or math slots.
function pageTagNode(){const n=el('span','en-pagetag',`p.${pdf.page}`);n.contentEditable='false';n.dataset.pdf=pdf.id;n.dataset.page=pdf.page;n.title=pdf.name;return n}
// v0.3.1: bookmark the insertion point before native IME edits, not a live Range
// (Chrome/Edge may replace its text node or report only the last committed syllable).
let pendingNativeTag=null,pendingCompositionTag=null,compositionActive=false;
function tagReady(){return pageTagPending&&pdf&&E('enAutoTag').checked&&!filterMode}
function tagLocationOK(r){if(!validRange(r))return false;const n=r.startContainer.nodeType===1?r.startContainer:r.startContainer.parentElement;return !n?.closest('.math,.theorem,.en-ref,.en-pasted-image,.en-pagetag,.en-note-ref')}
function tagPrefix(r){const prefix=document.createRange();prefix.selectNodeContents(editor);prefix.setEnd(r.startContainer,r.startOffset);return prefix.toString()}
function tagIntent(){if(!tagReady())return null;const r=liveRange();if(!r||!tagLocationOK(r))return null;return {doc:active,pdf:pdf.id,page:pdf.page,node:r.startContainer,path:pathFor(r.startContainer),offset:r.startOffset,prefix:tagPrefix(r),before:editor.textContent,selected:!r.collapsed}}
function tagBookmark(q){const matches=r=>tagLocationOK(r)&&tagPrefix(r)===q.prefix;for(const n of [q.node,nodeFor(q.path)]){if(n&&editor.contains(n)&&q.offset<=(n.nodeType===3?n.length:n.childNodes.length)){const r=point(n,q.offset);if(matches(r))return r}}
 // A native composition can replace the original DOM nodes: reconstruct the boundary
 // from the pre-composition text prefix, preferring the start of the newly typed text.
 const walk=document.createTreeWalker(editor,NodeFilter.SHOW_TEXT);let left=q.prefix.length,n,last=null;while(n=walk.nextNode()){if(left<n.length){const r=point(n,left);if(matches(r))return r;break}if(left===n.length)last=point(n,n.length);left-=n.length}return last&&matches(last)?last:null}
function commitNativeTag(q,text){if(!q||composing||compositionActive||!tagReady()||active!==q.doc||pdf.id!==q.pdf||pdf.page!==q.page)return false;if(editor.textContent===q.before&&!text)return false;let at=tagBookmark(q);if(!at&&text){const r=liveRange(),pt=v02TextPoint(r);if(pt&&pt.t.endsWith(text)){const candidate=point(pt.n,pt.o-text.length);if(tagLocationOK(candidate))at=candidate}}if(!at)return false;const selection=getSelection(),caret=liveRange();const f=document.createDocumentFragment();f.append(pageTagNode(),document.createTextNode(' '));pageTagPending=false;at.insertNode(f);if(caret&&validRange(caret)&&editor.contains(document.activeElement)){selection.removeAllRanges();selection.addRange(caret);savedRange=caret.cloneRange()}event('page_tag');return true}
function finishCompositionTag(q){if(!q||pendingCompositionTag!==q||compositionActive||composing)return;pendingCompositionTag=null;if(commitNativeTag(q,q.text||''))change(true)}
editor.addEventListener('compositionstart',()=>{const prior=pendingCompositionTag;compositionActive=true;pendingNativeTag=null;pendingCompositionTag=prior&&prior.doc===active&&prior.pdf===pdf?.id&&prior.page===pdf.page&&editor.textContent!==prior.before?prior:tagIntent()},true);
editor.addEventListener('beforeinput',e=>{if(e.isComposing||composing||compositionActive||e.inputType==='insertCompositionText'){if(!pendingCompositionTag)pendingCompositionTag=tagIntent();return}if(pendingCompositionTag){finishCompositionTag(pendingCompositionTag);if(pendingCompositionTag)return}if(e.inputType==='insertText')pendingNativeTag=tagIntent()},true);
editor.addEventListener('input',e=>{if(e.isComposing||composing||compositionActive)return;if(pendingCompositionTag){const q=pendingCompositionTag;q.text=q.text||e.data||'';finishCompositionTag(q);return}const q=pendingNativeTag;pendingNativeTag=null;if(e.inputType==='insertText')commitNativeTag(q,e.data||'')},true);
editor.addEventListener('compositionend',e=>{compositionActive=false;const q=pendingCompositionTag;if(!q)return;q.text=e.data||'';setTimeout(()=>finishCompositionTag(q),0)},true);
// Respect existing spaces, inline atoms, and paragraph boundaries.
function operatorNeighbor(r,dir){
 const scope=scopeOf(r.startContainer), block=n=>(n.nodeType===1?n:n.parentElement)?.closest('div,p,li,h1,h2,h3,h4,blockquote')||editor;
 const line=block(r.startContainer), all=units(scope), u=dir<0?all.slice().reverse().find(x=>cmp(x.b,r)<=0):all.find(x=>cmp(x.a,r)>=0);
 if(!u||u.atom?.tagName==='BR'||block(dir<0?u.b.startContainer:u.a.startContainer)!==line)return null;
 const gap=dir<0?u.b.cloneRange():r.cloneRange();const end=dir<0?r:u.a;gap.setEnd(end.startContainer,end.startOffset);
 if(clean(gap.toString())||gap.cloneContents().querySelector('br,div,p,li,h1,h2,h3,h4,blockquote'))return null;
 return u;
}
function operatorChar(u){return u&&!u.atom?u.a.startContainer.data.slice(u.a.startOffset,u.b.startOffset):''}
function operatorSpace(u){return /^[\t \u00a0\u2000-\u200a\u202f\u205f\u3000]$/u.test(operatorChar(u))}
function mathScope(r){
 const s=scopeOf(r.startContainer);
 return s===scopeOf(r.endContainer)&&s.closest('.math');
}
function hasLeftOperand(u){
 while(operatorSpace(u))u=operatorNeighbor(u.a,-1);
 return !!u&&(u.atom?.matches('.math')||/^[\p{L}\p{N})\]}∞′″%]$/u.test(u.atom?.matches('.symbol')?u.atom.textContent:operatorChar(u)));
}
let typedOperator=null;
document.addEventListener('pointerdown',()=>{typedOperator=null},true);
editor.addEventListener('input',()=>{typedOperator=null},true);
editor.addEventListener('compositionstart',()=>{typedOperator=null},true);
document.addEventListener('keydown',e=>{
 if(!['Shift','Alt','Control','Meta','>','-'].includes(e.key))typedOperator=null;
},true);
function insertSpacedOperator(r,token,isText){
 const a=r.cloneRange(),b=r.cloneRange();a.collapse(true);b.collapse(false);
 const pre=operatorSpace(operatorNeighbor(a,-1)),post=operatorSpace(operatorNeighbor(b,1));
 const text=isText?(pre?'':' ')+token+(post?'':' '):'';
 const q=isText?tagIntent():null,frag=document.createDocumentFragment();
 const node=isText?document.createTextNode(text):token;
 if(!isText&&!pre)frag.append(document.createTextNode(' '));
 frag.append(node);
 if(!isText&&!post)frag.append(document.createTextNode(' '));
 const tail=frag.lastChild;
 en03Cycle=null;closeMenu();record(true);clearHighlights();
 r.deleteContents();r.insertNode(frag);
 let caret=tail.nodeType===3?point(tail,tail.length):boundary(tail,true);
 if(post){const next=operatorNeighbor(caret,1);if(operatorSpace(next))caret=next.b;}
 place(caret);
 if(q)commitNativeTag(q,text);
 change(true);
 return node;
}
document.addEventListener('beforeinput',e=>{
 if(e.inputType!=='insertText'||e.isComposing||composing||compositionActive||!editor.contains(e.target))return;
 const prior=typedOperator;
 typedOperator=null;
 if(!['=','+','>','-'].includes(e.data))return;
 const r=selectedRange()||liveRange();
 if(!r||scopeOf(r.startContainer)!==scopeOf(r.endContainer))return;
 // Keep the raw shorthand contiguous until the script is committed.
 if((e.data==='+'||e.data==='-')&&r.collapsed&&pendingScriptOperator(r,e.data))return;
 const a=r.cloneRange();a.collapse(true);
 const before=operatorNeighbor(a,-1);
 if(e.data==='='&&operatorChar(before)===':')return;
 if(r.collapsed&&data.smart!==false&&!menu&&!slashInfo()){
  const matchesPrior=prior?.doc===active&&prior.node.isConnected&&prior.caret&&cmp(r,prior.caret)===0;
  const preceding=e.data==='='&&operatorChar(before)==='<'?operatorNeighbor(before.a,-1):null;
  const leftPrefix=operatorChar(preceding)==='!'?preceding:null;
  const sequence=(leftPrefix?'!<':matchesPrior?prior.key:operatorChar(before))+e.data;
  const rule=sequence.length>=2&&[...(data.smartRules||[]),...replacements].find(x=>x[0]===sequence);
  if(rule){
   if(leftPrefix)r.setStart(leftPrefix.a.startContainer,leftPrefix.a.startOffset);
   else if(matchesPrior){
    if(prior.node.nodeType===3)r.selectNodeContents(prior.node);else r.selectNode(prior.node);
   }else r.setStart(before.a.startContainer,before.a.startOffset);
   e.preventDefault();e.stopImmediatePropagation();closeMenu();record(true);
   const node=insertReplacement(rule,r);
   if(sequence==='!='&&rule[2]==='≠')typedOperator={key:sequence,node,caret:liveRange(),doc:active};
   return;
  }
 }
 if(!mathScope(r)||!(e.data==='='||e.data==='+'||e.data==='-'&&hasLeftOperand(before)))return;
 e.preventDefault();e.stopImmediatePropagation();
 const node=insertSpacedOperator(r,e.data,true);
 typedOperator={key:e.data,node,caret:liveRange(),doc:active};
},true);
const executeUnspaced=execute;
execute=function(c,r=currentRange(),q=''){
 if(c?.type==='symbol'&&['times','cdot','cdots'].includes(c.name)&&validRange(r)&&mathScope(r)){
  recent(c);insertSpacedOperator(r,symbolNode(c),false);return;
 }
 return executeUnspaced(c,r,q);
};
// Keep the note caret when using PDF navigation buttons; do not refocus during IME.
for(const id of ['enPrev','enNext'])E(id).addEventListener('mousedown',e=>{if(editor.contains(document.activeElement))e.preventDefault()});
// Clipboard files use the same on-disk image store as PDF crops.
async function imageForDisk(file){if(['image/png','image/jpeg'].includes(file.type))return file;const bitmap=await createImageBitmap(file);try{if(bitmap.width*bitmap.height>40_000_000)throw Error('사진 해상도 제한: 4천만 픽셀');const c=document.createElement('canvas');c.width=bitmap.width;c.height=bitmap.height;c.getContext('2d').drawImage(bitmap,0,0);return await new Promise((resolve,reject)=>c.toBlob(b=>b?resolve(b):reject(Error('사진 변환 실패')),'image/png'))}finally{bitmap.close()}}
document.addEventListener('paste',e=>{if(!editor.contains(e.target)||composing||!e.clipboardData)return;const clip=e.clipboardData;if(clip.getData('application/x-mathnote+html')||clip.getData('text/html').includes('data-mathnote-copy="1"'))return;const imgs=[...clip.items].filter(x=>x.kind==='file'&&x.type.startsWith('image/')).map(x=>x.getAsFile()).filter(Boolean);if(!imgs.length)for(const file of clip.files)if(file.type.startsWith('image/'))imgs.push(file);if(!imgs.length)return;e.preventDefault();e.stopImmediatePropagation();const d=active,r=(liveRange()||currentRange()).cloneRange();if(scopeOf(r.startContainer)!==editor||scopeOf(r.endContainer)!==editor){toast('수식 밖의 필기 위치에 사진을 붙여넣으세요.');return}if(imgs.some(x=>x.size>20*1024*1024)){toast('사진 한 장은 20MB 이하만 지원합니다.');return} (async()=>{try{const saved=[];for(const file of imgs)saved.push(await api('/paste-image',await imageForDisk(file)));if(active!==d||!validRange(r)){toast('노트가 변경되어 사진을 삽입하지 않았습니다. 다시 붙여넣으세요.');return}const f=document.createDocumentFragment();for(const item of saved){const wrap=el('span','en-pasted-image');wrap.contentEditable='false';wrap.dataset.imageId=item.id;const im=el('img');im.src=url('/capture',{id:item.id});im.alt='붙여넣은 이미지';im.draggable=false;wrap.append(im);f.append(wrap,document.createTextNode(' '))}const live=liveRange();const same=live&&live.compareBoundaryPoints(Range.START_TO_START,r)===0&&live.compareBoundaryPoints(Range.END_TO_END,r)===0&&editor.contains(document.activeElement);if(same&&!composing){insertFragment(f,r)}else if(!composing){record(true);r.collapse(false);r.insertNode(f);change(true)}else{toast('한글 입력을 마친 후 사진을 다시 붙여넣으세요.');return}event('image_paste',{images:saved.map(x=>x.id)});persist();toast('사진을 붙여넣었습니다.')}catch(err){toast('사진 붙여넣기 실패: '+err.message)}})()},true);
function updateFilter(){E('enNoteMode').textContent=filterMode?'페이지별 필기':'연속 필기';E('enPageNotes').hidden=!filterMode;E('enNotePane').querySelector('.paper').hidden=filterMode;E('enNotePane').querySelector('.hintbar').hidden=filterMode;if(!filterMode)return;const box=E('enPageNotes');box.replaceChildren();box.append(el('h3','',pdf?`${pdf.name} · p.${pdf.page} 필기`:'PDF 없음'));const back=el('button','','연속 필기로 돌아가 편집');back.onclick=()=>{filterMode=false;updateFilter()};box.append(back);if(!pdf)return;const tags=[...editor.querySelectorAll('.en-ref,.en-pagetag')];let count=0;for(let i=0;i<tags.length;i++){const a=tags[i];if(a.dataset.pdf!==pdf.id||Number(a.dataset.page)!==pdf.page)continue;const b=tags[i+1];const r=document.createRange();r.setStartBefore(a);if(b)r.setEndBefore(b);else r.setEnd(editor,editor.childNodes.length);const block=el('div','en-filterblock');block.append(r.cloneContents());block.addEventListener('click',()=>{filterMode=false;updateFilter();a.scrollIntoView({block:'center'});place(boundary(a,true))});box.append(block);count++}if(!count)box.append(el('p','','이 페이지에 연결된 필기가 없습니다.'))}
E('enNoteMode').onclick=()=>{flushEdit();filterMode=!filterMode;updateFilter()};const tagBtn=el('button','','현재 p. 태그');tagBtn.title='현재 PDF 페이지를 커서에 연결';tagBtn.onmousedown=e=>e.preventDefault();tagBtn.onclick=()=>{if(!pdf){toast('먼저 PDF를 열어 주세요.');return}if(filterMode){filterMode=false;updateFilter()}const f=document.createDocumentFragment();f.append(pageTagNode(),document.createTextNode(' '));insertFragment(f,safeInsertRange(currentRange()));pageTagPending=false;event('page_tag');persist()};E('enAutoTag').closest('label').after(tagBtn);
const pdfVisibilityKey='engineeringnote.pdf-hidden';
function setLayout(v){
 layout=v;
 const x=E('enSplit'),noteOnly=v==='note';
 x.classList.toggle('en-layout-note',noteOnly);
 x.classList.toggle('en-layout-pdf',v==='pdf');
 E('enLayout').textContent=v==='pdf'?'PDF 전체 ▾':'분할 ▾';
 pdfVisibilityBtn.textContent=noteOnly?'PDF 보기':'PDF 숨기기';
 pdfVisibilityBtn.setAttribute('aria-expanded',String(!noteOnly));
 if(noteOnly){
  cancelTool(false);
  if(filterMode){filterMode=false;updateFilter()}
  place(currentRange());
 }
 try{localStorage.setItem(pdfVisibilityKey,noteOnly?'1':'0')}catch{}
 if(!noteOnly)requestAnimationFrame(()=>{if(meta){pageSize();drawMarks()}});
}
function dialog(title){E('enDialogTitle').textContent=title;E('enDialogBody').replaceChildren();if(!E('enDialog').open)E('enDialog').showModal();return E('enDialogBody')}
function dialogButton(root,label,fn){const b=el('button','',label);b.onclick=fn;root.append(b);return b}
E('enLayout').onclick=()=>{const b=dialog('화면 구성');for(const [v,s] of [['split','좌우 분할'],['note','필기 전체 화면'],['pdf','PDF 전체 화면']])dialogButton(b,s,()=>{E('enDialog').close();setLayout(v)})};
// Dedicated note-only recovery control in header, plus keyboard shortcut.
const layoutBtn=el('button','','화면');layoutBtn.title='분할 / 필기 / PDF';layoutBtn.onclick=E('enLayout').onclick;E('enSidebar').after(layoutBtn);
if(window.EN_SYNC){window.EN_SET_LAYOUT=setLayout;window.EN_ZOOM_PDF=zoom}
const pdfVisibilityBtn=el('button','','PDF 숨기기');
pdfVisibilityBtn.setAttribute('aria-controls','enPdfPane');
pdfVisibilityBtn.setAttribute('aria-expanded','true');
pdfVisibilityBtn.onmousedown=e=>e.preventDefault();
pdfVisibilityBtn.onclick=()=>setLayout(layout==='note'?'split':'note');
layoutBtn.after(pdfVisibilityBtn);
try{if(localStorage.getItem(pdfVisibilityKey)==='1')setLayout('note')}catch{}
E('enSidebar').onclick=()=>{document.querySelector('.shell').classList.toggle('en-side-off')};document.querySelector('.shell').classList.add('en-side-off');
const div=E('enDivider');div.addEventListener('pointerdown',e=>{if(e.button!==0)return;div.setPointerCapture(e.pointerId);div.dataset.drag='1'});div.addEventListener('pointermove',e=>{if(!div.dataset.drag)return;const r=E('enSplit').getBoundingClientRect();const k=Math.max(.24,Math.min(.76,(e.clientX-r.left)/r.width));E('enSplit').style.gridTemplateColumns=`minmax(0,${k}fr) 7px minmax(0,${1-k}fr)`});div.addEventListener('pointerup',()=>delete div.dataset.drag);div.addEventListener('pointercancel',()=>delete div.dataset.drag);
async function search(){if(!pdf)return;const q=E('enQuery').value.trim();if(!q){searchHits=[];drawMarks();return}const p=pdf;try{E('enSearchCount').textContent='검색 중…';const r=await api(url('/search',{id:p.id,q}));if(pdf!==p)return;searchHits=r.hits;searchIndex=-1;searchTerm=q;E('enSearchCount').textContent=searchHits.length+'개 페이지';if(searchHits.length)moveHit(1);else drawMarks()}catch(e){toast(e.message)}}
function moveHit(d){if(!searchHits.length)return;searchIndex=(searchIndex+d+searchHits.length)%searchHits.length;setPage(searchHits[searchIndex].page);E('enSearchCount').textContent=`${searchIndex+1}/${searchHits.length} 페이지`;drawMarks()}
E('enSearch').onclick=search;E('enQuery').onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();search()}};E('enSearchPrev').onclick=()=>moveHit(-1);E('enSearchNext').onclick=()=>moveHit(1);
E('enThumb').onclick=()=>{if(!pdf)return;const b=dialog('페이지 이동'),grid=el('div','en-thumbgrid'),p=pdf;let observer=new IntersectionObserver(entries=>{for(const entry of entries)if(entry.isIntersecting){const im=entry.target;im.src=im.dataset.src;observer.unobserve(im)}},{root:E('enDialogBody'),rootMargin:'200px'});b.append(grid);for(let i=1;i<=p.pages;i++){const btn=el('button'),im=el('img');im.dataset.src=url('/render',{id:p.id,p:i,scale:.3});im.alt='p.'+i;btn.append(im,el('span','','p.'+i));btn.onclick=()=>{E('enDialog').close();observer.disconnect();setPage(i)};grid.append(btn);observer.observe(im)}E('enDialog').addEventListener('close',()=>observer.disconnect(),{once:true})};
E('enMarks').onclick=()=>{if(!pdf)return;const b=dialog('PDF 주석 목록');const only=el('label','',' 중요 표시만 '),cb=el('input');cb.type='checkbox';only.prepend(cb);b.append(only);const list=el('div');b.append(list);const render=()=>{list.replaceChildren();for(const a of marksOf().filter(a=>!cb.checked||a.important)){const row=el('div','en-logrow');row.append(el('b','',`${a.important?'★ ':''}p.${a.page} · ${a.linked?'#'+a.num:'표시'} · ${a.type} `));dialogButton(row,'이동',()=>{E('enDialog').close();setPage(a.page);hitId=a.id;drawMarks()});if(a.linked)dialogButton(row,'필기',()=>{E('enDialog').close();jumpNote(a.id)});dialogButton(row,'삭제',()=>{deleteMark(a.id);render()});list.append(row)}if(!list.children.length)list.append(el('p','','주석 없음'))};cb.onchange=render;render()};
E('enOrig').onclick=()=>pdf&&gotoDownload(url('/original',{id:pdf.id}),pdf.name);E('enExport').onclick=async()=>{if(!pdf)return;try{const p=pdf;const blob=await api('/export-pdf',{id:p.id,annotations:marksOf(p)},true);dlBlob(safeName(p.name.replace(/\.pdf$/i,''))+'-annotated.pdf',blob);toast('주석 PDF 저장 완료')}catch(e){toast(e.message)}};
const backupName='EngineeringNote-backup.zip';
async function saveExportState(){
 if(window.EN_SYNC)return window.EN_SYNC.flush();
 clearTimeout(saveTimer);
 snapshotActiveNote();
 exportStateSaving=true;
 try{
  do{
   pendingStateSave=false;
   await api('/state',data);
  }while(pendingStateSave);
  storageWarning=false;
  E('saveStatus').textContent='✓ 디스크 저장됨';
 }catch(err){
  storageWarning=true;
  E('saveStatus').textContent='저장 실패 · 백업 필요';
  throw err;
 }finally{exportStateSaving=false}
}
async function prepareBackup(){
 if(window.EN_SYNC){flushEdit();return window.EN_SYNC.flush()}
 flushEdit(true);
 exportWritingLogs=true;
 try{
  while(sessionRows.length){
   const sid=sessionRows[0].session,rows=sessionRows.filter(r=>r.session===sid).slice(0,1000);
   await api('/log',{session:sid,events:rows});
   const sent=new Set(rows.map(r=>r.id));
   sessionRows=sessionRows.filter(r=>!sent.has(r.id));
  }
  logFailed=false;
 }catch(err){logFailed=true;throw err}
 finally{exportWritingLogs=false}
 await saveExportState();
}
E('enBackup').onclick=()=>saveExportDownload(backupFormat,backupName);
const htmlExport=el('button','side-action','필기 HTML 내보내기 (캡처 포함)');E('enBackup').before(htmlExport);htmlExport.onclick=()=>en03SaveHTML();E('enRestore').onclick=()=>E('enRestoreFile').click();E('enRestoreFile').onchange=async e=>{const f=e.target.files[0];if(!f)return;if(!confirm(window.EN_SYNC?'서버의 기존 데이터와 ZIP 데이터를 병합하시겠습니까?':'현재 노트 목록을 백업의 상태로 교체합니다. 먼저 별도 백업을 권장합니다. 계속할까요?')){e.target.value='';return}try{if(session)stopLecture('restore');if(window.EN_SYNC)await window.EN_SYNC.flush();await api('/restore',f);clearTimeout(saveTimer);store=()=>{};location.reload()}catch(err){toast(err.message);e.target.value=''}};
const labels={lecture_start:'강의 시작',lecture_end:'강의 종료',lecture_resume:'강의 재개',page_view:'페이지 이동',pdf_switch:'PDF 전환',pdf_open:'PDF 열기',note_edit:'필기 수정',annotation_add:'주석 추가',annotation_delete:'주석 삭제',annotation_importance:'중요 표시',note_reference:'필기 연결',page_tag:'페이지 태그',image_paste:'사진 붙여넣기',app_close:'앱 닫기',history_change:'실행 취소/다시 실행',internal_reference:'필기 내부 설명 연결'};
E('enLogs').onclick=()=>{flushEdit();flushRows();const b=dialog('강의 활동 기록'),lectures=(active.lectures||[]).slice().reverse();if(!lectures.length){b.append(el('p','','강의 시작 버튼을 눌러 기록을 시작하세요.'));return}const select=el('select');for(const s of lectures)select.append(new Option(new Date(s.start).toLocaleString('ko-KR')+(s.end?' · 종료':' · 진행 중'),s.id));b.append(select);const controls=el('div','en-dialog-actions'),list=el('div');b.append(controls,list);let rows=[],page=0,chosen='';const render=()=>{list.replaceChildren();const slice=rows.slice(page*100,page*100+100);list.append(el('p','en-small',`${rows.length}개 이벤트 · ${page+1}/${Math.max(1,Math.ceil(rows.length/100))}`));for(const r of slice){const row=el('div','en-logrow');row.append(el('b','',`${fmt(r.elapsed_ms)} · ${labels[r.type]||r.type}${r.page?' · p.'+r.page:''}`));let content=r.type==='note_edit'?(r.text_delta?.inserted||r.latex_delta?.inserted||'')+(r.text_delta?.removed?'\n삭제: '+r.text_delta.removed:''):r.type==='internal_reference'?`${r.number} · ${r.source_text}`:r.type==='annotation_add'?`#${r.annotation.num||'-'} · ${r.annotation.type} · 좌표 ${r.annotation.rect.map(x=>x.toFixed(3)).join(', ')}`:r.pdf_name||'';if(content)row.append(el('div','',content));if(r.pdf_id&&r.page)dialogButton(row,'PDF 이동',()=>{E('enDialog').close();choosePdf(r.pdf_id);setPage(r.page)});list.append(row)}};dialogButton(controls,'이전 100개',()=>{page=Math.max(0,page-1);render()});dialogButton(controls,'다음 100개',()=>{page=Math.min(Math.max(0,Math.ceil(rows.length/100)-1),page+1);render()});dialogButton(controls,'JSONL 로그 저장',()=>gotoDownload(url('/logs',{session:select.value}),`lecture-${select.value}.jsonl`));dialogButton(controls,'텍스트 로그 저장',()=>{const s=rows.map(r=>`${fmt(r.elapsed_ms)} | ${r.page?'p.'+r.page:'-'} | ${labels[r.type]||r.type} | ${r.text_delta?.inserted||r.latex_delta?.inserted||(r.type==='internal_reference'?`${r.number} · ${r.source_text}`:r.pdf_name)||''}${r.text_delta?.removed?' [삭제: '+r.text_delta.removed+']':''}`).join('\n');download('lecture-'+select.value+'.txt',s,'text/plain;charset=utf-8')});const load=async()=>{const sid=select.value;chosen=sid;try{const response=await fetch(url('/logs',{session:sid}));if(!response.ok)throw Error('로그 읽기 실패');const text=await response.text();if(chosen!==sid)return;rows=text.trim().split('\n').filter(Boolean).map(x=>JSON.parse(x));page=0;render()}catch(e){list.textContent=e.message}};select.onchange=load;load()};
function toolsDialog(){const b=dialog('PDF 주석 도구');const entries=[['C','circle','동그라미'],['R','rect','사각형'],['A','arrow','화살표'],['H','highlight','형광펜'],['U','underline','밑줄'],['S','capture','캡처'],['N','point','번호'],['T','quote','텍스트 인용'],['E','erase','삭제']];for(const [k,t,s] of entries){const row=el('div','tool-row');dialogButton(row,k+' · '+s,()=>{E('enDialog').close();setTool(t)});b.append(row)}const listener=e=>{const entry=entries.find(x=>x[0]===e.key.toUpperCase());if(entry){e.preventDefault();e.stopPropagation();E('enDialog').close();setTool(entry[1])}};E('enDialog').addEventListener('keydown',listener);E('enDialog').addEventListener('close',()=>E('enDialog').removeEventListener('keydown',listener),{once:true})}
// Save the current note as a standalone HTML file, remembering a handle per note.
function en03HandleDB(){return new Promise((resolve,reject)=>{const req=indexedDB.open('EngineeringNote-exports',1);req.onupgradeneeded=()=>req.result.createObjectStore('files');req.onsuccess=()=>resolve(req.result);req.onerror=()=>reject(req.error)})}
async function en03Handle(id,handle){const db=await en03HandleDB();try{return await new Promise((resolve,reject)=>{const tx=db.transaction('files',handle?'readwrite':'readonly'),st=tx.objectStore('files'),req=handle?st.put(handle,id):st.get(id);let result;req.onsuccess=()=>{result=req.result};tx.oncomplete=()=>resolve(result);tx.onerror=()=>reject(tx.error);tx.onabort=()=>reject(tx.error)})}finally{db.close()}}
let en03Saving=false;const en03Handles=new Map();async function en03Prime(id){if(en03Handles.has(id))return;try{const h=await en03Handle(id);if(h&&!en03Handles.has(id))en03Handles.set(id,h)}catch{}}en03Prime(active.id);const en03OldLoad=loadDoc;loadDoc=function(d){const result=en03OldLoad(d);en03Prime(d.id);return result};
async function en03HTML(update,packageMode=false){if(!packageMode){update('현재 필기 HTML 생성 중…');snapshotActiveNote();store();}const clone=editor.cloneNode(true),title=el('h1','',E('docTitle').value);clone.querySelectorAll('.mn-selected,.en-note-flash').forEach(x=>x.classList.remove('mn-selected','en-note-flash'));for(const x of clone.querySelectorAll('[contenteditable]'))x.removeAttribute('contenteditable');const css=document.querySelector('style').textContent;const images=[...clone.querySelectorAll('img')];for(const [index,im] of images.entries()){update('HTML 이미지 포함 중…',index,images.length);if(packageMode){const match=/^\/capture\?id=([a-f0-9]{64})$/.exec(im.getAttribute('src'));if(!match)throw Error('지원하지 않는 캡처 경로');im.setAttribute('src','captures/'+match[1]+'.png');continue}const response=await fetch(im.getAttribute('src'),{headers:window.EN_AUTH_HEADERS?window.EN_AUTH_HEADERS():{}});if(!response.ok)throw Error('캡처 파일 읽기 실패');const blob=await response.blob();im.src=await new Promise((resolve,reject)=>{const f=new FileReader();f.onload=()=>resolve(f.result);f.onerror=reject;f.readAsDataURL(blob)})}return '<!doctype html><html lang="ko"><meta charset="utf-8"><title>EngineeringNote</title><style>'+css+'\nbody{overflow:auto;padding:35px;max-width:1000px;margin:auto}.editor{min-height:0}.en-ref img{max-height:none;max-width:100%}</style>'+title.outerHTML+clone.outerHTML+'</html>'}
const backupFormat={ext:'.zip',label:'전체 ZIP 백업',mime:'application/zip'};
const lectureZipFormat={ext:'.zip',label:'강의자료 통합 ZIP (현재 노트)',mime:'application/zip'};
const noteExportFormats=[
 {ext:'.html',label:'HTML',mime:'text/html',content:en03HTML},
 {ext:'.tex',label:'LaTeX',mime:'application/x-tex',content:()=>exportTex()},
 {ext:'.txt',label:'텍스트',mime:'text/plain',content:()=>E('docTitle').value+'\n\n'+plainNote()+'\n'},
 lectureZipFormat
];
async function withExportProgress(work){
 const dialog=el('dialog','en-export-progress'),heading=el('h2','','내보내는 중');
 const status=el('p'),bar=el('progress');
 heading.id='enExportHeading';
 dialog.setAttribute('aria-labelledby',heading.id);
 status.setAttribute('role','status');
 bar.setAttribute('aria-label','내보내기 진행률');
 bar.style.width='100%';
 dialog.addEventListener('cancel',e=>e.preventDefault());
 dialog.append(heading,status,bar);
 document.body.append(dialog);
 dialog.showModal();
 function update(stage,done=0,total=0){
  if(total>0){
   const percent=Math.min(100,Math.floor(done/total*100));
   bar.max=100;bar.value=percent;
   stage+=' '+percent+'%';
  }else bar.removeAttribute('value');
  if(status.textContent!==stage)status.textContent=stage;
 }
 update('내보내기 준비 중…');
 try{return await work(update)}
 finally{dialog.close();dialog.remove()}
}
async function backupStream(update){
 update('노트 및 활동 기록 저장 중…');
 try{await prepareBackup()}catch(err){if(!confirm('현재 변경을 저장하지 못했습니다. 서버에 이미 저장된 데이터만 백업할까요?'))throw err}
 update('전체 백업 ZIP 생성 중…');
 return zipResponseStream(await fetch('/backup',{headers:window.EN_AUTH_HEADERS?window.EN_AUTH_HEADERS():{}}),update);
}
async function lectureZipStream(update){
 const doc=active;
 update('현재 노트 및 활동 기록 저장 중…');
 await prepareBackup();
 if(active.id!==doc.id)throw Error('노트가 변경되었습니다. 다시 저장하세요.');
 const exports={html:await en03HTML(update,true),tex:exportTex(),text:E('docTitle').value+'\n\n'+plainNote()+'\n'};
 if(active.id!==doc.id)throw Error('노트가 변경되었습니다. 다시 저장하세요.');
 update('강의자료 ZIP 생성 중…');
 const response=await fetch('/export-lecture',{method:'POST',headers:window.EN_AUTH_HEADERS?window.EN_AUTH_HEADERS({'X-Local-Token':window.EN_TOKEN,'Content-Type':'application/json'}):{'X-Local-Token':window.EN_TOKEN,'Content-Type':'application/json'},body:JSON.stringify({note_id:doc.id,note_html:cleanEditorHTML(),note_revision:window.EN_SYNC?.exportRevision(doc.id),exports})});
 return zipResponseStream(response,update);
}
async function zipResponseStream(response,update){
 if(!response.ok||!response.body){
  let message;try{message=(await response.json()).error}catch{}
  throw Error(message||'ZIP을 가져오지 못했습니다.');
 }
 const total=Number(response.headers.get('Content-Length'));
 let received=0;
 update('ZIP 저장 중…',0,total);
 return response.body.pipeThrough(new TransformStream({
  transform(chunk,controller){
   received+=chunk.byteLength;
   update('ZIP 저장 중…',received,total);
   controller.enqueue(chunk);
  }
 }));
}
async function writeExport(format,name,handle=null){
 await withExportProgress(async update=>{
  if(format===backupFormat||format===lectureZipFormat){
   const stream=await (format===backupFormat?backupStream(update):lectureZipStream(update));
   if(handle)await stream.pipeTo(await handle.createWritable());
   else dlBlob(name,await new Response(stream,{headers:{'Content-Type':format.mime}}).blob());
   return;
  }
  const content=await format.content(update);
  update('파일 저장 중…');
  if(!handle){download(name,content,format.mime+';charset=utf-8');return}
  const writer=await handle.createWritable();
  try{await writer.write(content);await writer.close()}
  catch(err){try{await writer.abort()}catch{}throw err}
 });
 toast(format.label+(handle?' 저장 완료 · '+handle.name:' 다운로드 시작'));
}
async function saveExportDownload(format,name){
 if(en03Saving)return;
 en03Saving=true;
 try{await writeExport(format,name)}
 catch(err){toast('내보내기 실패: '+err.message)}
 finally{en03Saving=false}
}
async function rememberHtmlExport(doc,handle){
 en03Handles.set(doc.id,handle);
 try{await en03Handle(doc.id,handle)}
 catch{toast('저장 위치는 현재 실행 중에만 기억됩니다.')}
}
async function en03SaveHTML(force=false){
 if(en03Saving)return;
 const doc=active,name=safeName(E('docTitle').value)+'.html',format=noteExportFormats[0];
 if(!window.showSaveFilePicker){await saveExportDownload(format,name);return}
 en03Saving=true;
 try{
  let handle=force?null:en03Handles.get(doc.id);
  if(handle&&await handle.queryPermission({mode:'readwrite'})!=='granted'&&
     await handle.requestPermission({mode:'readwrite'})!=='granted')handle=null;
  if(!handle)handle=await showSaveFilePicker({suggestedName:name,types:[{description:'HTML 문서',accept:{'text/html':['.html']}}]});
  if(active.id!==doc.id)throw Error('노트가 변경되었습니다. 다시 저장하세요.');
  await writeExport(format,name,handle);
  await rememberHtmlExport(doc,handle);
 }catch(err){if(err.name!=='AbortError')toast('HTML 저장 실패: '+err.message)}
 finally{en03Saving=false}
}
async function chooseExport(format,doc,name){
 if(en03Saving)return;
 if(active.id!==doc.id){toast('노트가 변경되었습니다. 다시 저장하세요.');return}
 const filename=name+format.ext;
 if(!window.isSecureContext||!window.showSaveFilePicker){await saveExportDownload(format,filename);return}
 en03Saving=true;
 try{
  let handle;
  try{handle=await showSaveFilePicker({suggestedName:filename,types:[{description:format.label,accept:{[format.mime]:[format.ext]}}]})}
  catch(err){if(err.name==='AbortError')return;if(!['SecurityError','NotAllowedError','TypeError','NotSupportedError'].includes(err.name))throw err}
  if(active.id!==doc.id)throw Error('노트가 변경되었습니다. 다시 저장하세요.');
  await writeExport(format,handle?.name||filename,handle||null);
  if(handle&&format.ext==='.html')await rememberHtmlExport(doc,handle);
 }catch(err){toast('내보내기 실패: '+err.message)}
 finally{en03Saving=false}
}
function exportNote(){
 if(en03Saving){toast('내보내기가 진행 중입니다.');return}
 const doc=active,name=safeName(E('docTitle').value);
 const b=dialog('필기 내보내기');
 for(const format of [lectureZipFormat,...noteExportFormats.filter(f=>f!==lectureZipFormat)])dialogButton(b,format.label+' ('+format.ext+')',()=>{
   E('enDialog').close();chooseExport(format,doc,name);
 });
}
const enExportNoteButton=el('button','side-action','현재 강의 내보내기 (Ctrl+Shift+S)');
enExportNoteButton.id='enExportNoteButton';E('enBackup').before(enExportNoteButton);enExportNoteButton.onclick=exportNote;
E('enDialogClose').onclick=()=>E('enDialog').close();
const en03ChangeSave=el('button','side-action','HTML 저장 위치 변경');E('enBackup').before(en03ChangeSave);en03ChangeSave.onclick=()=>en03SaveHTML(true);
// Freehand sketch modal. Insert the exported PNG using the existing image store.
function croppedDrawing(canvas,ctx){
 const {width,height}=canvas;
 const pixels=ctx.getImageData(0,0,width,height).data;
 let left=width,top=height,right=-1,bottom=-1;
 for(let y=0,i=0;y<height;y++)for(let x=0;x<width;x++,i+=4){
  if(pixels[i]===255&&pixels[i+1]===255&&pixels[i+2]===255)continue;
  left=Math.min(left,x);top=Math.min(top,y);right=Math.max(right,x);bottom=Math.max(bottom,y);
 }
 if(right<0)return null;
 const pad=12;
 left=Math.max(0,left-pad);top=Math.max(0,top-pad);
 const w=Math.min(width,right+pad+1)-left,h=Math.min(height,bottom+pad+1)-top;
 const output=el('canvas');
 output.width=w;output.height=h;
 output.getContext('2d').drawImage(canvas,left,top,w,h,0,0,w,h);
 return output;
}
function en03Sketch(){const r=currentRange().cloneRange(),d=active;if(scopeOf(r.startContainer)!==editor||scopeOf(r.endContainer)!==editor){toast('수식 바깥에 그림을 삽입할 위치를 선택하세요.');return}closeMenu();const dlg=el('dialog','en03-sketch');const title=el('h2','','그림 그리기');const canvas=el('canvas');canvas.width=1000;canvas.height=600;const ctx=canvas.getContext('2d');ctx.fillStyle='white';ctx.fillRect(0,0,canvas.width,canvas.height);ctx.lineCap='round';ctx.lineJoin='round';const tools=el('div','en03-sketch-tools'),color=el('input'),width=el('input');color.type='color';color.value='#17243b';width.type='range';width.min='1';width.max='18';width.value='3';const undoBtn=el('button','','실행 취소'),clearBtn=el('button','','모두 지우기'),erase=el('button','','지우개'),axes=el('button','','좌표축');const cancel=el('button','','취소'),done=el('button','primary','삽입 (Enter)');tools.append(color,width,undoBtn,clearBtn,erase,axes);const actions=el('div','dialog-actions');actions.append(cancel,done);dlg.append(title,el('p','','마우스 또는 펜으로 그린 뒤 Enter를 누르세요. Esc로 취소합니다.'),tools,canvas,actions);document.body.append(dlg);let history=[],down=false,eraser=false,busy=false,ink=false;function snapshot(){history.push({pixels:ctx.getImageData(0,0,canvas.width,canvas.height),ink});if(history.length>15)history.shift()}function pointAt(e){const b=canvas.getBoundingClientRect();return [(e.clientX-b.left)*canvas.width/b.width,(e.clientY-b.top)*canvas.height/b.height]}canvas.onpointerdown=e=>{if(e.button!==0||down||busy)return;snapshot();down=true;canvas.setPointerCapture(e.pointerId);ctx.strokeStyle=eraser?'white':color.value;ctx.lineWidth=eraser?Math.max(12,+width.value*3):+width.value;const [x,y]=pointAt(e);ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(x+.01,y+.01);ctx.stroke();ink=true};canvas.onpointermove=e=>{if(!down)return;ctx.lineTo(...pointAt(e));ctx.stroke();ctx.beginPath();ctx.moveTo(...pointAt(e))};canvas.onpointerup=canvas.onpointercancel=()=>down=false;function undoDrawing(){if(busy)return;const h=history.pop();if(h){down=false;ctx.putImageData(h.pixels,0,0);ink=h.ink}}undoBtn.onclick=undoDrawing;clearBtn.onclick=()=>{snapshot();ctx.fillStyle='white';ctx.fillRect(0,0,canvas.width,canvas.height);ink=false};erase.onclick=()=>{eraser=!eraser;erase.textContent=eraser?'펜으로 전환':'지우개'};axes.onclick=()=>{snapshot();ctx.strokeStyle=color.value;ctx.lineWidth=2;ctx.beginPath();ctx.moveTo(80,500);ctx.lineTo(920,500);ctx.lineTo(900,488);ctx.moveTo(920,500);ctx.lineTo(900,512);ctx.moveTo(140,550);ctx.lineTo(140,45);ctx.lineTo(128,65);ctx.moveTo(140,45);ctx.lineTo(152,65);ctx.stroke();ink=true};function close(){dlg.close();dlg.remove();if(active===d&&validRange(r))place(r)}cancel.onclick=close;dlg.addEventListener('cancel',e=>{e.preventDefault();if(!busy)close()});async function finish(){if(busy||down||!ink)return;const output=croppedDrawing(canvas,ctx);if(!output){toast('삽입할 그림이 없습니다.');return}busy=true;done.disabled=true;try{const blob=await new Promise((res,rej)=>output.toBlob(b=>b?res(b):rej(Error('그림 변환 실패')),'image/png'));const a=await api('/paste-image',blob);if(active!==d||!validRange(r))throw Error('노트가 변경되었습니다.');dlg.close();dlg.remove();const n=el('span','en-pasted-image');n.contentEditable='false';n.dataset.imageId=a.id;const im=el('img');im.src=url('/capture',{id:a.id});im.alt='직접 그린 그림';im.draggable=false;n.append(im);const f=document.createDocumentFragment();f.append(n,document.createTextNode(' '));insertFragment(f,r);event('image_paste',{images:[a.id],source:'sketch'});persist();toast('그림 삽입 완료')}catch(err){toast(err.message);busy=false;done.disabled=false}}done.onclick=finish;dlg.addEventListener('keydown',e=>{if(e.isComposing)return;if((e.ctrlKey||e.metaKey)&&!e.shiftKey&&!e.altKey&&e.key.toLowerCase()==='z'){e.preventDefault();e.stopPropagation();undoDrawing()}else if(e.key==='Enter'){e.preventDefault();finish()}},true);dlg.showModal();canvas.focus()}

const pdfKeys={ref:'F2',capture:'Shift+F2',point:'F3',tools:'Alt+Q',focus:'Alt+W',prev:'Alt+ArrowUp',next:'Alt+ArrowDown'};
const defaultsKeys={...pdfKeys,...Object.fromEntries(Object.entries(enFormatSpecs).map(([k,v])=>['fmt_'+k,v[1]]))};let keys={...defaultsKeys,...Object.fromEntries(Object.entries(data.enKeys||{}).filter(([k])=>k in defaultsKeys))};
if(window.EN_SYNC)window.EN_APPLY_KEYS=()=>{keys={...defaultsKeys,...Object.fromEntries(Object.entries(data.enKeys||{}).filter(([k])=>k in defaultsKeys))};enUpdateFormatTips(keys)}
function chord(e){const punctuation={Period:'.',Comma:',',Minus:'-',Equal:'=',BracketLeft:'[',BracketRight:']',Backslash:'\\',Slash:'/',Semicolon:';',Quote:"'",Backquote:'`'};const k=punctuation[e.code]||(e.code?.startsWith('Key')?e.code.slice(3):e.code?.startsWith('Digit')?e.code.slice(5):e.key.length===1?e.key.toUpperCase():e.key);return [e.ctrlKey?'Ctrl':'',e.altKey?'Alt':'',e.shiftKey?'Shift':'',e.metaKey?'Meta':'',k].filter(Boolean).join('+')}
const reserved=new Set(['Ctrl+Shift+S','Ctrl+Enter','Ctrl+B','Ctrl+I','Ctrl+K','Ctrl+S','Ctrl+Z','Ctrl+Shift+Z','Ctrl+Y','Ctrl+A','Ctrl+C','Ctrl+V','Ctrl+X','Ctrl+Alt+B','Alt+[','Alt+]','Ctrl+ArrowLeft','Ctrl+ArrowRight','Ctrl+ArrowUp','Ctrl+ArrowDown','Ctrl+Shift+ArrowLeft','Ctrl+Shift+ArrowRight','Ctrl+Shift+ArrowUp','Ctrl+Shift+ArrowDown','Shift+ArrowLeft','Shift+ArrowRight','Shift+ArrowUp','Shift+ArrowDown','Shift+Tab','Alt+ArrowLeft','Alt+ArrowRight','Alt+F4','Alt+Space','Ctrl+L','Ctrl+T','Ctrl+W','Ctrl+N','Ctrl+R','Ctrl+F','Ctrl+H','Ctrl+J','Ctrl+D','Ctrl+P','Ctrl+O','Ctrl+U','Ctrl+Shift+T','Ctrl+Shift+N','Ctrl+Shift+W','Ctrl+Shift+I','Ctrl+Shift+J','Ctrl+Shift+C','Ctrl+Shift+Delete','Ctrl+Tab','Ctrl+Shift+Tab','F1','F4','F5','F6','F7','F11','F12']);
const allowedDefault=new Set(['Ctrl+U','Ctrl+B','Ctrl+I']);function keyError(draft){const values=Object.values(draft);if(new Set(values).size!==values.length)return '중복 단축키가 있습니다.';for(const [action,v] of Object.entries(draft)){if((reserved.has(v)||reserved.has(v.replace('Meta+','Ctrl+')))&&!(action.startsWith('fmt_')&&v===defaultsKeys[action]&&allowedDefault.has(v)))return v+' · 기존 편집기 또는 브라우저 단축키와 충돌합니다.';if(!v.includes('+')&&!/^F(?:[2-3]|8|9|10)$/.test(v))return v+' · 일반 입력 키는 지정할 수 없습니다.';if(/^(?:Shift\+)[^F]/.test(v)||/\+(?:Tab|Escape|Backspace|Delete|Enter)$/.test(v))return v+' · 기본 입력 또는 탐색 키와 충돌합니다.'}return ''}
if(!Object.hasOwn(data.enKeys||{},'fmt_explain')&&Object.entries(keys).some(([k,v])=>k!=='fmt_explain'&&v===keys.fmt_explain)){const used=new Set(Object.entries(keys).filter(([k])=>k!=='fmt_explain').map(([,v])=>v));const alternative=['Ctrl+Alt+Shift+E','Ctrl+Alt+M','Ctrl+Alt+Shift+M',...Array.from({length:26},(_,i)=>'Ctrl+Alt+Shift+'+String.fromCharCode(65+i))].find(v=>!used.has(v)&&!reserved.has(v));if(alternative)keys.fmt_explain=alternative;}for(const a of Object.keys(keys).filter(k=>keys[k]==='Ctrl+Shift+S')){const used=new Set(Object.values(keys));const next=Array.from({length:26},(_,i)=>'Ctrl+Alt+Shift+'+String.fromCharCode(65+i)).find(v=>!used.has(v)&&!reserved.has(v));if(next)keys[a]=next}for(const a of ['fmt_fraction','fmt_brace','fmt_sketch']){if(!Object.hasOwn(data.enKeys||{},a)&&Object.entries(keys).some(([k,v])=>k!==a&&v===keys[a])){const used=new Set(Object.entries(keys).filter(([k])=>k!==a).map(([,v])=>v));const next=Array.from({length:26},(_,i)=>'Ctrl+Alt+Shift+'+String.fromCharCode(65+i)).find(v=>!used.has(v)&&!reserved.has(v));if(next)keys[a]=next}}if(keyError(keys)){keys={...defaultsKeys};}enUpdateFormatTips(keys);
const keyBtn=el('button','side-action','⌨ PDF · 서식 단축키 설정');E('enBackup').before(keyBtn);keyBtn.onclick=()=>{const b=dialog('PDF · 서식 단축키 설정');b.append(el('p','','키 조합을 입력하세요. Ctrl+U 등 브라우저 단축키는 필기 영역에서만 가로챕니다. OS·브라우저에서 선점하는 조합은 변경할 수 있습니다.'));const draft={...keys};const names={ref:'영역 참조',capture:'영역 캡처',point:'번호 표시',tools:'도구 메뉴',focus:'포커스 전환',prev:'이전 페이지',next:'다음 페이지'};for(const [k,v] of Object.entries(keys)){const row=el('div','tool-row'),inp=el('input');inp.value=v;inp.readOnly=true;inp.onkeydown=e=>{if(e.isComposing||['Control','Shift','Alt','Meta','Tab','Escape'].includes(e.key))return;e.preventDefault();e.stopPropagation();draft[k]=inp.value=chord(e)};row.append(el('span','',names[k]||enFormatSpecs[k.slice(4)]?.[0]),inp);b.append(row)}dialogButton(b,'기본값 복원',()=>{keys={...defaultsKeys};data.enKeys=keys;enUpdateFormatTips(keys);persist();E('enDialog').close()});dialogButton(b,'저장',()=>{const err=keyError(draft);if(err){toast(err);return}keys={...draft};data.enKeys=keys;enUpdateFormatTips(keys);persist();E('enDialog').close()})};
function repeatRef(){if(!lastRef||lastRef.doc!==active.id)return false;const p=filesOf().find(x=>x.id===lastRef.pdf),a=p?.marks?.find(x=>x.id===lastRef.id);if(!a)return false;const r=restoreRange||currentRange();cancelTool(false);addRefNode(a,p,r,a.quote||'');event('note_reference',{annotation_id:a.id,number:a.num,repeat:true});persist();toast('#'+a.num+' 참조 추가');return true}
en031FractionChord=e=>chord(e)===keys.fmt_fraction;
let lastRefKey=0;document.addEventListener('keydown',e=>{if(e.isComposing||composing||e.keyCode===229)return;const k=chord(e);if(k==='Ctrl+Shift+S'){e.preventDefault();e.stopImmediatePropagation();if(!e.repeat&&!document.querySelector('dialog[open]'))exportNote();return}if(document.querySelector('dialog[open]'))return;const action=Object.keys(keys).find(x=>keys[x]===k);if(e.key==='Escape'&&tool!=='select'){e.preventDefault();e.stopImmediatePropagation();cancelTool();return}if(!action){if(editor.contains(document.activeElement)&&['Ctrl+B','Ctrl+I','Ctrl+U'].includes(k)){e.preventDefault();e.stopImmediatePropagation()}return}if(action.startsWith('fmt_')){const kind=action.slice(4);if(kind==='explain'&&pdfTextSelection()){e.preventDefault();e.stopImmediatePropagation();if(!e.repeat)E('enQuoteSelection').onclick();return}if(!editor.contains(document.activeElement))return;const r=selectedRange();if(['fraction','brace','sketch'].includes(kind)){e.preventDefault();e.stopImmediatePropagation();if(!e.repeat){if(kind==='sketch')en03Sketch();else en03Wrap(kind==='fraction'?'frac':'brace',keys.fmt_fraction)}return}if((enEng.has(kind)||kind==='explain')&&!r)return;e.preventDefault();e.stopImmediatePropagation();if(!e.repeat){if(kind==='explain')en021AddExplanation(r);else enApplyFormat(kind,r)}return}e.preventDefault();e.stopImmediatePropagation();if(e.repeat)return;if(action==='focus'){if(layout!=='split')setLayout('split');else if(editor.contains(document.activeElement)){scroll.tabIndex=0;scroll.focus()}else place(currentRange());return}if(action==='tools'){toolsDialog();return}if(action==='prev'||action==='next'){if(pdf)setPage(pdf.page+(action==='prev'?-1:1));return}if(action==='ref'){const t=performance.now();if(tool==='ref'&&t-lastRefKey<650&&repeatRef()){lastRefKey=0;return}lastRefKey=t}setTool(action)},true);
// Extend the original math atom selector to treat PDF markers as atomic in the editor.
// HTML backups are generated by this application; sanitize restored markup defensively.
function sanitizeEN(html){const t=document.createElement('template');t.innerHTML=String(html||'');for(const n of [...t.content.querySelectorAll('*')]){if(!['SPAN','DIV','P','BR','B','STRONG','I','EM','U','H1','H2','H3','H4','UL','OL','LI','BLOCKQUOTE','SUP','SUB','FONT','IMG','S','STRIKE','DEL','MARK'].includes(n.tagName)){n.remove();continue}for(const a of [...n.attributes]){if(/^on/i.test(a.name)||['srcdoc','href','formaction','id'].includes(a.name))n.removeAttribute(a.name);else if(a.name==='src'&&(n.tagName!=='IMG'||!/^\/capture\?id=[a-f0-9]{64}$/.test(a.value)))n.removeAttribute(a.name);else if(a.name==='style'&&/url\(|expression\(|@import/i.test(a.value))n.removeAttribute('style')}if(n.tagName==='IMG'&&!n.getAttribute('src'))n.remove()}return t.innerHTML}
// Imported legacy JSON remains compatible; ZIP uses the same stored HTML with image references.
const legacySanitize=sanitize;sanitize=function(html){const t=el('template');t.innerHTML=sanitizeEN(html);return t.innerHTML};
// Protect the live note before serializing; do not store transient selection classes.
const initialHTML=editor.innerHTML;const sanitized=sanitizeEN(initialHTML);if(initialHTML!==sanitized){editor.innerHTML=sanitized;record(true);persist()}
for(const d of data.docs)if(d!==active)d.html=sanitizeEN(d.html);
openNotePdf();resumeLecture();sessionUI();E('enTools').querySelector('[data-tool=select]').classList.add('active');

})();
