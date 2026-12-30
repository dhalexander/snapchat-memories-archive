"use strict";
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const num = new Intl.NumberFormat();
const dateFormat = new Intl.DateTimeFormat("en-US", {month:"long",day:"numeric",year:"numeric",timeZone:"UTC"});
const monthFormat = new Intl.DateTimeFormat("en-US", {month:"long",year:"numeric",timeZone:"UTC"});
const records = Array.isArray(window.MEMORIES_DATA?.records) ? window.MEMORIES_DATA.records : [];
const indexed = !!window.MEMORIES_DATA;
const serverMode = !!window.MEMORIES_DATA?.server;
const token = window.MEMORIES_DATA?.token;
let selectionMode = false, busy = false;
let albums=window.MEMORIES_DATA?.albums||[], imports=window.MEMORIES_DATA?.imports||[], folders=window.MEMORIES_DATA?.folders||[];
let mapsReady=!!window.MEMORIES_DATA?.mapsReady, mapInstance=null, locationSelection=new Set();
let albumId="", pickerIds=[], currentJob=window.MEMORIES_DATA?.job||{state:"idle"}, jobPoll=null;
const activeAlbum=()=>albums.find(a=>a.id===albumId);
const selected = new Set();
let statusTimer;
const notice = (message,error=false) => {
  const el=$("#statusMessage");el.textContent=message;el.hidden=false;el.classList.toggle("error",error);
  clearTimeout(statusTimer);statusTimer=setTimeout(()=>el.hidden=true,6500);
};
$("#offlineNotice").hidden=serverMode;
$$(".server-only").forEach(e=>e.hidden=!serverMode);
const fmt = (date) => dateFormat.format(new Date(date+"T00:00:00Z"));
const monthLabel = (date) => monthFormat.format(new Date(date+"-01T00:00:00Z"));
const today = new Date();
const dayKey = String(today.getMonth()+1).padStart(2,"0")+"-"+String(today.getDate()).padStart(2,"0");
const todayTitle = today.toLocaleDateString("en-US",{month:"long",day:"numeric"});
const stored = (key, fallback) => {try {return JSON.parse(localStorage.getItem(key)) ?? fallback;} catch {return fallback;}};
const save = (key,value) => {try{localStorage.setItem(key,JSON.stringify(value));}catch{}};
let favorites = new Set(serverMode?records.filter(r=>r.favorite).map(r=>r.id):stored("memories-favorites-v1",[]));
let view = "all", type = "all", year = "", filtered = [], rendered = 0, openIndex = -1;
let lastGroup = "", currentGrid = null;
const PAGE_SIZE = 180;
const byYear = new Map();
let anniversary = [];
function prepareRecord(r){
  const dt = new Date(r.date+"T00:00:00Z");
  r.metadataText = [r.date,fmt(r.date),dt.toLocaleDateString("en-US",{month:"short",timeZone:"UTC"}),dt.toLocaleDateString("en-US",{weekday:"long",timeZone:"UTC"}),r.name,r.type,r.type==="photo"?"image picture photo":"video movie clip"].join(" ").toLowerCase();
  r.ocrText=(r.text||"").toLowerCase();
  r.placeText=[r.place,r.city,r.region,r.country].filter(Boolean).join(" ").toLowerCase();
  r.visualText=(r.labels||[]).map(label=>label.name).join(" ").replaceAll("_"," ").toLowerCase();
  r.searchText=[r.metadataText,r.ocrText,r.placeText,r.visualText].join(" ");

}
records.forEach(prepareRecord);
const mediaUrl = r => serverMode?"/media/"+encodeURIComponent(r.id):"../final_memories/"+encodeURIComponent(r.name);
function thumb(r, holder){
  const img=document.createElement("img");
  img.loading="lazy";img.decoding="async";img.alt="";
  img.src=r.thumb|| (r.type==="photo"?mediaUrl(r):"");
  if(!img.getAttribute("src"))return;
  img.addEventListener("error",()=>{if(r.type==="photo" && img.dataset.fallback!=="1"){img.dataset.fallback="1";img.src=mediaUrl(r);}else img.remove();});
  holder.append(img);
}
function setTheme(light){document.documentElement.classList.toggle("light",light); save("memories-light-v1",light);mapInstance?.draw();}
setTheme(stored("memories-light-v1",false));
for (const button of [$("#theme"),$("#themeMobile")]) button.addEventListener("click",()=>setTheme(!document.documentElement.classList.contains("light")));
function resetFilters(){type="all";year="";$("#search").value="";$("#searchScope").value="all";$("#from").value="";$("#to").value="";locationSelection.clear();}
function setView(v,y=""){resetFilters();view=v;year=v==="year"?y:"";albumId=v==="album"?y:"";selectionMode=false;selected.clear();$("#sidebar").classList.remove("open");render();window.scrollTo(0,0);}
$("#home").addEventListener("click",e=>{e.preventDefault();setView("all");});
$("#menu").addEventListener("click",()=>$("#sidebar").classList.toggle("open"));
$$(".nav").forEach(b=>b.addEventListener("click",()=>setView(b.dataset.view)));
function updateAlbums(){
  const nav=$("#albums");nav.replaceChildren();
  const live=new Set(records.filter(r=>!r.deleted_at&&!r.purged).map(r=>r.id));
  for(const album of albums){
    const b=document.createElement("button");b.className="year album-nav";b.dataset.album=album.id;
    const name=document.createElement("span"),count=document.createElement("span");
    name.textContent="▱  "+album.name;count.textContent=num.format(album.members.filter(id=>live.has(id)).length);
    b.append(name,count);b.title=album.name;b.addEventListener("click",()=>setView("album",album.id));nav.append(b);
  }
}
function updateLibraryStats(){
  const live=records.filter(r=>!r.deleted_at&&!r.purged);
  byYear.clear();
  for(const r of live)byYear.set(r.date.slice(0,4),(byYear.get(r.date.slice(0,4))||0)+1);
  anniversary=live.filter(r=>r.date.slice(5)===dayKey).sort((a,b)=>b.date.localeCompare(a.date));
  $("#years").replaceChildren();
  for(const y of [...byYear.keys()].sort().reverse()){
    const b=document.createElement("button");b.className="year";b.dataset.year=y;
    const a=document.createElement("span"),c=document.createElement("span");
    a.textContent=y;c.textContent=num.format(byYear.get(y));b.append(a,c);b.addEventListener("click",()=>setView("year",y));$("#years").append(b);
  }
  $("#totalCount").textContent=num.format(live.length);
  $("#trashCount").textContent=num.format(records.filter(r=>r.deleted_at&&!r.purged).length);
  $("#duplicateCount").textContent=num.format(live.filter(r=>r.duplicate_of).length);
  updateAlbums();
  $("#libraryStatus").textContent=indexed?num.format(live.length)+" memories":"Index not built";
  $("#anniversaryTitle").textContent=todayTitle;
  $("#anniversaryText").textContent=anniversary.length?num.format(anniversary.length)+" memories from previous years and today.":"No memories for this date yet.";
  $("#anniversaryPreview").replaceChildren();
  for(const r of anniversary.slice(0,4)){
    const p=document.createElement("div");p.className="preview";thumb(r,p);
    const label=document.createElement("span");label.textContent=r.date.slice(0,4);p.append(label);$("#anniversaryPreview").append(p);
  }
}
updateLibraryStats();
$("#viewToday").addEventListener("click",()=>setView("today"));
$$(".pill").forEach(b=>b.addEventListener("click",()=>{type=b.dataset.type;render();}));
for(const el of [$("#sort"),$("#from"),$("#to"),$("#searchScope")])el.addEventListener("change",render);
let searchTimer;
$("#search").addEventListener("input",()=>{clearTimeout(searchTimer);searchTimer=setTimeout(render,120);});
$("#clearSearch").addEventListener("click",()=>{$("#search").value="";render();});
$("#resetDates").addEventListener("click",()=>{$("#from").value="";$("#to").value="";render();});
$("#emptyReset").addEventListener("click",()=>setView("all"));
$("#loadMore").addEventListener("click",appendPage);
const observer = new IntersectionObserver(entries=>{if(entries.some(e=>e.isIntersecting))appendPage();},{rootMargin:"600px"});
observer.observe($("#sentinel"));
function render(){
  selected.clear();
  const managing=view==="manage";
  $("#mapPanel").hidden=view!=="locations";
  $("#managePanel").hidden=!managing;$("#toolbar").hidden=managing;$("#sortWrap").hidden=managing;
  $("#gallery").hidden=managing;$("#sentinel").hidden=managing;
  $("#albumActions").hidden=view!=="album";
  if(managing){
    $$(".nav").forEach(b=>b.classList.toggle("active",b.dataset.view===view));$$(".year").forEach(b=>b.classList.remove("active"));
    $("#pageTitle").textContent="Manage library";$("#subtitle").textContent="Import and organize memories stored on your drive.";
    $("#anniversary").hidden=true;$("#empty").hidden=true;$("#trashNotice").hidden=true;$("#selectionBar").hidden=true;
    filtered=[];rendered=0;$("#gallery").replaceChildren();lastGroup="";currentGrid=null;
    renderManage();return;
  }
  const words=$("#search").value.toLowerCase().trim().split(/\s+/).filter(Boolean);
  const scope=$("#searchScope").value;
  const from=$("#from").value,to=$("#to").value;
  $("#clearSearch").hidden=!words.length;$("#resetDates").hidden=!from&&!to;
  $$(".nav").forEach(b=>b.classList.toggle("active",b.dataset.view===view));
  $$(".year").forEach(b=>b.classList.toggle("active",(view==="year"&&b.dataset.year===year)||(view==="album"&&b.dataset.album===albumId)));
  $$(".pill").forEach(b=>{b.classList.toggle("active",b.dataset.type===type);b.setAttribute("aria-pressed",String(b.dataset.type===type));});
  $("#pageTitle").textContent=view==="today"?"On this day":view==="favorites"?"Favorites":view==="trash"?"Recently Deleted":view==="album"?activeAlbum()?.name||"Album":view==="duplicates"?"Potential duplicates":view==="locations"?"Locations":view==="year"?year:"All memories";
  $("#subtitle").textContent=view==="today"?todayTitle+" across the years":view==="favorites"?"Memories you have saved to revisit.":view==="trash"?"Restore or permanently delete individual memories.":view==="album"?"Your selected memories in one collection.":view==="duplicates"?"Exact content matches detected during imports. Review before deleting.":view==="locations"?"Explore memories by their recorded GPS location.":view==="year"?"Photos and videos captured in "+year+".":"A timeline of your photos and videos.";
  $("#anniversary").hidden=!(view==="all"&&anniversary.length&&!words.length&&type==="all"&&!from&&!to);
  const albumMembers=new Set(activeAlbum()?.members||[]);
  filtered=records.filter(r=>{
    if(r.purged || (view==="trash"?!r.deleted_at:!!r.deleted_at))return false;
    if(view==="today"&&r.date.slice(5)!==dayKey)return false;
    if(view==="album"&&!albumMembers.has(r.id))return false;
    if(view==="duplicates"&&!r.duplicate_of)return false;
    if(view==="locations"&&!hasGPS(r))return false;
    if(view==="favorites"&&!favorites.has(r.id))return false;
    if(year&&r.date.slice(0,4)!==year)return false;
    if(type!=="all"&&r.type!==type)return false;
    if(from&&r.date<from||to&&r.date>to)return false;
    return matchesSearch(r,words,scope);
  });
  if(view==="locations"){
    renderMap(filtered);
    if(locationSelection.size)filtered=filtered.filter(r=>locationSelection.has(r.id));
  }
  const dir=$("#sort").value==="asc"?1:-1;
  filtered.sort((a,b)=>($("#sort").value==="relevance"&&words.length?searchScore(b,words,scope)-searchScore(a,words,scope):0)||dir*((a.timestamp||a.date).localeCompare(b.timestamp||b.date)||a.name.localeCompare(b.name)));
  $("#resultCount").textContent=num.format(filtered.length)+" memories";
  $("#empty").hidden=filtered.length>0;
  $("#emptyTitle").textContent=!indexed?"Build your library index":"No memories found";
  $("#emptyText").textContent=!indexed?"Run the index script from the README and reopen this page.":view==="favorites"?"Tap the heart in the memory viewer to save favorites.":view==="trash"?"No deleted memories match this view.":view==="album"?"Add memories using Select or the media viewer.":"Try another date or filter.";
  $("#emptyReset").hidden=!indexed;
  $("#gallery").replaceChildren();rendered=0;lastGroup="";currentGrid=null;appendPage();
  $("#trashNotice").hidden=view!=="trash";refreshSelection();
}
function card(r,i){
  const b=document.createElement("button");b.className="media-card";
  b.setAttribute("aria-label",r.type+" from "+fmt(r.date));b.title=fmt(r.date);
  const placeholder=document.createElement("span");placeholder.className="placeholder";placeholder.textContent=r.type==="video"?"▶":"▧";b.append(placeholder);thumb(r,b);
  if(r.type==="video"){const badge=document.createElement("span");badge.className="badge-video";badge.textContent="▶ VIDEO";b.append(badge);}
  if(r.duplicate_of){const d=document.createElement("span");d.className="duplicate-badge";d.textContent="DUPLICATE";b.append(d);}
  if(favorites.has(r.id)){const h=document.createElement("span");h.className="badge-favorite";h.textContent="♥";b.append(h);}
  b.dataset.id=r.id;
  if(selectionMode){
    const badge=document.createElement("span");badge.className="select-check";badge.textContent=selected.has(r.id)?"✓":"";b.append(badge);
    b.classList.toggle("chosen",selected.has(r.id));
    b.setAttribute("aria-pressed",String(selected.has(r.id)));
  }
  b.addEventListener("click",()=>{if(selectionMode){selected.has(r.id)?selected.delete(r.id):selected.add(r.id);refreshSelection();}else openViewer(i);});return b;
}
function appendPage(){
  const end=Math.min(rendered+PAGE_SIZE,filtered.length);
  for(let i=rendered;i<end;i++){
    const r=filtered[i],group=r.date.slice(0,7);
    if(group!==lastGroup){
      lastGroup=group;
      const section=document.createElement("section");section.className="group";
      const head=document.createElement("div");head.className="group-heading";
      const h=document.createElement("h2");h.textContent=monthLabel(group);head.append(h);
      section.append(head);
      currentGrid=document.createElement("div");currentGrid.className="grid";section.append(currentGrid);$("#gallery").append(section);
    }
    currentGrid.append(card(r,i));
  }
  rendered=end;$("#loadMore").hidden=rendered>=filtered.length;
}
const dialog=$("#viewer");
function openViewer(i){openIndex=i;setMedia();if(!dialog.open)dialog.showModal();}
function setMedia(){
  const r=filtered[openIndex];if(!r)return;
  const holder=$("#viewerMedia");holder.replaceChildren();
  const media=document.createElement(r.type==="video"?"video":"img");
  media.src=mediaUrl(r);
  if(r.type==="video"){media.controls=true;media.playsInline=true;media.preload="metadata";}else media.alt="Memory from "+fmt(r.date);
  media.addEventListener("error",()=>{holder.replaceChildren();const e=document.createElement("p");e.className="media-error";e.textContent="This media could not be opened in the browser. Use the original file button.";holder.append(e);});
  holder.append(media);
  $("#viewerDate").textContent=fmt(r.date);
  $("#viewerCount").textContent=num.format(openIndex+1)+" of "+num.format(filtered.length);
  $("#viewerDetails").textContent=r.type==="photo"?"Photo":"Video";
  if(r.timestamp?.length>10)$("#viewerDetails").textContent+=" · "+r.timestamp.slice(11,16)+" (UTC)";
  if(hasGPS(r))$("#viewerDetails").textContent+=" · "+(r.place?"Near "+r.place:"GPS available");
  $("#viewerAnalysis").hidden=!r.vision_indexed&&!r.text&&!r.labels?.length;
  $("#viewerAnalysis").open=false;
  $("#viewerText").textContent=r.text||"No text recognized";
  $("#viewerLabels").textContent=(r.labels||[]).slice(0,15).map(l=>l.name.replaceAll("_"," ")+" ("+Math.round(l.confidence*100)+"%)").join(" · ");
  $("#originalLink").href=mediaUrl(r);
  $("#prev").disabled=openIndex===0;$("#next").disabled=openIndex===filtered.length-1;
  refreshHeart();
  $("#viewerFavorite").hidden=view==="trash";
  $("#viewerDelete").hidden=!serverMode||view==="trash";
  $("#viewerAlbum").hidden=!serverMode||view==="trash";$("#viewerExport").hidden=!serverMode||view==="trash";
  $("#viewerRestore").hidden=!serverMode||view!=="trash";
  $("#viewerPurge").hidden=!serverMode||view!=="trash";
}
function refreshHeart(){const r=filtered[openIndex];if(!r)return;const yes=favorites.has(r.id);$("#viewerFavorite").textContent=yes?"♥":"♡";$("#viewerFavorite").classList.toggle("is-favorite",yes);$("#viewerFavorite").setAttribute("aria-pressed",String(yes));}
$("#viewerFavorite").addEventListener("click",async()=>{
  const r=filtered[openIndex];if(!r||busy)return;
  const value=!favorites.has(r.id);
  if(serverMode){
    try {await change("favorite",[r.id],value);refreshHeart();}catch(e){alert(e.message);}
  }else{value?favorites.add(r.id):favorites.delete(r.id);save("memories-favorites-v1",[...favorites]);refreshHeart();}
});
function step(n){if(openIndex+n>=0&&openIndex+n<filtered.length){openIndex+=n;setMedia();}}
$("#prev").addEventListener("click",()=>step(-1));$("#next").addEventListener("click",()=>step(1));$("#closeViewer").addEventListener("click",()=>dialog.close());
dialog.addEventListener("close",()=>{const r=filtered[openIndex];$("#viewerMedia").replaceChildren();openIndex=-1;if(view==="favorites"){render();}else if(r){const cardEl=$("#gallery").querySelectorAll(".media-card");const idx=filtered.indexOf(r);if(idx>=0&&idx<cardEl.length){const old=cardEl[idx];const newCard=card(r,idx);old.replaceWith(newCard);}}});
document.addEventListener("keydown",e=>{
  if(dialog.open){if(e.key==="ArrowLeft"){e.preventDefault();step(-1);}if(e.key==="ArrowRight"){e.preventDefault();step(1);}return;}
  if(e.key==="/"&&!["INPUT","SELECT","TEXTAREA"].includes(document.activeElement?.tagName)){e.preventDefault();$("#search").focus();}
});
function refreshSelection(){
  $("#selectionBar").hidden=!selectionMode||!serverMode;
  $("#selectionToggle").textContent=selectionMode?"Cancel selection":"Select";
  $("#selectionCount").textContent=num.format(selected.size)+" selected";
  $("#bulkAction").textContent=view==="trash"?"Restore selected":"Delete selected";
  $("#bulkAction").classList.toggle("danger",view!=="trash");
  $("#bulkAction").disabled=busy||selected.size===0;
  $("#addSelected").hidden=view==="trash";$("#exportSelected").hidden=view==="trash";
  $("#removeSelected").hidden=view!=="album";
  for(const id of ["#addSelected","#exportSelected","#removeSelected"])$(id).disabled=busy||!selected.size;
  $("#selectAll").disabled=busy||!filtered.length;
  $("#clearSelected").disabled=busy||!selected.size;
  $$("#gallery .media-card").forEach(el=>{
    let badge=el.querySelector(".select-check");
    if(selectionMode){
      if(!badge){badge=document.createElement("span");badge.className="select-check";el.append(badge);}
      const yes=selected.has(el.dataset.id);badge.textContent=yes?"✓":"";el.classList.toggle("chosen",yes);el.setAttribute("aria-pressed",String(yes));
    }else{badge?.remove();el.classList.remove("chosen");el.removeAttribute("aria-pressed");}
  });
}
$("#selectionToggle").addEventListener("click",()=>{selectionMode=!selectionMode;selected.clear();refreshSelection();});
$("#selectAll").addEventListener("click",()=>{filtered.forEach(r=>selected.add(r.id));refreshSelection();});
$("#clearSelected").addEventListener("click",()=>{selected.clear();refreshSelection();});
async function api(body){
  const response=await fetch("/api/mutate",{method:"POST",headers:{"Content-Type":"application/json","X-Memories-Token":token},body:JSON.stringify(body)});
  const result=await response.json();if(!response.ok)throw Error(result.error||"Could not update the library.");
  return result;
}
async function change(action, ids, value=null, confirmation=null){
  if(busy)throw Error("Another operation is running.");busy=true;refreshSelection();
  try{
    const result=await api({action,ids,value,confirmation});
    const idMap=new Map(records.map(r=>[r.id,r]));
    for(const edit of result.changes){
      const r=idMap.get(edit.id);if(!r)continue;Object.assign(r,edit);
      if("favorite" in edit)edit.favorite?favorites.add(r.id):favorites.delete(r.id);
      if(edit.purged)favorites.delete(r.id);
    }
    return result.changes.length;
  }finally{busy=false;refreshSelection();}
}
function afterMutation(message){
  if(dialog.open){openIndex=-1;dialog.close();}
  selectionMode=false;selected.clear();updateLibraryStats();render();notice(message);
}
async function deleteOrRestore(ids, action){
  if(!ids.length||busy)return;
  if(action==="delete"&&!confirm("Move "+num.format(ids.length)+" "+(ids.length===1?"memory":"memories")+" to Recently Deleted? You can restore them anytime."))return;
  try{
    const n=await change(action,ids);
    afterMutation(num.format(n)+(n===1?" memory":" memories")+(action==="delete"?" moved to Recently Deleted.":" restored."));
  }catch(e){if(dialog.open)alert(e.message);else notice(e.message,true);}
}
$("#bulkAction").addEventListener("click",()=>deleteOrRestore([...selected],view==="trash"?"restore":"delete"));
$("#viewerDelete").addEventListener("click",()=>{const r=filtered[openIndex];if(r)deleteOrRestore([r.id],"delete");});
$("#viewerRestore").addEventListener("click",()=>{const r=filtered[openIndex];if(r)deleteOrRestore([r.id],"restore");});
$("#viewerPurge").addEventListener("click",async()=>{
  const r=filtered[openIndex];if(!r||busy)return;
  const confirmation=prompt("Permanently remove this file from final_memories? It cannot be restored through this app. Your original Snapchat exports are not touched. Type DELETE to confirm.");
  if(confirmation!=="DELETE")return;
  try{await change("purge",[r.id],null,confirmation);afterMutation("Memory permanently deleted.");}catch(e){alert(e.message);}
});
async function albumOperation(body){
  try{
    const result=await api(body);albums=result.albums;updateAlbums();return result;
  }catch(e){alert(e.message);return null;}
}
async function makeAlbum(){
  const name=prompt("Name your new album:");if(!name?.trim())return null;
  return await albumOperation({action:"album_create",name:name.trim()});
}
$("#newAlbum").addEventListener("click",async()=>{const r=await makeAlbum();if(r)setView("album",r.album);});
$("#renameAlbum").addEventListener("click",async()=>{
  const a=activeAlbum();if(!a)return;const name=prompt("Rename album:",a.name);
  if(name?.trim()&&await albumOperation({action:"album_rename",album:a.id,name:name.trim()}))render();
});
$("#deleteAlbum").addEventListener("click",async()=>{
  const a=activeAlbum();if(a&&confirm('Delete album "'+a.name+'"? The memories themselves will not be deleted.')){
    if(await albumOperation({action:"album_delete",album:a.id}))setView("all");
  }
});
const picker=$("#albumPicker");
function populatePicker(preferred=""){
  const choice=$("#albumChoice");choice.replaceChildren();
  for(const a of albums){const option=document.createElement("option");option.value=a.id;option.textContent=a.name;choice.append(option);}
  if(preferred)choice.value=preferred;$("#pickerAdd").disabled=!albums.length;
}
function pickAlbum(ids){
  if(!ids.length)return;pickerIds=[...ids];$("#albumPickerCount").textContent=num.format(ids.length)+" selected";
  populatePicker();picker.showModal();
}
$("#pickerNew").addEventListener("click",async()=>{const result=await makeAlbum();if(result)populatePicker(result.album);});
$("#pickerAdd").addEventListener("click",async()=>{
  const album=$("#albumChoice").value;if(!album||!pickerIds.length)return;
  if(await albumOperation({action:"album_add",album,ids:pickerIds})){
    picker.close();if(dialog.open){openIndex=-1;dialog.close();}
    notice("Added "+num.format(pickerIds.length)+" memories to album.");pickerIds=[];
    selectionMode=false;render();
  }
});
$("#addSelected").addEventListener("click",()=>pickAlbum([...selected]));
$("#viewerAlbum").addEventListener("click",()=>{const r=filtered[openIndex];if(r)pickAlbum([r.id]);});
$("#removeSelected").addEventListener("click",async()=>{
  if(selected.size&&confirm("Remove selected memories from this album? The files stay in your library.")){
    if(await albumOperation({action:"album_remove",album:albumId,ids:[...selected]})){selectionMode=false;render();notice("Removed from album.");}
  }
});
function renderManage(){
  const live=records.filter(r=>!r.deleted_at&&!r.purged);
  $("#manageTotal").textContent=num.format(live.length);
  $("#managePhotos").textContent=num.format(live.filter(r=>r.type==="photo").length);
  $("#manageVideos").textContent=num.format(live.filter(r=>r.type==="video").length);
  $("#manageDuplicates").textContent=num.format(live.filter(r=>r.duplicate_of).length);
  $("#folderList").replaceChildren();
  for(const folder of folders){const span=document.createElement("span");span.textContent="▱  "+folder;$("#folderList").append(span);}
  $("#importHistory").replaceChildren();
  if(!imports.length)$("#importHistory").textContent="No new-folder scans yet.";
  for(const item of imports){
    const row=document.createElement("div");row.className="import-row";
    const left=document.createElement("span"),right=document.createElement("span");
    left.textContent=new Date(item.created_at).toLocaleString();
    right.textContent="+"+num.format(item.added)+" memories · "+item.duplicates+" duplicates · "+item.thumbnails+" thumbnails";
    row.append(left,right);$("#importHistory").append(row);
  }
  const ok=live.filter(r=>r.vision_indexed).length;
  const errors=live.filter(r=>r.vision_error).length;
  const gps=live.filter(hasGPS),located=gps.filter(r=>r.location_indexed).length;
  $("#visionStats").textContent=num.format(ok)+" of "+num.format(live.length)+" indexed · "+num.format(errors)+" unavailable or incomplete";
  $("#locationStats").textContent=num.format(gps.length)+" memories with GPS · "+num.format(located)+" location records indexed";
  $("#mapInstallNotice").hidden=mapsReady;
  for(const id of ["#scanLibrary","#visionStart","#visionTest","#locationStart"])$(id).disabled=currentJob.state==="running";
}
function showJob(){
  const j=currentJob;
  $("#jobPanel").hidden=j.state==="idle";
  $("#jobTitle").textContent=j.kind==="export"?"Export selected memories":j.kind==="vision"?"On-device image analysis":j.kind==="vision_test"?"Vision test":j.kind==="locations"?"Location index":"Library import";
  $("#jobProgress").hidden=j.state!=="running";
  $("#dismissJob").hidden=j.state==="running";
  $("#jobProgress").max=Math.max(1,j.total||0);$("#jobProgress").value=j.done||0;
  let message=j.message||"Preparing";
  if(j.state==="done"&&j.kind==="import")message=num.format(j.result.added)+" memories added · "+j.result.duplicates+" potential duplicates · "+j.result.thumbnails+" thumbnails";
  if(j.state==="done"&&j.kind==="export")message="Saved "+j.result.count+" memories to memories_app/exports/"+j.result.filename;
  if(j.state==="done"&&["vision","vision_test"].includes(j.kind))message=num.format(j.result.indexed)+" memories indexed · "+j.result.errors+" unavailable or incomplete"+(j.result.sampleErrors?.length?" · "+j.result.sampleErrors[0]:"");
  if(j.state==="done"&&j.kind==="locations")message=num.format(j.result.indexed)+" locations indexed · "+num.format(j.result.matched)+" approximate place names";
  if(j.state==="error")message="Operation stopped: "+message;
  $("#jobMessage").textContent=message;
  if(view==="manage")for(const id of ["#scanLibrary","#visionStart","#visionTest","#locationStart"])$(id).disabled=j.state==="running";
}
async function refreshState(){
  const response=await fetch("/api/state");if(!response.ok)throw Error("Couldn't refresh library");
  const data=await response.json();
  records.splice(0,records.length,...data.records);records.forEach(prepareRecord);
  favorites=new Set(records.filter(r=>r.favorite).map(r=>r.id));
  albums=data.albums;imports=data.imports;folders=data.folders;mapsReady=!!data.mapsReady;
  updateLibraryStats();render();
}
async function pollJob(){
  try{
    const response=await fetch("/api/job");if(!response.ok)throw Error("Couldn't check progress");
    currentJob=await response.json();showJob();
    if(currentJob.state==="running"){jobPoll=setTimeout(pollJob,1000);return;}
    if(["done","error"].includes(currentJob.state)&&["import","vision","vision_test","locations"].includes(currentJob.kind))await refreshState();
  }catch(e){notice(e.message,true);}
}
async function startJob(action,ids=[]){
  if(currentJob.state==="running"){notice("Another import or export is running.",true);return;}
  try{
    const result=await api({action,ids});currentJob=result.job;showJob();
    if(dialog.open){openIndex=-1;dialog.close();}
    selectionMode=false;selected.clear();refreshSelection();
    clearTimeout(jobPoll);jobPoll=setTimeout(pollJob,700);
  }catch(e){alert(e.message);}
}
$("#scanLibrary").addEventListener("click",()=>startJob("import_start"));
$("#exportSelected").addEventListener("click",()=>startJob("export_start",[...selected]));
$("#viewerExport").addEventListener("click",()=>{const r=filtered[openIndex];if(r)startJob("export_start",[r.id]);});
$("#exportAlbum").addEventListener("click",()=>{
  const a=activeAlbum();if(!a)return;
  const ids=new Set(a.members),live=records.filter(r=>ids.has(r.id)&&!r.deleted_at&&!r.purged).map(r=>r.id);
  if(!live.length){notice("This album is empty.",true);return;}
  startJob("export_start",live);
});
$("#dismissJob").addEventListener("click",()=>{currentJob={state:"idle"};showJob();});
function hasGPS(r){return Number.isFinite(r.lat)&&Number.isFinite(r.lon)&&Math.abs(r.lat)<=90&&Math.abs(r.lon)<=180&&(r.lat!==0||r.lon!==0);}
function wordHit(hay,word,flex=false){
  if(hay.includes(word))return true;
  if(flex&&word.length>3){if(word.endsWith("ies")&&hay.includes(word.slice(0,-3)+"y"))return true;if(word.endsWith("s")&&hay.includes(word.slice(0,-1)))return true;}
  return false;
}
function matchesSearch(r,words,scope){
  return words.every(word=>{
    if(scope==="text")return wordHit(r.ocrText,word);
    if(scope==="visual")return wordHit(r.visualText,word,true);
    if(scope==="place")return wordHit(r.placeText,word);
    if(scope==="metadata")return wordHit(r.metadataText,word);
    return wordHit(r.searchText,word)||wordHit(r.visualText,word,true);
  });
}
function searchScore(r,words,scope){
  return words.reduce((score,word)=>{
    let visual=0;
    for(const l of r.labels||[])if(wordHit(l.name.toLowerCase().replaceAll("_"," "),word,true))visual=Math.max(visual,l.confidence||0);
    if(scope==="visual")return score+visual;
    return score+visual+(wordHit(r.ocrText,word)?2:0)+(wordHit(r.placeText,word)?1:0)+(wordHit(r.metadataText,word)?1:0);
  },0);
}
function renderMap(items){
  if(!mapInstance){
    mapInstance=new window.LocalMemoryMap($("#memoryMap"),ids=>{locationSelection=new Set(ids);render();});
    $("#mapZoomOut").addEventListener("click",()=>mapInstance.changeZoom(1/1.6));
    $("#mapZoomIn").addEventListener("click",()=>mapInstance.changeZoom(1.6));
    $("#mapReset").addEventListener("click",()=>mapInstance.reset());
  }
  mapInstance.load();mapInstance.setRecords(items,locationSelection);
  $("#mapCount").textContent=num.format(items.length)+" geotagged memories";
  $("#mapClear").hidden=!locationSelection.size;
  $("#mapSelection").textContent=locationSelection.size?num.format(items.filter(r=>locationSelection.has(r.id)).length)+" memories selected on the map":"Click a marker or cluster to view its memories. Drag to pan; scroll to zoom.";
  const counts=new Map();
  for(const r of items){const place=r.city||r.country;if(place)counts.set(place,(counts.get(place)||0)+1);}
  $("#topPlaces").replaceChildren();
  for(const [name,n] of [...counts].sort((a,b)=>b[1]-a[1]).slice(0,12)){
    const button=document.createElement("button");button.textContent=name+" · "+num.format(n);
    button.addEventListener("click",()=>{$("#searchScope").value="place";$("#search").value=name;locationSelection.clear();render();});
    $("#topPlaces").append(button);
  }
}
$("#mapClear").addEventListener("click",()=>{locationSelection.clear();render();});
$("#visionTest").addEventListener("click",()=>startJob("vision_test"));
$("#visionStart").addEventListener("click",()=>startJob("vision_start"));
$("#locationStart").addEventListener("click",()=>startJob("location_start"));
if(serverMode){showJob();if(currentJob.state==="running")jobPoll=setTimeout(pollJob,500);}
render();


