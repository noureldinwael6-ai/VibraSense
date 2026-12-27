'use strict';
// All primitives are built in apparatus millimetres and projected by a CPU camera.
function apparatus(canvas, config, frame, camera, magnetic, columns=[]) {
 // Use the solved nominal sensor pose. Keep the fixed reference and the
 // independently sampled jitter/conversion clocks separate from playback.
 const read=name=>frame[columns.indexOf(name)]??0;
 const dx=read('lateral_x_mm'),dy=read('lateral_y_mm');
 const degrees=read('orientation_angle_deg');
 const direction=[...magnetic.moment_direction_world];
 if(degrees){
  const axis='XYZ'.indexOf(config.magnetic.orientation_axis);
  const a=(axis+1)%3,b=(axis+2)%3,v=degrees*Math.PI/180;
  const u=direction[a],w=direction[b];
  direction[a]=u*Math.cos(v)-w*Math.sin(v);
  direction[b]=u*Math.sin(v)+w*Math.cos(v);
 }
 const ctx=canvas.getContext('2d'), W=canvas.width,H=canvas.height;
 const c=config, r=c.radius_mm,R=c.vessel_mm/2, top=-c.depth_mm,bottom=top+c.fill_mm;
 const anchor=top-Math.max(24,c.rod_mm), x=frame[1];
 const angle=camera.mode==='3d'?camera.azimuth:0;
 const elevation=camera.mode==='3d'?camera.elevation:0;
 const under=c.sensor_mount==='bottom',base=bottom+(c.bottom_mm||0);
 const sensorY=-c.sensor_z_mm,s=c.sensor_mm;
 const high=Math.min(anchor,sensorY-5),low=Math.max(base,sensorY+7);
 const mid=(high+low)/2,extent=Math.max(low-high+R,s+10);
 const scale=Math.min(190/Math.max(R+14,s+9),
   (H-48)/((low-high)*Math.cos(elevation)+2*Math.max(R,s+9)*Math.abs(Math.sin(elevation))+10))*camera.zoom;
 function project(p) {
  const [px,y,pz]=p;
  const u=px*Math.cos(angle)-pz*Math.sin(angle), depth=px*Math.sin(angle)+pz*Math.cos(angle);
  const v=(y-mid)*Math.cos(elevation)-depth*Math.sin(elevation);
  const z=(y-mid)*Math.sin(elevation)+depth*Math.cos(elevation);
  const perspective=camera.mode==='3d'?1/(1+z/(6*extent)):1;
  return [W*.5+u*scale*perspective,H*.49+v*scale*perspective,perspective];
 }
 function path(points,color,width=1,fill=null){
  ctx.beginPath(); points.map(project).forEach(([u,v],i)=>i?ctx.lineTo(u,v):ctx.moveTo(u,v));
  if(fill){ctx.fillStyle=fill;ctx.fill()}
  ctx.strokeStyle=color;ctx.lineWidth=width;ctx.stroke();
 }
 function ring(y,color,fill=null){
  path(Array.from({length:65},(_,i)=>[R*Math.cos(i*Math.PI/32),y,R*Math.sin(i*Math.PI/32)]),color,2,fill);
 }
 function caption(u,v,text,color='#294853',bold=false){
  ctx.fillStyle=color;ctx.font=(bold?'600 ':'')+'14px system-ui';ctx.fillText(text,u,v);
 }
 function arrow(side,start,force,color){
  if(Math.abs(force)<1e-8)return;
  side+=dx;
  const length=Math.sign(force)*(6+Math.min(19,48*Math.abs(force)));
  const end=start+length,head=end-Math.sign(length)*4;
  path([[side,start,dy],[side,end,dy]],color,2);
  path([[side-2,head,dy],[side,end,dy],[side+2,head,dy]],color,2);

 }
 ctx.clearRect(0,0,W,H);ctx.fillStyle='#f6f9fa';ctx.fillRect(0,0,W,H);
 if(camera.mode==='2d'){
  if(under)path([[-R,bottom,0],[R,bottom,0],[R,base,0],[-R,base,0],[-R,bottom,0]],'#63858d',1,'#abc5cb');
  path([[-R,top,0],[R,top,0],[R,bottom,0],[-R,bottom,0],[-R,top,0]],'#63858d',2,'#d6edf0');
 } else {
  if(under)ring(base,'#63858d','#abc5cb');
  ring(bottom,'#789aa3','#d5ebee');
  ring(top,'#508890','#b2dee2aa');
  for(let i=0;i<8;i++){
   const u=R*Math.cos(i*Math.PI/4),z=R*Math.sin(i*Math.PI/4);
   path([[u,top,z],[u,bottom,z]],'#7eabb59f');
  }
 }

 path([[-10,anchor,0],[10,anchor,0]],'#143e50',4);
 const springEnd=Math.min(x-r-10,anchor+Math.max(12,(x-r-anchor)*.68));
 const spring=Array.from({length:61},(_,i)=>{
  const u=i/60,a=12*Math.PI*u;
  return [dx*u+(i===0||i===60?0:4*Math.cos(a)),anchor+(springEnd-anchor)*u,
          dy*u+(camera.mode==='3d'&&i!==0&&i!==60?4*Math.sin(a):0)];
 });
 path(spring,'#174b59',2);path([[dx,springEnd,dy],[dx,x-r*.7,dy]],'#66808a',3);
 const [u,v,p]=project([dx,x,dy]),radius=r*scale*p;
 const shade=ctx.createRadialGradient(u-radius*.25,v-radius*.3,0,u,v,radius);
 shade.addColorStop(0,'#9ab3bc');shade.addColorStop(1,'#284d61');
 ctx.beginPath();ctx.arc(u,v,radius,0,Math.PI*2);ctx.fillStyle=shade;ctx.fill();
 const magnetY=x+c.magnet_offset_mm,m=c.magnet_radius_mm;
 if(m>0){
  // The drawing uses (world X, down, world Y).
  const [a,b,z]=direction;
  const pole=sign=>[dx+sign*m*a,magnetY-sign*m*z,dy+sign*m*b];
  path([pole(-1),pole(1)],'#de8c4c',Math.max(3,2*m*scale));
  path([[dx,magnetY,dy],pole(1)],'#ac4223',Math.max(3,2*m*scale));
 }
 // The marked point, rather than a board edge, is the active sensing element.
 const [sx,sy]=project([s,sensorY,0]);
 const [mx,my]=project([dx,magnetY,dy]);
 ctx.setLineDash([4,4]);path([[dx,magnetY,dy],[s,sensorY,0]],'#0c796d',1.4);ctx.setLineDash([]);
 ctx.fillStyle='#06554b';
 if(under)ctx.fillRect(sx-11,sy,22,6);else ctx.fillRect(sx,sy-11,6,22);
 ctx.beginPath();ctx.arc(sx,sy,3,0,Math.PI*2);ctx.fillStyle='#0d9b83';ctx.fill();
 if(c.magnetic.sensor_roll_deg||c.magnetic.sensor_pitch_deg){
  const [a,b,z]=magnetic.world_to_sensor[2];
  const length=15/scale;
  const end=[s+length*a,sensorY-length*z,length*b];
  path([[s,sensorY,0],end],'#06554b',1.5);
  const [tx,ty]=project(end);
  caption(tx+5,ty+4,'+Z','#06554b',true);
 }
 canvas.dataset.mount=c.sensor_mount;
 canvas.dataset.lateral=JSON.stringify([dx,dy]);
 canvas.dataset.moment=JSON.stringify(direction);
 canvas.dataset.distance=Math.hypot(s-dx,dy,c.axial_mm-x);
 canvas.dataset.sensor=JSON.stringify([sx,sy]);
 canvas.dataset.magnet=JSON.stringify([mx,my]);
 canvas.dataset.base=JSON.stringify(project([0,base,0]).slice(0,2));

 const ruler=-R-10;
 path([[ruler,-c.up_limit_mm,0],[ruler,c.down_limit_mm,0]],'#345662',2);
 const marks=[[-c.up_limit_mm,'Top limit'],[-c.stroke_mm,'− hold'],[0,'Zero'],[c.stroke_mm,'+ hold'],[c.down_limit_mm,'Bottom limit']];
 for(const [i,[y,name]] of marks.entries()){
  path([[ruler-3,y,0],[ruler+4,y,0]],'#345662',1.5);
  const [u,v]=project([ruler-3,y,0]),row=133+31*i;
  ctx.beginPath();ctx.moveTo(153,row-4);ctx.lineTo(180,row-4);ctx.lineTo(u,v);
  ctx.strokeStyle='#678895aa';ctx.lineWidth=1;ctx.stroke();
  caption(19,row,name);caption(105,row,y.toFixed(1));
 }
 arrow(r+3,x,frame[9],'#b24822');
 arrow(-r-5,x,frame[10],'#156e92');
 arrow(r+17,x,frame[6],'#066959');
 caption(19,93,'Travel (mm)','#163340',true);
 caption(624,66,'Centre depth','#163340',true);
 caption(624,89,(c.depth_mm+x).toFixed(2)+' mm');
 caption(624,119,under?'Bottom sensor':'Side sensor','#06554b',true);
 caption(624,141,'Offset '+s+' mm');
 caption(624,163,'Distance '+Number(canvas.dataset.distance).toFixed(2)+' mm');
 caption(624,198,'Forces (N)','#163340',true);
 caption(624,224,'Weight  '+frame[9].toPrecision(3),'#b24822');
 caption(624,248,'Buoyancy  '+frame[10].toPrecision(3),'#156e92');
 caption(624,272,'Drag  '+frame[6].toPrecision(3),'#066959');
 caption(624,298,'Positive down');
 if(c.magnet_radius_mm>0)caption(624,337,'Magnet in orange','#a34828');
 if(magnetic.lateral)caption(19,330,'Lateral X / Y (mm)','#163340',true);
 if(magnetic.lateral)caption(19,351,dx.toFixed(2)+' / '+dy.toFixed(2));
 if(magnetic.orientation)caption(624,361,config.magnetic.orientation_axis+' turn '+degrees.toFixed(1)+'°');
 canvas.dataset.time=frame[0];canvas.dataset.x=frame[1];
}

function responsePlot(canvas, traces, cursor, xLabel, xBounds=null, logarithmic=false, replayAxis=false){
 const ctx=canvas.getContext('2d'),W=canvas.width,H=canvas.height,left=65,right=W-(replayAxis?70:19),top=18,bottom=H-42;
 ctx.clearRect(0,0,W,H);ctx.fillStyle='#f6f9fa';ctx.fillRect(0,0,W,H);
 const primary=replayAxis?traces.slice(0,3):traces;
 const pairs=primary.flatMap(t=>t.points.filter(p=>p[0]!=null&&p[1]!=null));
 if(!pairs.length){delete canvas.dataset.cursor;return}
 const tx=x=>logarithmic?Math.log10(x):x;
 let ymin=Infinity,ymax=-Infinity,xmin=Infinity,xmax=-Infinity;
 for(const [x,y] of pairs){xmin=Math.min(xmin,tx(x));xmax=Math.max(xmax,tx(x));ymin=Math.min(ymin,y);ymax=Math.max(ymax,y)}
 if(xBounds)[xmin,xmax]=xBounds;
 const padding=(ymax-ymin)*.08||Math.max(.05,Math.abs(ymax)*.08);
 ymin-=padding;ymax+=padding;
 const X=x=>left+(right-left)*(tx(x)-xmin)/Math.max(1e-9,xmax-xmin);
 const Y=y=>bottom-(bottom-top)*(y-ymin)/(ymax-ymin);
 let replayY=Y;
 ctx.font='12px system-ui';
 if(replayAxis){
  const values=traces.slice(3).flatMap(trace=>trace.points.filter(([x,y])=>y!=null&&x>=xmin&&x<=xmax).map(p=>p[1]));
  if(values.length){
   const first=Math.min(...values),last=Math.max(...values),pad=.08*(last-first)||1;
   const span=last-first+2*pad;
   replayY=y=>bottom-(bottom-top)*(y-first+pad)/span;
   ctx.textAlign='left';ctx.fillStyle='#6a4f99';
   for(let i=0;i<=4;i++){
    const y=first-pad+i*span/4;
    ctx.fillText(y.toFixed(0),right+6,replayY(y)+4);
   }
  }
 }
 ctx.textAlign='right';
 for(let i=0;i<=4;i++){
  const y=ymin+i*(ymax-ymin)/4,p=Y(y);
  ctx.beginPath();ctx.strokeStyle='#d8e4e8';ctx.moveTo(left,p);ctx.lineTo(right,p);ctx.stroke();
  ctx.fillStyle='#35545f';ctx.fillText(y.toPrecision(3),left-6,p+4);
 }
 ctx.textAlign='center';
 for(let i=0;i<=4;i++){
  const x=xmin+i*(xmax-xmin)/4;
  ctx.fillText((logarithmic?10**x:x).toPrecision(3),left+(right-left)*i/4,bottom+16);
 }
 ctx.fillText(xLabel,(left+right)/2,H-7);
 ctx.save();ctx.beginPath();ctx.rect(left,top,right-left,bottom-top);ctx.clip();
 for(const [index,{points,color,dash}] of traces.entries()){
  const ordinate=replayAxis&&index>=3?replayY:Y;
  ctx.beginPath();ctx.strokeStyle=color;ctx.lineWidth=1.8;ctx.setLineDash(dash?[5,4]:[]);
  let draw=false;
  for(const [x,y] of points){
   if(x==null||y==null){draw=false;continue}
   if(draw)ctx.lineTo(X(x),ordinate(y));else ctx.moveTo(X(x),ordinate(y));
   draw=true;
  }
  ctx.stroke();
 }
 ctx.setLineDash([]);
 if(cursor!=null){
  ctx.beginPath();ctx.strokeStyle='#263d48';ctx.lineWidth=1;ctx.moveTo(X(cursor),top);ctx.lineTo(X(cursor),bottom);ctx.stroke();
 }
 ctx.restore();canvas.dataset.cursor=cursor;
 const current=traces[0].points.find(point=>point[0]===cursor);
 canvas.dataset.value=current?.[1]??'';
}
