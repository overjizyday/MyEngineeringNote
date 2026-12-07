/* Cache the program only. Private note snapshots and outbox use IndexedDB. */
'use strict';
const cacheName='engineeringnote-cloud-shell-044';
const shell=['/cloud-shell','/cloud.js','/cloud-core.js','/app-extra.js'];
self.addEventListener('install',event=>event.waitUntil(caches.open(cacheName).then(cache=>cache.addAll(shell))));
self.addEventListener('activate',event=>event.waitUntil((async()=>{
 for(const name of await caches.keys())if(name.startsWith('engineeringnote-cloud-shell-')&&name!==cacheName)await caches.delete(name);
 await self.clients.claim();
})()));
self.addEventListener('fetch',event=>{
 const req=event.request,url=new URL(req.url);
 if(req.method!=='GET'||url.origin!==self.location.origin)return;
 if(url.pathname==='/'&&req.mode==='navigate'){
  event.respondWith(fetch(req).catch(()=>caches.match('/cloud-shell')));return;
 }
 if(shell.includes(url.pathname))event.respondWith((async()=>{
  try{
   const response=await fetch(req);
   if(response.ok&&!response.redirected)(await caches.open(cacheName)).put(req,response.clone()).catch(()=>{});
   return response;
  }catch{return await caches.match(req)||await caches.match(url.pathname)||Response.error()}
 })());
});
