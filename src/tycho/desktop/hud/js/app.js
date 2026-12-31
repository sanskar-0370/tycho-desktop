import {renderJobs} from "./jobs.js";
import {icon} from "./icons.js";
import {createEye} from "./cores.js";
import {genesis} from "./genesis.js";
import {layout} from "./layout.js";
import {$,el,log,instruments,panels} from "./panels.js";

const PREFS="tycho_draconis_prefs_v1", KEYS="tycho_custom_cmds";
const modes=["full","stream","core","focus"];
const colors={amber:"#ffb356",glacial:"#67cbff",amethyst:"#c59bff",emerald:"#56ddad",crimson:"#ff7070",obsidian:"#e5e8ed"};
function read(key,fallback){
  try{return JSON.parse(localStorage.getItem(key))??fallback}catch{return fallback}
}
const prefs={view:"full",theme:"amber",core:"draconis",perf:"balanced",glow:1,motion:1,
  customAccent:colors.amber,brain:"auto",intro:true,reduce:false,layout:{},...read(PREFS,{})};
if(!modes.includes(prefs.view))prefs.view="full";
const keys=read(KEYS,[
  {label:"GitHub",cmd:"Open GitHub",glyph:"terminal"},{label:"Volume up",cmd:"volume up",glyph:"speaker"},
  {label:"Mute",cmd:"mute",glyph:"mute"},{label:"Wi-Fi",cmd:"wifi settings",glyph:"wifi"},
  {label:"Spotify",cmd:"play synthwave on spotify",glyph:"music"},{label:"Lenovo IP",cmd:"What is my Lenovo server IP?",glyph:"server"}
]);
function save(){
  try{localStorage.setItem(PREFS,JSON.stringify(prefs));localStorage.setItem(KEYS,JSON.stringify(keys))}
  catch{notify("Settings could not be saved",true)}
}
const eye=createEye($("eye")),reflow=layout(prefs,save);
const osMotion=matchMedia("(prefers-reduced-motion: reduce)");
const reduced=()=>osMotion.matches||prefs.reduce||!prefs.motion;
const state={queue:[]},stats={};
let ws,retry=500,connected=false,transient="",listening=false,processing=false;
let hold,noticeTimer,modeTimer,waiting=false,recognizing=false;
let exiting=false;
function notify(message,error=false){
  clearTimeout(noticeTimer);
  $("notice").hidden=false;$("notice").className=error?"error":"";
  $("notice").textContent=message;
  noticeTimer=setTimeout(()=>$("notice").hidden=true,4000);
}
const messages={
  idle:["Standby","Ready for a command"],wake:["Awake","Wake phrase detected"],
  listening:["Listening","Speak your command"],processing:["Processing","Working on your request"],
  speaking:["Speaking","Playing voice reply"],executing:["Executing","Agent active"],
  completed:["Completed","Task complete"],error:["Error","Check the activity timeline"],
  privacy:["Privacy","Microphone, screen and camera paused"],offline:["Offline","Reconnecting to desktop…"],
  dormant:["Dormant","Connecting to desktop…"]
};

function refresh(){
  const phase=!connected?(ws?"offline":"dormant"):state.privacy?"privacy":transient==="wake"?"wake":
    listening?"listening":state.speaking?"speaking":recognizing||processing?"processing":
    state.task?"executing":transient||"idle";
  let [title,hint]=messages[phase];
  if(phase==="idle")hint=state.wake_enabled?'Say “Hey Tyco” or “Okay Tyco” · Ctrl + Space':"Press Ctrl + Space to speak";
  if(state.greeting&&["wake","speaking"].includes(phase))hint=state.greeting;
  if(listening&&state.follow_up)hint="Another command? No wake word needed.";
  if(exiting){title="Powered down";hint="With automatic startup, use your command shortcut to restart."}
  if(phase==="executing")hint=(state.progress || state.task.progress || state.task.goal).slice(0,76);
  if(state.bindings)hint=hint.replace("Ctrl + Space",state.bindings[0]);
  $("status").textContent=title;$("hint").textContent=hint;
  if($("genesis").hidden||document.body.classList.contains("assemble"))eye.state(phase);
  $("running").hidden=!state.task;
  $("running").textContent=state.task?[`${state.task.agent==="vision"?"Vision":"Desktop"} · ${state.task.goal}`,
    ...state.queue.map((goal,i)=>`${i+1}. ${goal}`)].join("\n"):"";
  $("voice-btn").setAttribute("aria-pressed",!!state.voice_enabled&&!state.privacy);
  $("cam-btn").setAttribute("aria-pressed",!!state.camera_enabled);
  $("privacy").setAttribute("aria-pressed",!!state.privacy);
  $("speak-btn").setAttribute("aria-pressed",listening);
  for(const b of document.querySelectorAll("[data-live],[data-mode]"))b.disabled=!connected;
  for(const id of ["cam-btn","speak-btn","vision-btn","voice-btn"])if(state.privacy)$(id).disabled=true;
  if(listening||recognizing||state.speaking)$("speak-btn").disabled=true;
  $("send").setAttribute("aria-busy",processing);
}
function signal(name,ms=1800){
  clearTimeout(hold);transient=name;refresh();
  hold=setTimeout(()=>{transient="";refresh()},ms);
}
function recognition(){
  const {asus:a,lenovo:l,ollama:o}=stats;
  return [
    a?.device, a?.ram_total_gb&&a.ram_total_gb+" GB RAM",
    connected?"Desktop connected":"Desktop pending",
    l?.online==null?"Core pending":l.online?"Core connected":"Core offline",
    l?.memory==null?"":l.memory?"Memory ready":"Memory unavailable",
    o?.name&&o.name+(o.available?" installed":o.online?" missing":" unavailable")
  ].filter(Boolean).join(" · ");
}
const boot=genesis(eye,refresh,recognition);
function appearance(){
  const color=colors[prefs.theme]||prefs.customAccent;
  document.documentElement.style.setProperty("--accent",color);
  const [r,g,b]=color.slice(1).match(/../g).map(n=>parseInt(n,16));
  document.documentElement.style.setProperty("--on-accent",r*.3+g*.59+b*.11>145?"#0e1012":"#fff");
  document.body.classList.toggle("reduced",reduced());
  $("console-clock").hidden=prefs.core!=="console";
  $("eye").hidden=prefs.core==="console";
  $("replay").disabled=reduced();
  eye.configure({...prefs,color,reduced:reduced()});
  if(reduced())boot.finish();
}
for(const id of ["theme","core","perf","motion","glow","reduce","intro","brain"]){
  const input=$(id),check=input.type==="checkbox";
  if(check)input.checked=prefs[id];else input.value=prefs[id];
  input.oninput=()=>{
    prefs[id]=check?input.checked:input.type==="range"?Number(input.value):input.value;
    appearance();save();
  };
}
$("color").value=prefs.customAccent;
$("color").onchange=()=>{
  prefs.customAccent=$("color").value;
  $("theme").value=prefs.theme="custom";appearance();save();
};
osMotion.onchange=appearance;
$("settings-btn").onclick=()=>$("settings").showModal();
$("close").onclick=()=>$("settings").close();
$("exit").onclick=()=>{
  if(confirm("Stop Tycho and its microphone until you reopen it or sign in again?")){
    send("exit",{confirmed:true});
  }
};
$("replay").onclick=()=>{$("settings").close();boot.play()};
$("export").onclick=async()=>{
  try{await navigator.clipboard.writeText(JSON.stringify({prefs,keys},null,2));$("export").textContent="Copied"}
  catch{$("export").textContent="Copy failed"}
  setTimeout(()=>$("export").textContent="Copy preset",1800);
};
const fullDisplay=matchMedia("(display-mode: fullscreen)");
function syncFullscreen(){
  const full=!!document.fullscreenElement||fullDisplay.matches;
  $("fullscreen").setAttribute("aria-pressed",full);
  $("fullscreen").title=full?"Exit fullscreen (F11)":"Enter fullscreen";
}
$("fullscreen").disabled=!document.fullscreenEnabled;
$("fullscreen").onclick=async()=>{
  try{
    if(document.fullscreenElement)await document.exitFullscreen();
    else if(fullDisplay.matches)send("exit_fullscreen");
    else await document.documentElement.requestFullscreen();
  }
  catch{notify("Fullscreen unavailable in this window",true)}
};
document.onfullscreenchange=syncFullscreen;
fullDisplay.onchange=syncFullscreen;
syncFullscreen();

function send(type,payload={}){
  if(ws?.readyState!==WebSocket.OPEN){notify("Waiting for desktop connection",true);return false}
  ws.send(JSON.stringify({type,...payload}));return true;
}
const panelMessage=panels(send,notify);
const buttons=[...document.querySelectorAll("[data-mode]")];
function resetMode(){
  waiting=false;clearTimeout(modeTimer);
  buttons.forEach(b=>b.removeAttribute("aria-busy"));
}
function selectMode(i,initial=false){
  if(waiting||!send("set_mode",{mode:modes[i],initial}))return;
  waiting=true;buttons[i].setAttribute("aria-busy","true");
  modeTimer=setTimeout(()=>{resetMode();notify("Workspace change timed out",true)},3500);
}
function confirmMode(mode){
  resetMode();
  const i=modes.indexOf(mode);
  if(i<0)return;
  document.body.dataset.view=prefs.view=mode;
  $("indicator").style.transform=`translateX(${i*100}%)`;
  $("indicator").style.opacity=1;
  buttons.forEach((b,n)=>b.setAttribute("aria-pressed",i===n));
  reflow(mode);save();
}
buttons.forEach((b,i)=>{
  b.onclick=()=>selectMode(i);
  b.onkeydown=e=>{
    const next={ArrowLeft:(i+3)%4,ArrowRight:(i+1)%4,Home:0,End:3}[e.key];
    if(next!==undefined){e.preventDefault();buttons[next].focus();selectMode(next)}
  };
});
function command(text){
  text=text.trim();
  if(!text||!send("command",{text,brain:prefs.brain,request_id:crypto.randomUUID()}))return;
  log("You",/password|passcode|api key|bot token|otp|\d{6,14}:[\w-]{30,}|gh[pousr]_|sk-[\w-]{24,}/i.test(text)?"Protected input":text);processing=true;signal("");
  return true;
}
$("console").onsubmit=e=>{e.preventDefault();if(command($("prompt").value))$("prompt").value=""};
$("speak-btn").onclick=()=>send("listen_once",{brain:prefs.brain});
$("privacy").onclick=()=>send("privacy",{enabled:!state.privacy});
$("abort").onclick=()=>send("abort");
$("vision-btn").onclick=()=>{if(send("screen_vision")){processing=true;refresh()}};
$("voice-btn").onclick=()=>send("toggle_voice");
$("cam-btn").onclick=()=>send("toggle_camera");
function showReview(request){
  const box=$("review");
  if(!request){box.close();return}
  $("tool").textContent=request.tool.replaceAll("_"," ");
  $("args").textContent=JSON.stringify(request.args,null,2);
  function decide(allow){send("decision",{id:request.id,allow});box.close()}
  $("allow").onclick=()=>decide(true);$("deny").onclick=()=>decide(false);
  box.oncancel=()=>{decide(false);send("abort")};
  if(!box.open)box.showModal();
}

$("save-keys").onclick=()=>send("shortcuts",{command:$("command-key").value,desktop:$("desktop-key").value});
function receive(data){
  if(data.jobs)renderJobs(data.jobs,send);
  if(data.type==="shortcuts")$("key-result").textContent=data.message;
  if(data.bindings){
    [$("command-key").value,$("desktop-key").value]=data.bindings;
    $("key-result").textContent=data.bindings.map((s,i)=>s+" "+(data.registered[i]?"active":"unavailable")).join(" · ");
    document.querySelectorAll("kbd").forEach(k=>{if(k.textContent.includes("Ctrl"))k.textContent=data.bindings[0]});
  }
  if("mic_active" in data)$("speak-btn").classList.toggle("mic-active",data.mic_active);
  if("capture" in data)$("vision-btn").classList.toggle("mic-active",data.capture);
  if(data.type==="state"){
    if("task" in data)state.progress="";
    Object.assign(state,data);
    if("can_exit" in data)$("exit").hidden=!data.can_exit;
    if("listening" in data)listening=data.listening;
    if(data.greeting){boot.finish();notify(data.greeting)}
    if(!connected){
      connected=true;exiting=false;
      $("link").dataset.health="ok";$("link").lastElementChild.textContent=state.dry_run?"Dry run":"Connected";
      log("Desktop connected",state.dry_run?"Dry run · Actions disabled":state.hands_free?"Hands-free · Routine actions run immediately.":"Local controls available.","ok");
      if(!data.mode)selectMode(modes.indexOf(prefs.view),true);
    }
    if("pending" in data)showReview(data.pending);
    if(data.mode)confirmMode(data.mode);
    if(data.error)notify(data.error,true);
    if(data.privacy){listening=processing=recognizing=false;eye.gaze(null)}
    refresh();
  }else if(data.type==="telemetry"){
    for(const field of ["asus","lenovo","ollama"]){
      if(!(field in data))continue;
      const s=data[field],prev=stats[field];
      if(field==="asus"){
        eye.gaze(state.privacy?null:s.gaze);
        for(const resource of s.pressure||[]){
          if(!prev?.pressure?.includes(resource)){
            const warning=`${resource.toUpperCase()} usage reached ${s[resource+"_percent"]}%`;
            log("Resources",warning,"error");
            notify(warning,true);
          }
        }
        if(!prev&&s.device)log("System recognized",[s.device,s.os].join(" · "));
      }else if(s.online!=null && (s.online!==prev?.online||s.available!==prev?.available)){
        if(field==="ollama")log("Ollama",s.online?s.name+(s.available?" installed":" missing"):"Service unreachable.",s.available?"ok":"error");
        else log("Lenovo Core",s.online?"Connected to remote services.":"Offline · Local commands available.",s.online?"ok":"error");
      }
      stats[field]=s;
    }
    instruments(data);
  }else if(data.type==="exiting"){
    exiting=true;
    $("settings").close();$("review").close();
    window.close();
  }else if(data.type==="wake"){
    state.greeting=data.greeting;
    if(data.greeting)notify(data.greeting);
    boot.finish();signal("wake",320);
  }else if(data.type==="listening"){
    state.greeting=null;state.follow_up=!!data.follow_up;
    listening=data.active;recognizing=false;refresh();
  }else if(data.type==="transcribing"){
    listening=false;recognizing=true;refresh();
  }else if(data.type==="transcript"){
    processing=true;recognizing=false;log("Voice input",data.text);refresh();
  }else if(data.type==="review")showReview(data.pending);
  else if(data.type==="reply"||data.type==="error"){
    if(data.status==="executing" && data.text!=="On it.")state.progress=data.text;
    processing=recognizing=false;
    const error=data.type==="error"||data.status==="error"||data.brain_used==="offline";
    const name=({agent:"Desktop agent",vision:"Vision",voice:"Voice",reflex:"Local control",core:"Tycho"})[data.source]||"Desktop";
    log(name,data.text,error?"error":data.status==="completed"?"ok":"agent");
    if(error||$("activity").inert||$("stream").hidden)notify(data.text,error);
    if(data.status==="stopped")listening=false;
    signal(error?"error":data.status==="completed"?"completed":"",error?3600:1550);
  }else panelMessage(data);
}

function connect(){
  ws=new WebSocket(`${location.protocol==="https:"?"wss":"ws"}://${location.host}/ws?live=1`);
  ws.onopen=()=>{retry=500};
  ws.onmessage=e=>receive(JSON.parse(e.data));
  ws.onclose=()=>{
    connected=processing=listening=recognizing=false;
    resetMode();showReview(null);eye.gaze(null);
    $("link").dataset.health="down";$("link").lastElementChild.textContent="Offline";
    if(stats.asus)log("Desktop disconnected","Reconnecting…","error");
    for(const field of ["asus","lenovo","ollama"])delete stats[field];
    instruments({asus:null,lenovo:null,ollama:null});
    refresh();setTimeout(connect,exiting?5000:retry);retry=Math.min(10000,retry*1.8);
  };
}
function renderKeys(){
  const wrap=$("keys");wrap.replaceChildren();
  keys.forEach((key,i)=>{
    const cell=el("div"),btn=el("button");
    btn.dataset.live="";btn.disabled=!connected;
    btn.append(icon(key.glyph),el("span","",key.label));
    btn.title=key.cmd;btn.onclick=()=>command(key.cmd);cell.append(btn);
    if(!$("key-edit").hidden){
      const remove=el("button","remove");remove.append(icon("x"));
      remove.setAttribute("aria-label","Remove "+key.label);
      remove.onclick=()=>{keys.splice(i,1);save();renderKeys()};cell.append(remove);
    }
    wrap.append(cell);
  });
}
$("add").onclick=()=>{
  const form=$("key-edit");form.hidden=!form.hidden;
  $("add").replaceChildren(icon(form.hidden?"plus":"x"));
  if(!form.hidden)$("label").focus();
  renderKeys();
};
$("key-edit").onsubmit=e=>{
  e.preventDefault();
  if(!$("label").value.trim()||!$("command").value.trim())return;
  keys.push({label:$("label").value.trim(),cmd:$("command").value.trim()});
  e.target.reset();save();$("add").click();
};
let total=25*60,remaining=total,end=0;
function tick(){
  $("console-clock").textContent=new Date().toLocaleTimeString("en-GB");
  if(end){
    remaining=Math.max(0,Math.ceil((end-Date.now())/1000));
    if(!remaining){
      end=0;notify("Focus session complete");log("Focus","Session complete","ok");
      signal("completed");
      try{
        const ctx=new AudioContext(),o=ctx.createOscillator(),g=ctx.createGain();
        o.connect(g);g.connect(ctx.destination);g.gain.value=.04;
        o.frequency.value=740;o.start();o.stop(ctx.currentTime+.16);o.onended=()=>ctx.close();
      }catch{}
    }
  }
  const time=[Math.floor(remaining/60),remaining%60].map(n=>String(n).padStart(2,"0")).join(":");
  if($("time").value!==time)$("time").value=time;
  const action=end?"Pause":remaining===total?"Start":remaining?"Resume":"Restart";
  if($("start").textContent!==action)$("start").textContent=action;
}
$("start").onclick=()=>{if(!remaining)remaining=total;end=end?0:Date.now()+remaining*1000;tick()};
$("reset").onclick=()=>{end=0;remaining=total;tick()};
const presets=document.querySelectorAll("[data-min]");
presets.forEach(btn=>btn.onclick=()=>{
  total=Number(btn.dataset.min)*60;
  presets.forEach(other=>other.setAttribute("aria-pressed",btn===other));$("reset").click();
});
presets[1].click();setInterval(tick,500);
window.addEventListener("keydown",e=>{
  if(e.repeat||document.querySelector("dialog[open]"))return;
  if(e.key==="Escape")$("abort").click();
  if(e.ctrlKey&&!e.shiftKey&&e.code==="Space"){e.preventDefault();if(!state.hotkey)$("speak-btn").click()}
  if(e.altKey&&/^[1-4]$/.test(e.key)){e.preventDefault();selectMode(Number(e.key)-1)}
});
renderKeys();appearance();instruments({asus:null,lenovo:null,ollama:null});refresh();
connect();
if(prefs.intro&&!reduced()&&!location.search.includes("wake=1")&&!sessionStorage.getItem("tycho_genesis_booted")){
  sessionStorage.setItem("tycho_genesis_booted","1");boot.play();
}
