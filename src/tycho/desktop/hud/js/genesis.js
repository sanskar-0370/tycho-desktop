const stages = [
  [0,"Dormancy"], [.1,"Awakening"], [.31,"Neural assembly"],
  [.51,"System recognition"], [.74,"Interface assembly"], [.88,"Ready"]
];
export function genesis(eye, restore, info){
  const hud=document.getElementById("genesis");
  let frame,start,stage;
  function finish(){
    if(hud.hidden)return;
    cancelAnimationFrame(frame);
    hud.hidden=true;
    document.body.classList.remove("boot","assemble");
    eye.start(1); restore();
  }
  function step(now){
    const p=Math.max(0,(now-start)/3500);
    if(p>=1){finish();return}
    const i=stages.findLastIndex(([t])=>p>=t);
    if(i!==stage){
      stage=i;
      document.getElementById("phase").textContent=stages[i][1];
      if(i===1)eye.state("wake");
      if(i>=4)document.body.classList.add("assemble");
      if(i===5)restore();
    }
    if(i===3){
      const details=document.getElementById("recognition"),summary=info();
      if(details.textContent!==summary)details.textContent=summary;
    }
    eye.start(p);
    frame=requestAnimationFrame(step);
  }
  document.getElementById("skip").onclick=finish;
  document.addEventListener("pointerdown",e=>{if(!hud.hidden&&!e.target.closest("#skip"))finish()},true);
  document.addEventListener("keydown",e=>{
    if(!hud.hidden){
      finish();
      if(e.key==="Escape"){e.preventDefault();e.stopImmediatePropagation()}
    }
  },true);
  return {
    finish,
    play(){
      finish();stage=-1;start=performance.now();
      hud.hidden=false;
      document.body.classList.add("boot");
      document.getElementById("recognition").textContent="";
      eye.state("dormant");eye.start(0);
      frame=requestAnimationFrame(step);
    }
  };
}
