/* In-process execution of each view without network or browser. Not visual/browser acceptance. */
const fs=require('fs'),vm=require('vm'),path=require('path');
let code=fs.readFileSync(path.join(__dirname,'../web/app.js'),'utf8');
const startup=code.lastIndexOf('\n(async()=>{try{S.status=');
if(startup<0)throw Error('Could not find startup IIFE');
code=code.slice(0,startup)+`\nconst exposed={S,homePage,measurePage,sensorPage,libraryPage,simulationPage,historyPage,advancedPage};globalThis.__pages=exposed;`;
let ctx={console,window:{addEventListener(){},devicePixelRatio:1},location:{hash:''},document:{addEventListener(){},getElementById(){return null},querySelector(){return null},querySelectorAll(){return []}},setTimeout,clearTimeout,setInterval,clearInterval,Math,JSON,Date,Number,Promise};
vm.createContext(ctx);
vm.runInContext(code,ctx,{timeout:10000});
const p=ctx.__pages;
p.S.status={connected:false,demo:false,device:{},identity:{}};
const dirs=path.join(__dirname,'../docs/qa/static_render');fs.mkdirSync(dirs,{recursive:true});
(async()=>{for(const [name,fn] of [['home',p.homePage],['sensor',p.sensorPage],['library',p.libraryPage],['simulation',p.simulationPage],['advanced',p.advancedPage],['history',p.historyPage]]){
 const html=await fn();if(typeof html!=='string'||html.length<500)throw Error(`${name} too little HTML`);
 fs.writeFileSync(path.join(dirs,name+'.html'),html); console.log(name,html.length,'characters');
 }
 for(const [name,kind] of [['test','unknown'],['known','known']]){p.S.kind=kind;p.S.experimentId=null;p.S.exp=null;p.S.wizardStep=0;
 const html=await p.measurePage();if(!html.includes('data-act="create-sample"'))throw Error(name+' missing create experiment action');fs.writeFileSync(path.join(dirs,name+'.html'),html); console.log(name,html.length,'characters');}
})().catch(e=>{console.error(e);process.exit(1)});
