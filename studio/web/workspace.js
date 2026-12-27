'use strict';
(() => {
 const root = document.documentElement;
 const viewKey = 'vs_m6_mode';
 const advanced = () => root.dataset.mode === 'advanced';
 function switchMode(mode) {
  root.dataset.mode = mode;
  localStorage.setItem(viewKey, mode);
  document.querySelectorAll('[data-mode-choice]').forEach(button => {
   button.setAttribute('aria-pressed', String(mode === button.dataset.modeChoice));
  });
  document.querySelectorAll('[data-guided-label]').forEach(el => {
   el.textContent = advanced() ? el.dataset.technicalLabel : el.dataset.guidedLabel;
  });
 }
 const main = document.querySelector('#app');
 if (!main) {
  const nav = document.createElement('nav');
  nav.className = 'tool-nav';
  nav.setAttribute('aria-label', 'Studio workspace');
  nav.innerHTML = '<a href="/#home">VibraSense</a><a href="/web/hub.html">Calibration</a>' +
    '<a href="/#test">Test fluid</a><a href="/#results">Results</a>' +
    '<a href="/web/twin.html">Digital twin</a><a href="/#scientist">AI scientist</a><div id="view-mode"></div>';
  document.body.prepend(nav);
  nav.querySelectorAll('a').forEach(a => {
   if (a.pathname === location.pathname) a.setAttribute('aria-current', 'page');
  });
 }
 const modes = document.getElementById('view-mode');
 modes.setAttribute('role','group');
 modes.setAttribute('aria-label','Workspace detail');
 for (const mode of ['guided','advanced']) {
  const control = document.createElement('button');
  control.type = 'button';
  control.dataset.modeChoice = mode;
  control.textContent = mode === 'guided' ? 'Guided' : 'Advanced';
  control.onclick = () => switchMode(mode);
  modes.append(control);
 }
 switchMode(localStorage.getItem(viewKey) === 'advanced' ? 'advanced' : 'guided');
 const menu = document.getElementById('mobile-menu');
 function setMenu(open) {
  root.classList.toggle('nav-open',open);
  menu?.setAttribute('aria-expanded', String(open));
 }
 if (menu) {
  menu.onclick = () => {
   const open = !root.classList.contains('nav-open');
   setMenu(open);
   if (open) document.querySelector('#main-nav .nav-link.active')?.focus();
  };
  document.addEventListener('click', e => {
   if (!menu.contains(e.target)&&!e.target.closest('#main-nav summary')) setMenu(false);
  });
  document.addEventListener('keydown', e => {
   if (e.key === 'Escape' && root.classList.contains('nav-open')) {
    setMenu(false);
    menu.focus();
   }
  });
  document.querySelectorAll('#main-nav .nav-link').forEach(link => {
   link.setAttribute('aria-label',link.lastElementChild.textContent);
  });
 }

 // The guide follows the digital twin convention. Positive displacement points down.
 function drawGuide(canvas) {
  const g = canvas.getContext('2d');
  const phase = canvas.dataset.phase;
  const stroke = Number(canvas.dataset.stroke);
  const dark = phase === 'overview';
  const ink = dark ? '#d7edf1' : '#244454';
  const accent = dark ? '#77ead7' : '#087064';
  const offset = phase === 'negative' ? -1 : ['stretch','release'].includes(phase) ? 1 : 0;
  const zero = 147, step = 39, y = zero + offset * step;
  g.setTransform(2,0,0,2,0,0);
  g.lineCap = 'round';
  function line(points,color,width=1) {
   g.strokeStyle = color;
   g.lineWidth = width;
   g.beginPath();
   for (const [x,y] of points) g.lineTo(x,y);
   g.stroke();
  }
  function label(x,y,value,color=ink) {
   g.font = '600 12px Segoe UI, sans-serif';
   g.fillStyle = color;
   g.fillText(value,x,y);
  }
  function fill(x,y,w,h,color) {
   g.fillStyle=color;
   g.fillRect(x,y,w,h);
  }
  const glass = g.createLinearGradient(111,0,263,0);
  glass.addColorStop(0,'#329fa84d');
  glass.addColorStop(.45,'#9be0e132');
  glass.addColorStop(1,'#228e9755');
  fill(112,80,150,148,glass);
  line([[112,65],[112,228],[262,228],[262,65]],ink,2);
  line([[112,80],[262,80]],'#39b4ae',2);
  line([[143,12],[231,12]],ink,6);
  const spring = [[187,14],[187,25]];
  for (let i=0;i<18;i++) spring.push([187+(i%2?10:-10),26+(y-69)*i/17]);
  spring.push([187,y-38],[187,y-15]);
  line(spring,dark?'#edc18a':'#a66d28',2.5);
  label(45,39,'Spring');
  line([[93,35],[164,35]],ink);
  const levels = [[-1,'−A'],[0,'Zero'],[1,'+A']];
  line([[95,91],[95,206]],ink,1.5);
  for (let n=-6;n<=6;n++) {
   const mark=zero+step*n/4;
   line([[n%4?90:83,mark],[96,mark]],ink);
  }
  for (const [n,title] of levels) {
   const mark=zero+n*step;
   const selected=n===offset;
   const text = stroke && n ? (n>0?'+':'−')+stroke+' mm' : title;
   label(24,mark+4,text,selected?accent:ink);
   g.setLineDash([4,4]);
   line([[100,mark],[257,mark]],selected?accent:'#79a6ae',selected?2:1);
   g.setLineDash([]);
  }
  const ball = g.createRadialGradient(181,y-7,2,187,y,20);
  ball.addColorStop(0,'#f8fcff');
  ball.addColorStop(.5,'#9eb6c0');
  ball.addColorStop(1,'#3c5c72');
  g.fillStyle=ball;
  g.beginPath();g.arc(187,y,20,0,2*Math.PI);g.fill();
  fill(177,y-4,20,8,'#d66b2b');
  line([[200,y],[215,y],[222,y+8]],'#ce742d',1.5);
  label(213,y+22,'Magnet',dark?'#ffcf97':'#984615');
  if(canvas.dataset.mount==='side'){
   fill(274,zero-13,24,26,'#077969');
   fill(280,zero-6,12,12,'#183945');
   line([[286,zero-14],[286,101],[304,101]],accent,1.5);
   label(277,93,'Sensor');
  }else if(canvas.dataset.mount!=='unknown'){
   const centre=187+Math.min(65,Number(canvas.dataset.offset)||0);
   fill(centre-15,235,30,13,'#077969');
   fill(centre-5,235,10,7,'#183945');
   line([[centre+15,242],[276,242]],accent,1.5);
   label(281,247,'Sensor');
  }
  label(100,247,'Vessel');
  if (phase === 'release') {
   line([[144,187],[144,152]],accent,3);
   line([[137,161],[144,152],[151,161]],accent,3);
  }
 }
 window.workspace = {advanced, drawGuide};
})();
