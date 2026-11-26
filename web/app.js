const $ = id => document.getElementById(id);
const fields = ['q','location','entry','remote','year','skills'];
const read = (key,fallback) => {try{return JSON.parse(localStorage.getItem('atlas-'+key))??fallback;}catch{return fallback;}};
const persist=(key,x)=>localStorage.setItem('atlas-'+key,JSON.stringify(x));
let saved=read('saved',{}),hidden=read('hidden',[]),prefs=read('prefs',{}),controller,view='discover',last=null;
function el(tag,text,cls){const n=document.createElement(tag);if(text)n.textContent=text;if(cls)n.className=cls;return n;}
function link(title,url){const a=el('a',title);a.href=url;a.target='_blank';a.rel='noopener noreferrer';return a;}
function button(label,action){const b=el('button',label);b.onclick=action;return b;}
function params(){
  return {q:$('q').value.trim(),location:$('location').value,entry:$('entry').checked,remote:$('remote').checked,
    year:$('year').value.trim(),strict_year:$('strict').checked,skills:favoriteSkills(),hidden:hidden.slice(-500)};
}
function favoriteSkills(){
  const explicit=$('skills').value.trim();
  if(explicit)return explicit;
  const known=['python','java','javascript','react','sql','robotics','rust','data','design','sales','marketing'];
  const titles=Object.values(saved).map(j=>j.title.toLowerCase().split(/\W+/));
  return known.filter(skill=>titles.some(t=>t.includes(skill))).join(' ');
}
for(const [id,v] of Object.entries(prefs)){if(!$(id))continue;if($(id).type==='checkbox')$(id).checked=Boolean(v);else $(id).value=v;}
function card(j){
  const n=el('article','', 'card'),top=el('div','','row'),labels=el('div',j.sources.join(' � '),'src');
  top.append(el('span',j.company||'Employer unspecified','org'),labels);
  const h=el('h3');h.append(link(j.title,j.url));n.append(top,h,el('p',[j.location||'Location unspecified',j.level,j.posted].filter(Boolean).join(' � '),'meta'));
  if(j.evidence)n.append(el('q',j.evidence));
  if(j.matches.length||j.skills.length)n.append(el('p','Matched '+[...new Set([...j.matches,...j.skills])].join(', '),'note'));
  if($('year').value)n.append(el('p',j.years.length?'Graduation year in listing: '+j.years.join(', '):'Graduation year unspecified','note'));
  const actions=el('div','','actions');actions.append(button(saved[j.id]?'Unsave':'Save',()=>{
    if(saved[j.id])delete saved[j.id];else saved[j.id]=j;
    persist('saved',saved);render();
  }),button('Hide',()=>{hidden=[...new Set([...hidden,j.id])].slice(-500);persist('hidden',hidden);render();}));
  n.append(actions);return n;
}
function render(){
  $('count').textContent=Object.keys(saved).length;
  $('saved').classList.toggle('selected',view==='saved');$('discover').classList.toggle('selected',view==='discover');
  const rows=(view==='saved'?Object.values(saved):last?.jobs||[]).filter(j=>!hidden.includes(j.id));
  $('heading').textContent=(view==='saved'?'Saved roles':'Matching roles')+' � '+rows.length;
  $('restore').hidden=!hidden.length;
  $('results').replaceChildren(...rows.map(card));
  if(!rows.length)$('results').append(el('p',view==='saved'?'Jobs you save will appear here.':'No matching indexed roles yet. Check the sources or broaden your preferences.'));
  const leads=view==='saved'?[]:last?.leads||[];
  $('webzone').hidden=!leads.length;$('leads').replaceChildren(...leads.map(j=>link(j.title,j.url)));
}
async function search(){
  const s=params();if(s.year&&!/^20\d{2}$/.test(s.year)){$('state').textContent='Enter a four-digit graduation year.';return;}
  const remembered=Object.fromEntries([...fields,'strict'].map(id=>[id,$(id).type==='checkbox'?$(id).checked:$(id).value]));
  persist('prefs',remembered);controller?.abort();controller=new AbortController();
  const signal=controller.signal;view='discover';last=null;render();$('state').textContent='Searching.';$('speed').textContent='';
  try{
    const r=await fetch('/api/search',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(s),signal});
    if(!r.ok)throw Error('Search request failed');
    const reader=r.body.getReader(),dec=new TextDecoder();let buf='',first=true;
    while(true){const {done,value}=await reader.read();if(done)break;buf+=dec.decode(value,{stream:true});let cut;
      while((cut=buf.indexOf('\n'))>=0){last=JSON.parse(buf.slice(0,cut));buf=buf.slice(cut+1);
        if(first){$('speed').textContent='Index response � '+last.ms+' ms';first=false;}
        $('state').textContent=Object.entries(last.providers).map(([k,v])=>k+' � '+v).join('   /   ');render();}
    }
  }catch(e){if(!signal.aborted)$('state').textContent='Search unavailable. Please retry.';}
}
let indexed=-1;
async function status(){
  try{const r=await fetch('/api/status');if(!r.ok)return;const d=await r.json();
    $('coverage').textContent=d.indexed.toLocaleString()+' indexed openings';
    $('planner').hidden=!d.planner;
    $('sources').replaceChildren(el('p','Brave Web � '+(d.brave?'enabled':'API key required')),el('p','Adzuna � '+(d.adzuna?'enabled':'API keys required')),
      ...d.boards.map(b=>el('p',b.bucket+' � '+b.count+' � '+b.status+' � '+new Date(b.at*1000).toLocaleString())));
    if(indexed===0&&d.indexed>0&&view==='discover')search();
    indexed=d.indexed;
  }catch{$('coverage').textContent='Index status unavailable';}
}
$('search').onsubmit=e=>{e.preventDefault();search();};$('apply').onclick=search;$('discover').onclick=()=>{view='discover';render();};
$('saved').onclick=()=>{view='saved';render();};$('restore').onclick=()=>{hidden=[];persist('hidden',hidden);search();};
$('clear').onclick=()=>{for(const id of ['location','skills','year'])$(id).value='';for(const id of ['remote','entry','strict'])$(id).checked=false;search();};
$('planner').onclick=async()=>{
  try{const r=await fetch('/api/plan',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:$('q').value})});
    if(!r.ok)throw Error();const p=await r.json();for(const [id,v] of Object.entries(p)){if($(id).type==='checkbox')$(id).checked=v;else $(id).value=v;}
    search();
  }catch{$('state').textContent='Could not interpret this query. Use the search fields.';}
};
search();status();setInterval(status,15000);
