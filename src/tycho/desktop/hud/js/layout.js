const $=id=>document.getElementById(id);
const main=document.querySelector("main");
const panels=[$("system"),$("activity")];
const narrow=matchMedia("(max-width:1020px)");
const clamp=(n,lo,hi)=>Math.max(lo,Math.min(n,hi));

export function layout(prefs,save){
  let drawer, mode;
  const config=()=>prefs.layout[mode]??={
    system:{side:"left",closed:mode!=="full"},
    activity:{side:"right",closed:mode==="core"}
  };
  function paint(){
    const width=main.clientWidth, height=main.clientHeight;
    const sizes={left:0,right:0};
    for (const panel of panels){
      const name=panel.id, p=config()[name], edge=$("open-"+name);
      const side=narrow.matches?(name==="system"?"left":"right"):p.side;
      const closed=narrow.matches?drawer!==name:p.closed;
      panel.inert=closed;
      panel.classList.toggle("closed",closed);
      panel.dataset.side=side;
      edge.hidden=!closed;
      edge.className="edge "+(side==="float"?(name==="system"?"left":"right"):side);
      const floating=side==="float";
      const max=mode==="stream" && name==="activity" ? .56 : .32;
      const w=clamp(p.width || (mode==="stream"&&name==="activity"?width*.4:width*.216),270,
        floating?width-10:Math.min(width*max,mode==="stream"?800:490));
      const h=clamp(p.height||height*.83,300,height-8);
      const res=panel.querySelector(".resize");
      res.setAttribute("aria-valuenow",Math.round(w));
      res.setAttribute("aria-valuemin","270");
      res.setAttribute("aria-valuemax",Math.round(floating?width-10:width*max));
      panel.style.width=narrow.matches?"":w+"px";
      panel.style.height=floating?h+"px":"";
      panel.style.left=floating?clamp(p.x,4,width-w-4)+"px":"";
      panel.style.top=floating?clamp(p.y,4,height-h-4)+"px":"";
      if(!closed&&!floating&&!narrow.matches)sizes[side]=w;
    }
    for(const side in sizes)main.style.setProperty("--"+side,sizes[side]+"px");
  }
  function dock(panel,side){
    const p=config()[panel.id], other=config()[panels.find(el=>el!==panel).id];
    if(other.side===side)other.side=side==="left"?"right":"left";
    p.side=side;
  }
  for(const panel of panels){
    const name=panel.id;
    const close=panel.querySelector(".collapse"),edge=$("open-"+name);
    close.onclick=()=>{
      drawer=null;
      if(!narrow.matches)config()[name].closed=true;
      paint();save();edge.focus();
    };
    edge.onclick=()=>{
      drawer=name;
      if(!narrow.matches)config()[name].closed=false;
      paint();save();close.focus();
    };
    const grip=panel.querySelector(".handle"),res=panel.querySelector(".resize");
    res.onkeydown=e=>{
      if(!["ArrowRight","ArrowLeft"].includes(e.key))return;
      e.preventDefault();
      const p=config()[name];
      p.width=panel.offsetWidth+((e.key==="ArrowRight")!==(p.side==="right")?12:-12);
      paint();save();
    };
    for(const el of [grip,res])el.onpointerdown=e=>{
      if(narrow.matches||e.button!==0||e.target.closest("button"))return;
      const p=config()[name],x=panel.offsetLeft,y=panel.offsetTop,w=panel.offsetWidth,h=panel.offsetHeight;
      const origin=main.getBoundingClientRect().left;
      let frame,changed=false;
      el.setPointerCapture(e.pointerId);
      document.body.classList.add("dragging");
      el.onpointermove=m=>{
        const dx=m.clientX-e.clientX,dy=m.clientY-e.clientY;
        if(!changed&&Math.abs(dx)+Math.abs(dy)<4)return;
        changed=true;
        if(el===grip){
          Object.assign(p,{side:"float",x:x+dx,y:y+dy,width:w,height:Math.min(h,main.clientHeight-8)});
          const px=m.clientX-origin;
          if(px<55||px>main.clientWidth-55)main.dataset.snap=px<55?"left":"right";
          else delete main.dataset.snap;
        }else{
          p.width=w+dx*(p.side==="right"?-1:1);
          if(p.side==="float")p.height=h+dy;
        }
        if(!frame)frame=requestAnimationFrame(()=>{frame=0;paint()});
      };
      el.onlostpointercapture=()=>{
        el.onpointermove=null;
        if(main.dataset.snap)dock(panel,main.dataset.snap);
        delete main.dataset.snap;
        cancelAnimationFrame(frame);
        document.body.classList.remove("dragging");paint();save();
      };
    };
  }
  $("stage").addEventListener("pointerdown",()=>{if(drawer){drawer=null;paint()}});
  $("restore").onclick=()=>{prefs.layout={};drawer=null;paint();save()};
  $("swap").onclick=()=>{
    const side=config().system.side==="left"?"right":"left";
    dock($("system"),side);dock($("activity"),side==="left"?"right":"left");
    paint();save();
  };
  function resize(){
    $("swap").disabled=narrow.matches;
    paint();
  }
  mode=prefs.view;
  new ResizeObserver(resize).observe(main);
  narrow.onchange=()=>{drawer=null;resize()};
  resize();
  return next=>{mode=next;drawer=null;paint()};
}
