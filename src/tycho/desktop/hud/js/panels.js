import {icon} from "./icons.js";
export const $=id=>document.getElementById(id);
export function el(tag,cls,text){
  const node=document.createElement(tag);
  if(cls)node.className=cls;
  if(text!=null)node.textContent=text;
  return node;
}
export function log(title,text,kind=""){
  const list=$("log"), item=el("div","event"), row=el("div","row");
  item.dataset.kind=kind;
  row.append(el("span","",title),el("time","",new Date().toLocaleTimeString("en-GB")));
  item.append(row,document.createTextNode(text));
  list.append(item);
  if(list.children.length>120)list.firstChild.remove();
  list.scrollTop=list.scrollHeight;
}
$("clear").onclick=()=>$("log").replaceChildren();

const meters={},nodes={};
for(const [id,name] of Object.entries({cpu:"CPU",ram:"Memory",gpu:"GPU",vram:"VRAM"})){
  const row=el("div","metric"),head=el("div","metric-title"),value=el("strong","","—");
  head.append(el("span","",name),value);
  const meter=el("div","meter"),fill=el("div"),plot=el("canvas");
  meter.append(fill);row.append(head);
  if(id==="cpu"||id==="gpu")row.append(plot);
  row.append(meter);
  $("metrics").append(row);
  meters[id]={value,fill,plot,samples:[]};
}
for(const [id,name,glyph] of [
  ["asus","Desktop","screen"],["lenovo","Lenovo Core","server"],
  ["ollama","Ollama","layers"],["memory","Shared memory","memory"]
]){
  const row=el("div","node"),description=el("div","",name),sub=el("small"),status=el("span");
  description.append(sub);row.append(icon(glyph),description,status);
  $("nodes").append(row);nodes[id]={row,sub,status};
}

function plot({plot:canvas,samples}){
  const w=canvas.clientWidth,h=canvas.clientHeight;
  if(!w||!h)return;
  canvas.width=2*w;canvas.height=2*h;
  const c=canvas.getContext("2d");c.scale(2,2);
  c.strokeStyle="#282d33";c.lineWidth=.8;
  for(let x=0;x<w;x+=w/12)c.strokeRect(x,0,w/12,h);
  if(!samples.length)return;
  const color=getComputedStyle(document.documentElement).getPropertyValue("--accent").trim();
  const fill=c.createLinearGradient(0,0,0,h);
  fill.addColorStop(0,color+"55");fill.addColorStop(1,color+"04");
  c.beginPath();
  samples.forEach((v,i)=>c.lineTo(w-3-(samples.length-1-i)*(w-6)/39,h-3-v*(h-6)/100));
  c.strokeStyle=color;c.lineWidth=1.6;c.stroke();
  c.lineTo(w-3,h);c.lineTo(w-3-(samples.length-1)*(w-6)/39,h);c.fillStyle=fill;c.fill();
  c.beginPath();c.arc(w-3,h-3-samples.at(-1)*(h-6)/100,2.4,0,Math.PI*2);c.fillStyle=color;c.fill();
}
for(const meter of [meters.cpu,meters.gpu])new ResizeObserver(()=>plot(meter)).observe(meter.plot);

function measure(id,v,detail){
  const m=meters[id];
  m.value.textContent=Number.isFinite(v)?Math.round(v)+"%":"—";
  m.plot.style.opacity=Number.isFinite(v)?"1":".3";
  if(detail)m.value.prepend(el("small","",detail+"   "));
  m.fill.style.width=(Number.isFinite(v)?Math.max(0,Math.min(100,v)):0)+"%";
  if(m.plot.isConnected){
    if(Number.isFinite(v))m.samples.push(v);
    else m.samples=[];
    if(m.samples.length>40)m.samples.shift();
    plot(m);
  }
}
function node(id,up,detail,on="Online",off="Offline"){
  const n=nodes[id];
  n.row.dataset.health=up==null?"unknown":up?"ok":"down";
  n.sub.textContent=detail??"";
  n.status.replaceChildren(el("b","dot"),document.createTextNode(up==null?"—":up?on:off));
}
export function instruments(data){
  if("asus" in data){
    const a=data.asus||{};
    measure("cpu",a.cpu_percent);
    measure("ram",a.ram_percent,a.ram_total_gb?`${a.ram_used_gb} / ${a.ram_total_gb} GB`:"");
    node("asus",a.device?true:null,a.device);
    $("devices").dataset.local=[
      [a.os,a.cores?`${a.cores} logical processors`:""].filter(Boolean).join(" · "),
      a.tycho_mib!=null?`Tycho ${a.tycho_mib} MiB · Disk ${a.disk_percent}% used`:"",
      a.rx_kib_s!=null && a.tx_kib_s!=null?`Network ↓ ${a.rx_kib_s} ↑ ${a.tx_kib_s} KiB/s`:"",
      a.pressure?.length?`High usage · ${a.pressure.join(" / ").toUpperCase()}`:""
    ].filter(Boolean).join("\n");
  }
  if("gpu" in data || data.asus===null){
    const g=data.gpu?.available?data.gpu:{};
    measure("gpu",g.util_percent,g.temp_c!=null?g.temp_c+" °C":"");
    measure("vram",g.vram_used_mb/g.vram_total_mb*100,g.vram_total_mb?
      `${(g.vram_used_mb/1024).toFixed(1)} / ${(g.vram_total_mb/1024).toFixed(1)} GB`:"");
    $("gpu-name").textContent=g.name||"";
  }
  if("lenovo" in data){
    const l=data.lenovo||{},m=l.metrics;
    node("lenovo",l.online,l.online?`${l.latency_ms} ms`:"");
    node("memory",l.memory,null,"Ready","Unavailable");
    $("devices").dataset.remote=[
      m?.os?m.os+" · "+m.machine:"",
      m?.ram_total_gb?`CPU ${m.cpu_percent}% · RAM ${m.ram_used_gb} / ${m.ram_total_gb} GB`:"",
      m?.disk_total_gb?`Disk free ${m.disk_free_gb} / ${m.disk_total_gb} GB`:"",
      ...(l.docker||[])
    ].filter(Boolean).join("\n");
  }
  if("ollama" in data){
    const o=data.ollama||{};
    node("ollama",o.online===false?false:o.available,o.name,"Installed",o.online?"Missing":"Offline");
  }
  $("devices").textContent=[$("devices").dataset.local,$("devices").dataset.remote].filter(Boolean).join("\n");
}
export function panels(send,notify){
  let processes=[],sort="ram";
  function refresh(){
    if(send("request_processes",{sort_by:sort})){
      $("refresh").setAttribute("aria-busy","true");
      $("proc-list").textContent="Reading processes…";
    }
  }
  function search(){if(send("search_memory",{query:$("query").value.trim(),limit:15}))$("results").textContent="Searching…"}
  function render(){
    const q=$("filter").value.toLowerCase();
    const list=$("proc-list");list.replaceChildren();
    for(const p of processes){
      if(!(p.name+" "+p.pid).toLowerCase().includes(q))continue;
      const entry=el("div","entry"),row=el("div","row"),end=el("button","",p.protected?"System":"End");
      end.disabled=p.protected;
      end.onclick=()=>{
        if(confirm(`End ${p.name} (PID ${p.pid})?`))send("terminate_process",{pid:p.pid,sort_by:sort});
      };
      row.append(el("span","",p.name),end);
      entry.append(row,el("span","micro",`${p.pid} · ${p.cpu_percent}% CPU · ${p.ram_mb} MB`));list.append(entry);
    }
    if(!list.childElementCount)list.textContent="No matching processes.";
  }
  document.querySelectorAll("[data-tab]").forEach(btn=>btn.onclick=()=>{
    document.querySelectorAll("[data-tab]").forEach(b=>{
      $(b.dataset.tab).hidden=b!==btn;b.setAttribute("aria-pressed",b===btn);
    });
    if(btn.dataset.tab==="processes")refresh();
    if(btn.dataset.tab==="memory")search();
    if(btn.dataset.tab==="stream")$("log").scrollTop=$("log").scrollHeight;
  });
  $("refresh").onclick=refresh;
  $("filter").oninput=render;
  $("sort").onclick=()=>{sort=sort==="ram"?"cpu":"ram";$("sort").textContent=sort.toUpperCase();refresh()};
  $("search").onsubmit=e=>{e.preventDefault();search()};
  $("recent").onclick=()=>{$("query").value="";search()};
  return data=>{
    if(data.type==="processes"){
      $("refresh").removeAttribute("aria-busy");
      processes=data.processes;render();
      if(data.error)$("proc-list").textContent=data.error;
    }
    if(data.type==="process_result"){notify(data.message,!data.ok);log("Processes",data.message)}
    if(data.type==="memory_results"){
      const list=$("results");list.replaceChildren();
      if(!data.results.length)list.textContent=data.error||"No matching memories.";
      for(const row of data.results){
        const entry=el("div","entry"),head=el("div","row"),use=el("button","","Use");
        use.onclick=()=>{$("prompt").value=`Regarding “${row.content.slice(0,120)}” `;$("prompt").focus()};
        head.append(el("span","micro",row.role+" · "+row.created_at.slice(0,16)),use);
        entry.append(head,document.createTextNode(row.content));list.append(entry);
      }
    }
  };
}
