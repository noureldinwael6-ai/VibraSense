/* VibraSense 7 LCD UI extension of tested VS5 buffered acquisition.
   VS5 wire format, v5.1 HELLO identifies additional UI command.
   DO NOT FLASH without verifying backup/NVS and hardware voltage safety.
   Original V5 firmware is preserved inside archives.
   VibraSense 5.0: lossless buffered acquisition, guided static references.
   ESP32 Arduino; Wire, LiquidCrystal_I2C, OneWire, DallasTemperature.
   All processing of the captured waveform is performed on the PC. */
#include <Arduino.h>
#include <Wire.h>
#include <LiquidCrystal_I2C.h>
#include <OneWire.h>
#include <DallasTemperature.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <esp_system.h>

constexpr int SDA_PIN=21,SCL_PIN=22,TEMP_PIN=4;
constexpr uint8_t MAG=0x0D;
constexpr uint32_t INTERVAL_US=10000, POST_US=20000000, WAIT_US=10000000;
constexpr int PRE=80, CAP=3200, MAX_BLOCK=40;
// QST QMC5883L Rev B, tables 13–19. Read back before trusting the sensor profile.
constexpr uint8_t MAG_CTRL=0x1D; // OSR 512, +/-8 G, 200 Hz conversions, continuous
int magId=-1, control1=-1, control2=-1, periodReg=-1;
uint8_t magBytes=254; // 0..6 bytes, 254 unverified profile, 255 missing status
bool tempRead=false;
uint32_t tempReadUs=0;
// valid: 1=usable reading, 0=no fresh data, 2=bus error, 3=overflow/clipping.
struct Sample {uint32_t t; int16_t b[3]; uint8_t status,valid;};
struct Ref {float b[3],sd[3];bool ok;};
Sample ring[PRE],record[CAP];
Ref eq={},held={},captureEq={},captureHeld={};
int rhead=0,rn=0,n=0,onset=-1,depart=0,departFirst=-1,maxField=0;
uint32_t nextSample=0,armAt=0,firstAt=0,releaseAt=0,captureId=0;
uint32_t bootId=0, postDuration=POST_US;
bool cueShown=false, motionMode=false;
constexpr uint32_t MOTION_US=30000000UL;
static_assert(CAP > MOTION_US/INTERVAL_US, "Motion recording must fit in the buffer");
// IDLE, ARMED, RECORDING, DONE. Snapshot operations are allowed in IDLE/DONE only.
enum Stage {IDLE,ARMED,RECORDING,DONE};Stage stage=IDLE;
const char *reason="NONE";
bool sensorOK=false,lcdOK=false; bool uiControlled=true;
LiquidCrystal_I2C lcd27(0x27,16,2),lcd3f(0x3F,16,2);LiquidCrystal_I2C *lcd=nullptr;
OneWire ow(TEMP_PIN);DallasTemperature ds(&ow);
float temperature=-999,tempStart=-999,tempEnd=-999,amplitudeMm=0,captureMm=0;
uint32_t tempAt=0,lastLcd=0;bool endPending=false;
#include "probe.h"
bool busy();void show(const char*,const char*);
Sample live={};char commandLine[160];int cmdLen=0;bool discardLine=false;
// Result carousel is enabled only by a host-qualified RESULT for this capture.
// NaN means physically unavailable; no fake oscillator velocity in raw-magnetic mode.
bool lcdResultActive=false,lcdDiagnosticsMode=false;float lcdMu=NAN,lcdNu=NAN,lcdVel=NAN,lcdTemp=NAN;
uint8_t lcdDiagnosticsPage=0;uint32_t lastDiagnosticLcd=0;
uint8_t lcdResultPage=0;uint32_t lcdResultAt=0;
void showResultPage(){
 if(!lcdResultActive||busy())return;
 char second[17]={};
 switch(lcdResultPage%5){
 case 0: snprintf(second,sizeof(second),"%.4g cP",lcdMu);show("Dynamic mu",second);break;
 case 1: if(isfinite(lcdNu))snprintf(second,sizeof(second),"%.4g cSt",lcdNu);else snprintf(second,sizeof(second),"Not available");show("Kinematic nu",second);break;
 case 2: if(isfinite(lcdTemp))snprintf(second,sizeof(second),"%.2f C",lcdTemp);else snprintf(second,sizeof(second),"Check DS18B20");show("Temperature",second);break;
 case 3: if(isfinite(lcdVel))snprintf(second,sizeof(second),"%.4g m/s",lcdVel);else snprintf(second,sizeof(second),"Need Z calib.");show("Sphere velocity",second);break;
 default:show("Result archived","See laptop");break;
 }
 lcdResultAt=millis();
}

bool probe(uint8_t addr){Wire.beginTransmission(addr);return Wire.endTransmission()==0;}
bool wr(uint8_t reg,uint8_t value){Wire.beginTransmission(MAG);Wire.write(reg);Wire.write(value);return Wire.endTransmission()==0;}
int readRegister(uint8_t reg){
 Wire.beginTransmission(MAG);
 if(Wire.write(reg)!=1 || Wire.endTransmission(false)!=0 ||
    Wire.requestFrom(MAG,(uint8_t)1)!=1)return -1;
 return Wire.read();
}
bool checkMag(){
 magId=readRegister(0x0D);
 control1=readRegister(0x09);control2=readRegister(0x0A);periodReg=readRegister(0x0B);
 return magId==0xFF && control1==MAG_CTRL && control2>=0 && !(control2&0xC0) && periodReg==1;
}
bool initMag(){
 // A matching address or 0xFF alone cannot establish part identity.
 control1=control2=periodReg=-1;
 magId=readRegister(0x0D);
 if(magId!=0xFF)return false;
 control1=readRegister(0x09);control2=readRegister(0x0A);
 if(control1<0||control2<0||(control1&3)>1||((control1>>4)&3)>1||
    (control2&0x3E)||!wr(0x0A,0x80))return false;
 delay(20);
 return wr(0x0B,0x01) && wr(0x09,MAG_CTRL) && checkMag();
}
int absmax(const Sample &s){int m=0;for(int a=0;a<3;++a){int v=abs((int)s.b[a]);if(v>m)m=v;}return m;}
Sample readMag(){Sample s={};s.t=micros();s.valid=2;
 magBytes=254;
 if(!sensorOK)return s;
 magBytes=255;
 int flags=readRegister(0x06);
 if(flags<0)return s;
 magBytes=0;s.status=(uint8_t)flags;
 if(!(s.status&3)){s.valid=0;return s;}
 Wire.beginTransmission(MAG);
 if(Wire.write((uint8_t)0)!=1 || Wire.endTransmission(false)!=0)return s;
 int count=Wire.requestFrom(MAG,(uint8_t)6);
 for(int i=0;i<count && i<6;i++){
  int v=Wire.read();if(v<0)break;
  s.b[i/2]=(int16_t)((uint16_t)s.b[i/2]|((uint16_t)v<<(8*(i%2))));
  ++magBytes;
 }
 if(magBytes!=6)return s;
 s.valid=(s.status&2)?3:1;
 for(int a=0;a<3;a++)if(s.b[a]==INT16_MIN||s.b[a]==INT16_MAX)s.valid=3;
 return s;
}
const char *stateName(){switch(stage){case IDLE:return "IDLE";case ARMED:return "ARMED";case RECORDING:return "RECORDING";default:return "DONE";}}
bool busy(){return stage==ARMED||stage==RECORDING;}
float norm3(const float *a){return sqrtf(a[0]*a[0]+a[1]*a[1]+a[2]*a[2]);}
float separation(const Ref &a,const Ref &b){float d[3];for(int j=0;j<3;j++)d[j]=a.b[j]-b.b[j];return norm3(d);}
// Keep only the newest screen. Sampling and serial handlers never write LCD data.
char lcdWanted[2][17]={},lcdSent[2][16]={};
int lcdCursor=-1;
bool lcdDirty=false;
void show(const char *a,const char *b){
 if(!lcdOK)return;
 snprintf(lcdWanted[0],17,"%-16.16s",a);
 snprintf(lcdWanted[1],17,"%-16.16s",b);
 lcdDirty=true;
}

// Give the sensor priority on the shared bus. One cursor command OR one character
// per pass, with room for a 4 ms operation and the loop delay. Signed delta wraps.
void serviceLcd(){
 if(!lcdOK||!lcdDirty)return;
 for(int pos=0;pos<32;pos++){
  int row=pos/16,col=pos%16;
  char c=lcdWanted[row][col];
  if(lcdSent[row][col]==c)continue;
  if((int32_t)(nextSample-micros())<5500)return;
  if(lcdCursor!=pos){
   lcd->setCursor(col,row);
   lcdCursor=pos;
  }else{
   char one[2]={c,0};
   lcd->print(one);
   lcdSent[row][col]=c;
   lcdCursor=col==15?-1:pos+1;
  }
  // A stalled synchronous driver cannot be preempted. Prevent repeated overruns.
  if((int32_t)(nextSample-micros())<=0)lcdOK=false;
  return;
 }
 lcdDirty=false;
}
void push(const Sample &s){ring[rhead]=s;rhead=(rhead+1)%PRE;if(rn<PRE)rn++;}
// Separate static validation, not inferred from the oscillation.
#include "hold_window.h"
const char *snapshot(Ref &out){return HoldWindow::inspect(out);}
void add(const Sample &s){if(n>=CAP)return;record[n]=s;record[n].t=s.t-firstAt;n++;if((s.valid==1||s.valid==3)&&absmax(s)>maxField)maxField=absmax(s);}
void finish(const char *why){stage=DONE;reason=why;eq.ok=held.ok=false;Probe::afterCapture();rn=0;rhead=0;show("Capture saved","PC downloads");}
uint32_t fnv(uint32_t hash,const char *p){while(*p){hash^=(uint8_t)*p++;hash*=16777619UL;}return hash;}
void err(unsigned long,const char*);
#include "serial_tx.h"
#include "raw1.h"
void tick(){uint32_t now=micros();if((int32_t)(now-nextSample)<0)return;nextSample+=INTERVAL_US;if((int32_t)(now-nextSample)>=0)nextSample=now+INTERVAL_US;
 Sample s=readMag();live=s;
 if(Raw1::pending()){Raw1::sample(s);return;}
 if(!busy()){push(s);return;}
 add(s);
 if(motionMode){
  const uint32_t elapsed=s.t-firstAt;
  if(elapsed>=MOTION_US || n>=CAP){
   finish(elapsed>=MOTION_US?"MOTION_DONE":"MOTION_FULL");
   return;
  }
  // Timed prompts only. Re-evaluate after a delayed tick without replaying stale cues.
  const char *phase=elapsed>=11500000?"MOTION_DECAY":elapsed>=10000000?"MOTION_GO":
                    elapsed>=8000000?"MOTION_HOLD":elapsed>=4000000?"MOTION_PULL":"MOTION_REST";
  if(strcmp(phase,reason)){
   reason=phase;
   if(!strcmp(phase,"MOTION_PULL"))show("Pull down","Move to mark");
   else if(!strcmp(phase,"MOTION_HOLD"))show("Hold near mark","Wait for cue");
   else if(!strcmp(phase,"MOTION_GO"))show("Release now","Do not push");
   else show("Recording","Keep clear");
  }
  return;
 }
 if(stage==ARMED){float d[3],a[3];for(int j=0;j<3;j++){d[j]=s.b[j]-held.b[j];a[j]=held.b[j]-eq.b[j];}
  float threshold=fmaxf(80.f,.025f*norm3(a));bool motion=s.valid==1&&norm3(d)>threshold;
  if(!cueShown && uint32_t(s.t-armAt)>=500000){
   show("Release now","Gently, once");cueShown=true;reason="RELEASE_NOW";
  }
  if(motion){
   if(!depart)departFirst=n-1;
   if(++depart>=3){
    onset=departFirst;releaseAt=firstAt+record[onset].t;
    if(uint32_t(releaseAt-armAt)<500000){finish("EARLY_RELEASE");return;}
    stage=RECORDING;reason="RECORDING";show("Capturing","Keep clear");
   }
  }
  else{depart=0;departFirst=-1;}
  if(stage==ARMED&&uint32_t(s.t-armAt)>=WAIT_US)finish("NO_RELEASE");
 }
 if(stage==RECORDING&&uint32_t(s.t-releaseAt)>=postDuration)finish("COMPLETE");
 if(busy()&&n>=CAP)finish("BUFFER_FULL");
}
void prefix(unsigned long id,const char *kind){Tx::append("VS5|%lu|%s",id,kind);}
void err(unsigned long id,const char *why){prefix(id,"ERR");Tx::append("|%s\n",why);}
void ok(unsigned long id,const char *what){prefix(id,"OK");Tx::append("|%s\n",what);}
void printRef(const Ref &r){for(int a=0;a<3;a++)Tx::append("|%.3f",r.b[a]);for(int a=0;a<3;a++)Tx::append("|%.3f",r.sd[a]);}
void formatReply(char *line){
 if(strstr(line,"|RAW1|")){Raw1::command(line);return;}
 char *save=nullptr,*magic=strtok_r(line,"|",&save),*sid=strtok_r(nullptr,"|",&save),*op=strtok_r(nullptr,"|",&save);if(!magic||strcmp(magic,"VS5")||!sid||!op)return;
 char *end=nullptr;unsigned long id=strtoul(sid,&end,10);if(*end||id==0)return;
 if(!strcmp(op,"HELLO")){prefix(id,"HELLO");Tx::append("|5.1|QMC5883L|100|%d|%d|%s\n",sensorOK,lcdOK,stateName());return;}
 if(!strcmp(op,"CAPS")){prefix(id,"CAPS");Tx::append("|M1|%lu|NEG|CUE|POST|LCD|RAW1|EVID1|HOLD1|HOLD2|MOTION1\n",(unsigned long)bootId);return;}
 if(!strcmp(op,"STATUS")){prefix(id,"STATUS");Tx::append("|%s|%lu|%d|%d|%d|%d|%d|%d|%.3f|%d|%d|%d|%d|%d|%d|%s\n",stateName(),(unsigned long)captureId,n,onset,eq.ok,held.ok,sensorOK,lcdOK,Probe::recent(),live.b[0],live.b[1],live.b[2],live.valid,maxField,endPending,reason);return;}
 if(Raw1::pending()){err(id,"RAW_BUFFER_PROTECTED");return;}
 if(!strcmp(op,"CANCEL")){if(busy())finish(motionMode?"MOTION_STOP":"CANCELLED");ok(id,"CANCELLED");return;}
 if(!strcmp(op,"UI")){
  if(busy()){err(id,"CAPTURE_BUSY");return;}
  char *which=strtok_r(nullptr,"|",&save);
  if(!which){err(id,"UI_MODE_MISSING");return;}
  uiControlled=true;lcdResultActive=false;
  lcdDiagnosticsMode=(!strcmp(which,"SENSOR")||!strcmp(which,"CALIBRATION"));
  if(!strcmp(which,"READY")) show("VibraSense Ready","Choose your mode");
  else if(!strcmp(which,"CALIBRATION")) show("Calibration Mode","Check reference");
  else if(!strcmp(which,"TEST")) show("Unknown Fluid","Check sensors");
  else if(!strcmp(which,"SENSOR")) show("Sensor Check","Move target");
  else if(!strcmp(which,"SIMULATION")) show("Simulation Mode","On computer");
  else if(!strcmp(which,"AIR")) show("Air Baseline","Set equilibrium");
  else if(!strcmp(which,"ZERO")) show("Equilibrium","Hold target still");
  else if(!strcmp(which,"ZERO_OK")) show("Equilibrium OK","Check stroke");
  else if(!strcmp(which,"HOLD")) show("Hold at +A","Save on PC");
  else if(!strcmp(which,"NEG")) show("Hold at -A","Save on PC");
  else if(!strcmp(which,"RETURN")) show("Return to zero","Let settle");
  else if(!strcmp(which,"DOWNLOAD")) show("Downloading","Keep connected");
  else if(!strcmp(which,"ANALYZE")) show("Analyzing","Please wait");
  else if(!strcmp(which,"ACCEPT")) show("Trial accepted","Review on PC");
  else if(!strcmp(which,"RETEST")) show("RETEST","Check PC");
  else if(!strcmp(which,"STRETCH_OK")) show("Stretch saved","Press Start");
  else if(!strcmp(which,"TRIAL")){
    char *a=strtok_r(nullptr,"|",&save),*b=strtok_r(nullptr,"|",&save);
    int current=a?atoi(a):0,total=b?atoi(b):0;
    if(current<1||total<1||current>total||total>20){err(id,"BAD_TRIAL_NUM");return;}
    char title[17];snprintf(title,sizeof(title),"Trial %d of %d",current,total);
    show(title,"Set equilibrium");
  }
  else if(!strcmp(which,"RELEASE")) show("Watch PC screen","Follow PC cues");
  else if(!strcmp(which,"REVIEW")) show("Capture complete","Review on PC");
  else if(!strcmp(which,"REPEAT")) show("Repeat trial","Set zero again");
  else if(!strcmp(which,"INVALID")) show("Retest required","Check software");
  else{err(id,"UNKNOWN_UI_MODE");return;}
  lastLcd=millis();ok(id,"UI_SET");return;
 }

 if(busy()){err(id,"CAPTURE_BUSY");return;}
 if(!strcmp(op,"MOTION")){
  // The host acknowledges the exact previous buffer only after durable archival.
  char *previous=strtok_r(nullptr,"|",&save),*arg=strtok_r(nullptr,"|",&save);
  if(!previous||!*previous||strlen(previous)>10||strspn(previous,"0123456789")!=strlen(previous)||
     strtoull(previous,&end,10)!=(stage==DONE?captureId:0)||*end||strtok_r(nullptr,"|",&save)){
   err(id,"BUFFER_CHANGED");return;}
  const float mm=arg?strtof(arg,&end):0;
  if(!arg||*end||!isfinite(mm)||(mm!=0&&(mm<3||mm>45))){err(id,"BAD_STRETCH_MM");return;}
  if(!sensorOK||!checkMag()){sensorOK=false;err(id,"MAG_CONFIG_MISMATCH");return;}
  lcdResultActive=lcdDiagnosticsMode=false;
  captureEq=Ref{};captureHeld=Ref{};eq.ok=held.ok=false;
  rn=rhead=n=maxField=depart=0;onset=-1;
  captureMm=mm;
  uint32_t fresh=esp_random();
  if(!fresh||fresh==captureId)fresh=captureId==UINT32_MAX?1:captureId+1;
  captureId=fresh;
  tempStart=Probe::recent();tempEnd=-999;Probe::pause();
  reason="MOTION_REST";motionMode=true;stage=RECORDING;
  firstAt=micros();show("Let it swing","Do not touch");
  prefix(id,"ARMED");Tx::append("|%lu\n",(unsigned long)captureId);return;
 }
 if(!strcmp(op,"NEG")){
  if(!eq.ok||held.ok){err(id,"SET_EQUILIBRIUM");return;}
  Ref negative;const char *why=snapshot(negative);if(why){err(id,why);return;}
  if(separation(negative,eq)<fmaxf(250.f,20.f*norm3(eq.sd))){err(id,"STRETCH_TOO_SMALL");return;}
  HoldWindow::remember(id);prefix(id,"NEG");printRef(negative);Tx::append("\r\n");rn=0;rhead=0;
  show("Return to zero","Let settle");return;
 }
 if(!strcmp(op,"HOLD2")){
  char *mode=strtok_r(nullptr,"|",&save);
  if(mode && !strcmp(mode,"NEW")){
   // Discard only the live preview, never the protected capture or saved references.
   rn=rhead=0;HoldWindow::savedSeq=0;ok(id,"FRESH");return;
  }
  if(mode && !strcmp(mode,"BLOCK")){
   char *part=strtok_r(nullptr,"|",&save);
   if(!part||strlen(part)!=1||*part<'0'||*part>'3'||!HoldWindow::savedSeq){err(id,"BAD_HOLD_BLOCK");return;}
   int start=(*part-'0')*20;
   prefix(id,"HOLD2");Tx::append("|%lu|%lu|%d|",(unsigned long)bootId,HoldWindow::savedSeq,start);
   for(int i=start;i<start+20;i++){
    const Sample &s=HoldWindow::saved[i];
    Tx::hex(s.t,8);
    for(int a=0;a<3;a++)Tx::hex((uint16_t)s.b[a],4);
    Tx::hex(s.status,2);Tx::hex(s.valid,2);
   }
   Tx::checksum();return;
  }
  if(mode){err(id,"BAD_HOLD_REQUEST");return;}
  Ref tmp;snapshot(tmp);prefix(id,"HOLD2");
  Tx::append("|%s|%s\n",HoldWindow::detail,HoldWindow::metrics[0]?HoldWindow::metrics:"-");return;
 }
 if(!strcmp(op,"HOLD1")){Ref tmp;snapshot(tmp);prefix(id,"HOLD1");Tx::append("|%s\n",HoldWindow::detail);return;}
 if(!strcmp(op,"EQ")){lcdResultActive=false;lcdDiagnosticsMode=false;eq.ok=false;held.ok=false;const char *why=snapshot(eq);if(why){err(id,why);return;}HoldWindow::remember(id);prefix(id,"EQ");printRef(eq);Tx::append("\r\n");show("Equilibrium OK","Choose stretch");rn=0;rhead=0;return;}
 if(!strcmp(op,"STRETCH")){lcdResultActive=false;lcdDiagnosticsMode=false;held.ok=false;if(!eq.ok){err(id,"SET_EQUILIBRIUM");return;}char *arg=strtok_r(nullptr,"|",&save);float mm=arg?strtof(arg,&end):0;if(!arg||*end||!isfinite(mm)||mm<0||mm>100){err(id,"BAD_STRETCH_MM");return;}
  Ref tmp;const char *why=snapshot(tmp);if(why){err(id,why);return;}if(separation(tmp,eq)<fmaxf(250.f,20.f*norm3(eq.sd))){err(id,"STRETCH_TOO_SMALL");return;}
  held=tmp;amplitudeMm=mm;HoldWindow::remember(id);prefix(id,"STRETCH");printRef(held);Tx::append("\r\n");show("Stretch saved","Hold for Start");rn=0;rhead=0;return;}
 if(!strcmp(op,"ARM")){if(!checkMag()){sensorOK=false;err(id,"MAG_CONFIG_MISMATCH");return;}lcdResultActive=false;lcdDiagnosticsMode=false;if(!eq.ok||!held.ok){err(id,"SET_BOTH_REFERENCES");return;}Ref tmp;const char *why=snapshot(tmp);if(why){err(id,why);return;}if(separation(tmp,held)>fmaxf(90.f,.02f*separation(eq,held))){err(id,"STRETCH_CHANGED");return;}
  // Preserve the entire confirmed held window, then record before the release cue.
  char *duration=strtok_r(nullptr,"|",&save);
  long seconds=duration?strtol(duration,&end,10):20;
  if((duration&&*end)||seconds<10||seconds>20){err(id,"BAD_DURATION");return;}
  motionMode=false;postDuration=uint32_t(seconds)*1000000UL;cueShown=false;
  held=tmp;captureEq=eq;captureHeld=held;captureMm=amplitudeMm;firstAt=ring[rhead].t;n=0;maxField=0;for(int i=0;i<PRE;i++)add(ring[(rhead+i)%PRE]);
  captureId=esp_random();if(captureId==0)captureId=1;onset=-1;depart=0;departFirst=-1;armAt=micros();releaseAt=0;reason="WAIT_RELEASE";tempStart=Probe::recent();tempEnd=-999;Probe::pause();stage=ARMED;show("Wait","Keep holding");prefix(id,"ARMED");Tx::append("|%lu\n",(unsigned long)captureId);return;}
 if(!strcmp(op,"META")){if(stage!=DONE){err(id,"NO_SAVED_CAPTURE");return;}prefix(id,"META");Tx::append("|%lu|%d|%d|%s|%.3f|%.3f|%.3f|%d",(unsigned long)captureId,n,onset,reason,captureMm,tempStart,tempEnd,maxField);printRef(captureEq);printRef(captureHeld);Tx::append("\r\n");return;}
 if(!strcmp(op,"GET")){char *c=strtok_r(nullptr,"|",&save),*s=strtok_r(nullptr,"|",&save),*l=strtok_r(nullptr,"|",&save);if(!c||!s||!l){err(id,"BAD_BLOCK");return;}unsigned long cid=strtoul(c,&end,10);if(*end||cid!=captureId||stage!=DONE){err(id,"CAPTURE_MISMATCH");return;}long start=strtol(s,&end,10);if(*end){err(id,"BAD_BLOCK");return;}long count=strtol(l,&end,10);if(*end||start<0||start>=n||count<1||count>MAX_BLOCK||start+count>n){err(id,"BAD_BLOCK");return;}
  Tx::block={id,cid,start,count,start,2166136261UL};return;}
 if(!strcmp(op,"RESULT")){char *c=strtok_r(nullptr,"|",&save),*v=strtok_r(nullptr,"|",&save);if(!c||!v||stage!=DONE||strtoul(c,&end,10)!=captureId||*end){err(id,"CAPTURE_MISMATCH");return;}float mu=strtof(v,&end);if(*end||!isfinite(mu)||mu<=0||mu>10000){err(id,"BAD_RESULT");return;}char b[17];snprintf(b,sizeof(b),"~%.3g cP",mu);char *wide=strtok_r(nullptr,"|",&save);char *verified=strtok_r(nullptr,"|",&save);
  if(verified&&strcmp(verified,"1")==0){
    // New VS5.1 optional args are nu_cSt, temperature_C, oscillator_velocity_m_s.
    // Reject malformed inputs by showing unavailable, never silently substituting zero.
    auto parseOptional=[&](char *txt)->float {if(!txt||!strcmp(txt,"NA"))return NAN;char *fin=nullptr;float x=strtof(txt,&fin);return (fin&&!*fin&&isfinite(x))?x:NAN;};
    lcdMu=mu;
    lcdNu=parseOptional(strtok_r(nullptr,"|",&save));
    lcdTemp=parseOptional(strtok_r(nullptr,"|",&save));
    lcdVel=parseOptional(strtok_r(nullptr,"|",&save));
    if(!(lcdNu>0&&lcdNu<1e6))lcdNu=NAN;
    if(!(lcdTemp>=-55&&lcdTemp<=125))lcdTemp=NAN;
    if(!(lcdVel>=0&&lcdVel<=10))lcdVel=NAN;
    lcdResultPage=0;lcdResultActive=true;showResultPage();
  }else{
    lcdResultActive=false;
    show(wide&&strcmp(wide,"1")==0?"Wide virtual fit":"Virtual estimate",b);
  }
  lastLcd=millis();ok(id,"DISPLAYED");return;}
 if(!strcmp(op,"RESET")){lcdResultActive=false;lcdDiagnosticsMode=false;stage=IDLE;eq.ok=held.ok=false;rn=0;rhead=0;n=0;reason="NONE";onset=-1;maxField=0;endPending=false;ok(id,"RESET");return;}
 if(!strcmp(op,"REINIT")){lcdResultActive=false;lcdDiagnosticsMode=false;sensorOK=initMag();eq.ok=held.ok=false;rn=0;rhead=0;ok(id,sensorOK?"SENSOR_READY":"SENSOR_MISSING");return;}
 err(id,"UNKNOWN_COMMAND");
}
void handle(char *line){
 Tx::clearFrame();
 formatReply(line);
 Tx::publish();
}
void setup(){bootId=esp_random();Serial.begin(115200);Wire.begin(SDA_PIN,SCL_PIN);Wire.setClock(100000);Wire.setTimeOut(20);sensorOK=initMag();if(probe(0x27))lcd=&lcd27;else if(probe(0x3F))lcd=&lcd3f;lcdOK=lcd!=nullptr;if(lcdOK){lcd->init();lcd->backlight();}Probe::begin();show(sensorOK?"VibraSense Ready":"Check QMC 0x0D","Choose your mode");Tx::begin();nextSample=micros();}
void loop(){
 tick();
 Tx::fallback();
 // Do not contend with a stalled writer for the UART lock. The next request
 // stays in the RX buffer until the complete reply (including GET END) drains.
 if(!Tx::pending()){
  int budget=160;
  while(budget-- && Serial.available()){
   char c=(char)Serial.read();
   if(c=='\r')continue;
   if(c=='\n'){
    bool dispatch=!discardLine&&cmdLen;
    commandLine[cmdLen]=0;cmdLen=0;discardLine=false;
    if(dispatch){handle(commandLine);break;}
   }else if(!discardLine){
    if(cmdLen<(int)sizeof(commandLine)-1)commandLine[cmdLen++]=c;
    else discardLine=true;
   }
  }
 }
 if(Raw1::pending()){delay(1);return;}
 if(!busy())Probe::service();
 uint32_t now=millis();
 if(lcdResultActive&&!busy()&&uint32_t(now-lcdResultAt)>=2400){lcdResultPage=(lcdResultPage+1)%5;showResultPage();}
 if(lcdDiagnosticsMode&&!busy()&&uint32_t(now-lastDiagnosticLcd)>=1500){
   char upper[17]={},lower[17]={};
   if(lcdDiagnosticsPage%3==0){snprintf(upper,sizeof(upper),"Bx:%6d",live.b[0]);snprintf(lower,sizeof(lower),"By:%6d",live.b[1]);}
   else if(lcdDiagnosticsPage%3==1){snprintf(upper,sizeof(upper),"Bz:%6d",live.b[2]);snprintf(lower,sizeof(lower),"Max:%5d",absmax(live));}
   else {snprintf(upper,sizeof(upper),"QMC:%s",sensorOK?"OK":"FAIL");
     float current=Probe::recent();
     if(current!=-999)snprintf(lower,sizeof(lower),"Temp:%5.1f C",current);
     else snprintf(lower,sizeof(lower),"Temp unavailable");}
   show(upper,lower);lcdDiagnosticsPage++;lastDiagnosticLcd=now;
 }
 if(!uiControlled&&!busy()&&stage!=DONE&&!held.ok&&uint32_t(now-lastLcd)>1800){char l[17];float current=Probe::recent();if(current!=-999)snprintf(l,sizeof(l),"T:%5.1f C",current);else snprintf(l,sizeof(l),"Temp unavailable");show(!sensorOK?"Check QMC":held.ok?"Hold; PC START":eq.ok?"Choose stretch":"Set equilibrium",l);lastLcd=now;}
 serviceLcd();
 delay(1);
}
