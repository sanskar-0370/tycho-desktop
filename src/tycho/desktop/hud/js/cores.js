// Optical layers are rasterized once per palette. Only the aperture, gaze and
// calibrated ring transforms change on active frames.
const TAU = Math.PI * 2;
const clamp = x => Math.max(0, Math.min(1, x));
const smooth = x => clamp(x) ** 2 * (3 - 2 * clamp(x));

function generator(seed) {
  return () => ((seed = Math.imul(seed, 1664525) + 1013904223 >>> 0) / 4294967296);
}

function layer(size) {
  const c = document.createElement("canvas");
  c.width = c.height = size;
  return c.getContext("2d");
}

function stroke(c, r, color, width = 1, a = 0, b = TAU) {
  c.beginPath(); c.arc(0, 0, r, a, b);
  c.strokeStyle = color; c.lineWidth = width; c.stroke();
}

function line(c, x, y, X, Y, color, w = 1) {
  c.beginPath(); c.moveTo(x, y); c.lineTo(X, Y);
  c.strokeStyle = color; c.lineWidth = w; c.stroke();
}

function glow(c, x, y, r, color) {
  const fill = c.createRadialGradient(x, y, 0, x, y, r);
  fill.addColorStop(0, color); fill.addColorStop(1, color.slice(0,7)+"00");
  c.fillStyle = fill; c.fillRect(x-r, y-r, 2*r, 2*r);
}

function iris(hex) {
  const size = 600, c = layer(size), pixels = c.createImageData(size,size);
  const rand = generator(82);
  const field = Float32Array.from({length:8192}, () => rand() * 2 - 1);
  function noise(t) {
    const i = Math.floor(t);
    return field[i & 8191] + (field[(i+1)&8191]-field[i&8191]) * smooth(t-i);
  }
  const rgb = hex.slice(1).match(/../g).map(x => parseInt(x,16));
  for (let j=0; j<size; j++) {
    const y = (j+.5)/size*2-1;
    for (let i=0; i<size; i++) {
      const x = (i+.5)/size*2-1, r = Math.sqrt(x*x+y*y);
      if (r>1) continue;
      const theta = Math.atan2(y,x);
      // Bend fine fibers around a vertical lenticular pupil.
      const d = Math.sqrt(x*x*2.8+y*y*.76);
      const a = theta + .055*Math.sin(theta*8+r*4) + .032*Math.sin(theta*23-r*5)*r;
      const wave = noise(a*38 + r*5) + noise(a*74-r*3)*.45 + noise(a*113+r*11)*.2;
      const angle = a + .024*wave;
      const broad = noise(a*17)*.36 + wave*.32;
      const fine = noise(angle*205)*.55 + noise(angle*453+r*3)*.27 + rand()*.16;
      const rim = r + .106*broad + .045*fine;
      const vein = Math.abs(noise(angle*90+noise(r*12)*.36));
      const light = (1-smooth((rim-.47)*2.02)) * (.87 + broad + fine + .25*vein);
      const corona = Math.exp(-Math.abs(d-.48+.08*wave)*5.8) * (.62+fine*.68);
      const edge = Math.exp(-Math.abs(rim-.865)*41)*.35;
      const value = Math.max(.015,light + corona + edge + .07*rand()) * (1-smooth((r-.89)*9));
      const p=(j*size+i)*4;
      for (let k=0;k<3;k++) {
        pixels.data[p+k] = 6 + rgb[k]*Math.pow(value, 2.75-rgb[k]/147)
          + Math.max(0,value-1.23)*85;
      }
      pixels.data[p+3]=255;
    }
  }
  c.putImageData(pixels,0,0);
  c.translate(300,300);
  c.globalCompositeOperation="screen";
  for(let j=0;j<2100;j++){
    const a=rand()*TAU, r=100+rand()*175;
    c.rotate(a);c.globalAlpha=.1+rand()*.53;
    c.beginPath();c.moveTo(r,0);
    c.quadraticCurveTo(r-27,rand()*7-3,r-17-rand()*65,rand()*8-4);
    c.strokeStyle=hex;c.lineWidth=.5+rand();c.stroke();c.rotate(-a);
  }
  return c.canvas;
}

function bezel(color) {
  const c = layer(1440);
  c.scale(2,2);c.translate(360,360);
  const rand=generator(115);
  // Machined inner bezel, perimeter graduations and floating contacts.
  for (const [radius,ink,w] of [
    [336,"#8792a023",1],[316,"#8792a02c",1],[290,color+"48",1],
    [282,"#abb1bd23",1],[260,"#8d929b32",1],[244,color+"47",1],
    [221,"#414247",1],[213,color+"8a",1.3],[208,"#191c21",8],
    [201,"#635443",.8],[196,"#040507",7],[191,color+"84",1]
  ]) stroke(c,radius,ink,w);
  for(let n=0;n<360;n++){
    c.rotate(TAU/360);
    const major=n%10===9,mid=n%5===4;
    line(c,290,0,major?307:mid?301:295,0,major?color+"d0":mid?"#797f88":"#51555b",major?1.9:1);
    if(n%2) line(c,229,0,major?241:235,0,major?color+"bc":"#61646a",1.25);
    if(n%3===0) line(c,204,0,210,0,"#85848469",1.6);
    if(n%15===0) stroke(c,265,"#5c636860",3,.015,.2);
  }
  for(let n=0;n<8;n++){
    c.rotate(Math.PI/4);
    stroke(c,219,color+"8f",2,.055,.27);
    stroke(c,216,"#3f4349",3,.33,.7);
    stroke(c,316,n%2?color+"9e":"#6b6c71",1.6,.12,.52);
    stroke(c,322,color+"5a",1,.2,.33);
    for(const a of [.1,.72]){
      c.rotate(a); c.fillStyle=color; c.fillRect(314,-1.3,3,3); c.rotate(-a);
    }
  }
  for(let n=0;n<4;n++){
    c.rotate(Math.PI/2);
    c.beginPath();c.moveTo(305,0);c.lineTo(316,-5);c.lineTo(316,5);c.closePath();
    c.fillStyle=color;c.fill();
    line(c,321,0,350,0,color+"ae",1.5);
    line(c,337,-4,337,4,color,1);
    stroke(c,286,color,2,-.12,.12);
    for(let i=-2;i<=2;i++) {
      c.rotate(i*.035);
      line(c,251,0,259,0,color+"b0",2.8);
      c.rotate(-i*.035);
    }
  }
  for(let j=0;j<850;j++){
    c.rotate(rand()*TAU);
    c.globalAlpha=rand()*.6;c.fillStyle=rand()>.15?color:"#e6e7ed";
    c.fillRect(218+rand()*120,0,rand()*2,1.1);
  }
  return c.canvas;
}
const profiles = {
  // opening, pupil width, illumination, angular speed
  dormant: [0, .1, .14, 0], idle: [1, .95, 1, .045],
  wake: [1, 1.52, 1.34, .5], listening: [1, 1.42, 1.14, .27],
  processing: [.85, .72, .95, .68], speaking: [1, 1.08, 1.2, .17],
  executing: [.92, .51, 1.12, .91], completed: [1, 1.25, 1.23, .09],
  error: [.68, .78, .9, -.13], privacy: [0, 0, .43, 0], offline: [.15, .4, .32, 0]
};
const signals={error:"#ff675b",completed:"#65e5b4",privacy:"#acb0be",offline:"#808998"};

export function createEye(canvas) {
  const c=canvas.getContext("2d");
  let prefs, color, fibers, dial, activity="dormant", last=0, frame=0, angle=0;
  let aperture=0, pupil=1, level=0, assembly=1, opening=1;
  let gx=0,gy=0, dx=0,dy=0, gaze=false, dirty=true;
  const rand=generator(210);
  const dust=Array.from({length:180},()=>[rand()*TAU,210+rand()*365,rand(),rand()]);
  const orb=Array.from({length:920},()=>[rand()*TAU,rand()*2-1]);
  function drawIris(t) {
    c.save();
    c.beginPath();c.arc(0,0,190,0,TAU);c.clip();
    c.fillStyle="#08090a";c.fillRect(-193,-193,386,386);
    const h=aperture*204;
    c.beginPath();c.moveTo(-238,0);
    c.bezierCurveTo(-113,-h*1.32,113,-h*1.32,238,0);
    c.bezierCurveTo(113,h*1.32,-113,h*1.32,-238,0);
    c.closePath();c.strokeStyle=color;c.lineWidth=2;c.stroke();c.clip();
    c.translate(dx,dy);
    c.drawImage(fibers,-198,-198,396,396);
    const slit=pupil*49;
    c.beginPath();c.moveTo(0,-165);
    c.quadraticCurveTo(slit,0,0,165);c.quadraticCurveTo(-slit,0,0,-165);
    c.closePath();
    c.shadowBlur=18;c.shadowColor="#160a02";c.lineWidth=9;c.strokeStyle="#34140588";c.stroke();
    c.shadowBlur=5;c.shadowColor=color;c.strokeStyle="#fff2ba";c.lineWidth=1.6;c.stroke();
    c.fillStyle="#030406";c.fill();c.shadowBlur=0;
    // A curved reflection on the cornea stays independent of the moving pupil.
    c.translate(-dx,-dy);
    const glass=c.createRadialGradient(0,0,64,0,0,193);
    glass.addColorStop(0,"#00000000");glass.addColorStop(.72,"#06080a28");
    glass.addColorStop(.94,"#020304b7");glass.addColorStop(1,"#080a0bee");
    c.fillStyle=glass;c.fillRect(-200,-200,400,400);
    glow(c,-81,-110,99,"#e5f3ff38");
    stroke(c,163,"#ffeacf51",2,3.77,4.67);
    stroke(c,166,"#ffefe3a4",3,3.94,4.21);
    stroke(c,172,color+"64",1,.64,1.3);
    c.rotate(-.53);
    c.fillStyle="#ffffffb0";c.beginPath();c.ellipse(-15,-136,14,3,0,0,TAU);c.fill();
    c.fillStyle="#ffffffe0";c.fillRect(4,-139,5,3);
    c.restore();
  }

  function drawCore(t) {
    c.save();
    c.globalAlpha=clamp(level);
    glow(c,0,0,372,color+"1e");
    if(prefs.core==="orb"){
      for(const [a,z] of orb) {
        const r=Math.sqrt(1-z*z), b=a+angle*3;
        c.globalAlpha=clamp(level*(.57+.42*r*Math.cos(b)));
        c.fillStyle=color;c.fillRect(194*r*Math.sin(b),194*z,2.8,2.8);
      }
    } else if(prefs.core==="minimal"){
      stroke(c,154,color,1);stroke(c,147,color+"60",5);
      stroke(c,161,color,3,angle,angle+.62);
    } else if(prefs.core==="optic"){
      c.translate(dx,dy);
      stroke(c,89,color+"55",42);stroke(c,69,color,6);
      for(let i=0;i<18;i++) {
        c.rotate(TAU/18);line(c,94,0,168,40,color+"75",1.3);
        line(c,94,0,168,-40,color+"75",1.3);
      }
    } else if(prefs.core!=="console") drawIris(t);
    c.restore();
  }

  function drawRings(t) {
    c.save();
    c.globalAlpha=clamp(assembly*level);
    c.scale(.7+.3*assembly,.7+.3*assembly);
    if(prefs.core!=="minimal") c.drawImage(dial,-360,-360,720,720);
    c.rotate(angle);
    for(let i=0;i<3;i++){
      c.rotate(TAU/3);
      stroke(c,274,color+"51",4,.21,1.18);
      stroke(c,274,color,2,.23,.48);
      glow(c,266,65,21,color+"79");
      stroke(c,274,"#fff6d7",3,.23,.25);
      stroke(c,248,color+"91",1.5,.68,1.6);
    }
    c.rotate(-angle*1.7);
    for(let i=0;i<6;i++){
      c.rotate(TAU/6);
      stroke(c,332,color+"66",1.5,.03,.36);
      stroke(c,330,color+"cf",2.8,.03,.095);
    }
    c.restore();
  }

  function render(now){
    frame=0;
    if(document.hidden || !prefs) return;
    const motion=prefs.reduced ? 0 : prefs.motion;
    const idle=activity==="idle";
    const fps=prefs.perf==="eco"?(idle?6:12):prefs.perf==="cinematic"?(idle?30:60):(idle?15:30);
    if(!dirty && now-last<1000/fps-1) { request(); return; }
    const dt=Math.min(.08, (now-last)/1000);
    last=now;
    if(dirty){
      const ratio=Math.min(devicePixelRatio, prefs.perf==="eco"?1:2);
      const w=Math.round(canvas.clientWidth*ratio), h=Math.round(canvas.clientHeight*ratio);
      if(!w || !h) return;
      if(canvas.width!==w || canvas.height!==h){canvas.width=w;canvas.height=h}
      dirty=false;
    }
    const [open,width,light,speed]=profiles[activity];
    const ease=motion?1-Math.exp(-dt*10):1;
    const t=now*.001*motion;
    angle+=dt*speed*motion;
    const oscillation = motion && speed
      ? (activity==="speaking" ? .13*Math.sin(t*15) : .034*Math.sin(t*1.7)) : 0;
    aperture+=(open*opening-aperture)*ease;
    level+=(light-level)*ease;
    pupil+=(width+oscillation-pupil)*ease;
    dx+=((motion?gx:0)-dx)*ease;dy+=((motion?gy:0)-dy)*ease;
    const w=canvas.width,h=canvas.height,s=Math.min(w,h)/740;
    c.setTransform(s,0,0,s,w/2,h/2);c.clearRect(-w/s,-h/s,2*w/s,2*h/s);
    if(prefs.core==="console") return;
    c.globalAlpha=clamp(prefs.glow*level);
    glow(c,0,0,462,color+"21");
    if(prefs.perf!=="eco" && prefs.core!=="minimal"){
      for(const [a,r,v,b] of dust){
        const u=a+angle*v*.31;
        c.globalAlpha=clamp(v*assembly*level*.85);
        c.fillStyle=color;c.fillRect(Math.cos(u)*r*1.23,Math.sin(u)*r,1+b*1.7,1+b*1.7);
      }
    }
    c.globalAlpha=1;
    drawCore(t);
    drawRings(t);
    c.save();c.globalAlpha=clamp(level*assembly);
    for(let i=0;i<2;i++){
      c.rotate(Math.PI);
      line(c,352,0,740,0,"#929aa634");
      for(let j=0;j<6;j++)line(c,373+j*8,-3,373+j*8,3,color+"80");
      c.save();c.scale(1,.065);c.globalAlpha*=clamp(prefs.glow);
      glow(c,251,0,198,color+"80");c.restore();
    }
    c.restore();
    if(motion && (speed || Math.abs(open*opening-aperture)>.005 || Math.abs(light-level)>.005))request();
  }
  function request(){if(!frame&&!document.hidden)frame=requestAnimationFrame(render)}
  function refresh(){dirty=true;request()}
  new ResizeObserver(refresh).observe(canvas);
  document.addEventListener("visibilitychange",refresh);
  canvas.addEventListener("pointermove",e=>{
    if(gaze)return;
    gx=(e.offsetX/canvas.clientWidth-.5)*19;gy=(e.offsetY/canvas.clientHeight-.5)*14;
  });
  canvas.onpointerleave=()=>{if(!gaze)gx=gy=0};
  return {
    configure(options){
      prefs=options;
      if(color!==prefs.color){
        color=prefs.color;fibers=iris(color);dial=bezel(color);
      }
      refresh();
    },
    state(next){
      activity=next;
      document.body.dataset.state=next;
      canvas.style.filter=signals[next] ? ({
        error:"hue-rotate(-30deg) saturate(1.6)",completed:"hue-rotate(100deg)",
        privacy:"grayscale(1)",offline:"grayscale(1)"
      })[next]:"";
      request();
    },
    gaze(data){
      gaze=!!data?.face_detected;
      gx=gaze?data.yaw*14:0;gy=gaze?data.pitch*10:0;
    },
    start(p){
      opening=smooth((p-.1)/.23);
      assembly=smooth((p-.3)/.26);
      request();
    }
  };
}
