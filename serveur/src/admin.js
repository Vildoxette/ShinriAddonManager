/** Page d'administration : signalements, retraits et bannissements. Elle ne contient aucun secret : la clé est demandée à l'ouverture. */
export const ADMIN_PAGE = `<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Administration du Workshop communautaire</title>
<style>
:root{color-scheme:dark}*{box-sizing:border-box}[hidden]{display:none!important}
body{margin:0;background:#120d0f;color:#f6efee;font:15px/1.45 "Segoe UI",system-ui,sans-serif}
main{max-width:1060px;margin:0 auto;padding:28px 20px 60px}
h1{font-size:24px;font-style:italic;font-weight:800;margin:0 0 4px}
p{margin:4px 0;color:#ab999c}
input,button{font:inherit;border-radius:7px;border:1px solid #3d2b31;background:#271c20;color:inherit;padding:8px 12px}
button{cursor:pointer;font-weight:600}button:hover{border-color:#d91f36}button.go{background:#d91f36;border-color:#d91f36;color:#fff}
form{display:flex;gap:8px;margin:18px 0;flex-wrap:wrap}form input{flex:1;min-width:240px}
nav{display:flex;gap:8px;margin:18px 0 10px;flex-wrap:wrap}nav button[aria-pressed=true]{background:#431721;border-color:#d91f36}
article{display:flex;gap:16px;background:#1b1417;border:1px solid #3d2b31;border-radius:10px;padding:14px;margin:10px 0}
article img{width:180px;height:101px;object-fit:cover;border-radius:6px;background:#0c0809;flex:none}
article div{flex:1;min-width:0}h2{font-size:17px;margin:0 0 2px;overflow-wrap:anywhere}
.why{color:#ffb95e;margin:6px 0 0;padding-left:18px}.act{display:flex;gap:8px;margin-top:10px;flex-wrap:wrap}
.state{font-size:12px;font-weight:700;padding:2px 9px;border-radius:99px;background:#271c20;margin-left:8px}
.masque,.attente{background:#f7a83e;color:#120d0f}#say{min-height:22px;color:#ffb95e}
@media(max-width:640px){article{flex-direction:column}article img{width:100%;height:auto}}
</style></head><body><main>
<h1>Workshop communautaire</h1><p id="use">Entrez votre clé d'administration (ADMIN_KEY).</p>
<form id="login"><input id="key" type="password" autocomplete="current-password" placeholder="Clé d'administration" required><button class="go">Ouvrir</button></form>
<p id="say" role="status"></p><nav id="tabs" hidden></nav><section id="list"></section></main>
<script>
const $=id=>document.getElementById(id);let key="",data=null,tab="voir";
const why={illegal:"Contenu illégal",choquant:"Contenu choquant",droits:"Droits d'auteur",tromperie:"Ne correspond pas à la description",ne_marche_pas:"Ne fonctionne pas",autre:"Autre"};
const states={visible:"En ligne",masque:"Masqué",attente:"En attente de validation"};
async function call(path,method="GET"){const r=await fetch("/api/v1/admin/"+path,{method,headers:{authorization:"Bearer "+key}});const d=await r.json();if(!r.ok)throw new Error(d.error);return d}
const el=(tag,text,cls)=>{const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e};
async function load(){data=await call("tableau");$("login").hidden=true;$("tabs").hidden=false;
$("use").textContent=data.packs.length+" pack(s), "+Math.round(data.used/1048576)+" Mo utilisés sur "+Math.round(data.most/1048576)+" Mo.";draw()}
async function act(path,question){if(question&&!confirm(question))return;try{await call(path,"POST");$("say").textContent="C'est fait.";await load()}catch(e){$("say").textContent=e.message}}
function draw(){const todo=data.packs.filter(p=>p.reports||p.state!=="visible");const views={voir:["À vérifier ("+todo.length+")",todo],tous:["Tous les packs ("+data.packs.length+")",data.packs],bannis:["Auteurs bannis ("+data.banned.length+")",null]};
$("tabs").replaceChildren(...Object.entries(views).map(([name,[label]])=>{const b=el("button",label);b.setAttribute("aria-pressed",name===tab);b.onclick=()=>{tab=name;draw()};return b}));
const list=$("list");list.replaceChildren();
if(tab==="bannis"){for(const a of data.banned){const c=el("article"),d=el("div");d.append(el("h2",a.name||"Auteur sans nom"),el("p","Banni le "+a.created_at.slice(0,10)));const b=el("button","Réintégrer");b.onclick=()=>act("auteurs/"+a.author+"/reintegrer");const r=el("div",undefined,"act");r.append(b);d.append(r);c.append(d);list.append(c)}
if(!data.banned.length)list.append(el("p","Aucun auteur banni."));return}
for(const p of views[tab][1]){const c=el("article");if(p.previews){const i=el("img");i.alt="";cover(p,i);c.append(i)}
const d=el("div"),h=el("h2",(p.type==="collection"?"Collection ("+p.count+" packs) : ":"")+p.title);h.append(el("span",states[p.state],"state "+p.state));d.append(h,el("p","Par "+p.author+" · "+p.updated_at.slice(0,10)+" · version "+p.version+" · "+p.downloads+" installation(s) · "+(p.size/1048576).toFixed(1)+" Mo"));
if(p.description)d.append(el("p",p.description.slice(0,400)));
const mine=data.reports.filter(r=>r.pack===p.id);if(mine.length){const u=el("ul",undefined,"why");for(const r of mine)u.append(el("li",why[r.reason]+(r.note?" : "+r.note:"")));d.append(u)}
const row=el("div",undefined,"act");const add=(t,path,q)=>{const b=el("button",t);b.onclick=()=>act(path,q);row.append(b)};
if(p.state!=="visible"||mine.length)add(p.state==="visible"?"Rien à signaler":"Mettre en ligne","packs/"+p.id+"/afficher");
if(p.state==="visible")add("Masquer","packs/"+p.id+"/masquer");
add("Supprimer","packs/"+p.id+"/supprimer","Supprimer définitivement « "+p.title+" » et ses fichiers ?");
add("Bannir l'auteur","auteurs/"+p.author_id+"/bannir","Bannir "+p.author+" et supprimer tous ses packs ?");d.append(row);c.append(d);list.append(c)}
if(!views[tab][1].length)list.append(el("p",tab==="voir"?"Rien à vérifier.":"Aucun pack pour le moment."))}
async function cover(p,i){try{const r=await fetch("/api/v1/packs/"+p.id+"/apercus/1?v="+p.version,{headers:{authorization:"Bearer "+key}});if(r.ok)i.src=URL.createObjectURL(await r.blob())}catch{}}
$("login").onsubmit=async e=>{e.preventDefault();key=$("key").value.trim();try{$("say").textContent="";await load()}catch(x){$("say").textContent=x.message}};
</script></body></html>`;
