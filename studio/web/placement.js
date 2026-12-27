'use strict';
// One set of field names for measured rigs and illustrative scenarios.
function placementForm(container, illustrative=false){
 const fields={}, form=container.closest('form');
 function add(name,label,initial,options){
  const wrap=document.createElement('label'),input=document.createElement(options?'select':'input');
  wrap.textContent=label;
  input.name=name;input.required=true;
  if(options){
   if(!illustrative && name!=='sensor_mount')input.add(new Option('Choose direction',''));
   for(const [key,text] of Object.entries(options))input.add(new Option(text,key));
  }else{input.type='number';input.step='any'}
  if(illustrative||name==='sensor_mount')input.value=initial;
  wrap.append(input);container.append(wrap);fields[name]=input;
 }
 add('sensor_mount','Sensor location','bottom',{bottom:'Below the beaker',side:'Beside the beaker'});
 add('sensor_mm','Radial offset from axis (mm)',0);
 add('bottom_mm','Beaker bottom thickness (mm)',3);
 add('sensor_height_mm','Active sensor below outer base (mm)',5);
 add('sensor_z_mm','Side sensor above rest (mm)',4);
 add('magnet_offset_mm','Magnet centre below sphere centre (mm)',0);
 add('magnet_axis','Magnet north pole','up',{up:'Up',down:'Down'});
 add('sensor_axis','Sensor +Z','up',{up:'Up',down:'Down'});
 add('angle','Radial direction in sensor XY (°)',0);
 let locked=false;
 function sync(frozen=false){
  locked=frozen;
  const bottom=fields.sensor_mount.value==='bottom';
  for(const [key,input] of Object.entries(fields)){
   const hide=(key==='sensor_z_mm'&&bottom)||(['bottom_mm','sensor_height_mm'].includes(key)&&!bottom);
   input.parentElement.style.display=hide?'none':'';
   input.disabled=locked||hide;
  }
  form.querySelector('.placementHint').textContent=bottom?
   'Zero radial offset means centered. Measure depth to the sensing element from the outside of the base.':
   'Use a radial distance outside the vessel. A negative sensor height places it below equilibrium.';
 }
 fields.sensor_mount.onchange=()=>{
  if(illustrative&&!locked)fields.sensor_mm.value=fields.sensor_mount.value==='side'?45:0;
  sync(locked);
 };
 sync();
 return {names:Object.keys(fields),sync};
}
