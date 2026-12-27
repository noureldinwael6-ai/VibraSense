#pragma once
// RAW1 is a negotiated, independent extension to M1. The legacy record[] is never reused.
// One writer (tick) and one consumer (handle) run cooperatively on the Arduino loop.
namespace Raw1 {
constexpr unsigned BLOCK=24;
static_assert(sizeof(Sample)==12, "Recheck the memory budget");
Sample retained[CAP];
uint8_t received[CAP];
struct Settings {
 int chip,ctrl1,ctrl2,period;
 uint32_t at,thermTime;
 bool thermRead;
 float temp;
};
Settings frozen={};
Settings settings(){
 return {magId,control1,control2,periodReg,micros(),tempReadUs,tempRead,temperature};
}
uint32_t rid=0, base=0, tail=0, offered=0;
enum Phase { EMPTY, LIVE, STOPPED, SAVED };
Phase phase=EMPTY;
const char *why="NONE";
static_assert(sizeof(Tx::frame)>=BLOCK*26+112,"Reserve space for a full EVID1 frame");

bool pending(){return phase==LIVE || phase==STOPPED;}
void sample(const Sample &s){
 if(phase!=LIVE)return;
 received[tail%CAP]=magBytes;
 retained[tail%CAP]=s; ++tail;
 // Never wrap the sequence number or replace unacknowledged observations.
 if(tail-base==CAP || tail==UINT32_MAX){
  phase=STOPPED;why=(tail==UINT32_MAX)?"LIMIT":"FULL";
 }
}
bool number(const char *p,uint32_t &out){
 if(!p || !*p || strlen(p)>10)return false;
 uint64_t n=0;
 for(;*p;p++){
  if(*p<'0'||*p>'9')return false;
  n=n*10+(*p-'0');
 }
 if(n>UINT32_MAX)return false;
 out=(uint32_t)n;return true;
}
void config(unsigned long seq,uint32_t id){
 Settings s=id?frozen:settings();
 Tx::append("VS5|%lu|MAG1|%lu|%lu|%d|%d|%d|%d|%lu|%d|%lu|%.4f",
   seq,(unsigned long)bootId,(unsigned long)id,s.chip,s.ctrl1,s.ctrl2,s.period,
   (unsigned long)s.at,s.thermRead,(unsigned long)s.thermTime,s.temp);
 Tx::checksum();
}
void reply(unsigned long seq,bool data,bool evidence=false){
 const char *name=phase==EMPTY?"IDLE":phase==LIVE?"LIVE":phase==STOPPED?"STOPPED":"SAVED";
 Tx::append("VS5|%lu|%s|%lu|%lu|%s|%s|%lu|%lu|",seq,evidence?"EVID1":"RAW1",
     (unsigned long)bootId,(unsigned long)rid,name,why,(unsigned long)base,(unsigned long)tail);
 uint32_t end=base;
 if(data){
  end=base+((tail-base>BLOCK)?BLOCK:tail-base);
  for(uint32_t i=base;i<end;++i){
   const Sample &s=retained[i%CAP];
   // Freeze the reply before returning to tick(). Fixed widths avoid up to
   // 48 formatted calls per pull and retain network byte order.
   Tx::hex(s.t,8);
   for(int a=0;a<3;a++)Tx::hex((uint16_t)s.b[a],4);
   Tx::hex(s.status,2);Tx::hex(s.valid,2);
   if(evidence)Tx::hex(received[i%CAP],2);
  }
 }
 Tx::checksum();
 if(!Tx::failed && end>offered)offered=end;
}
void command(char *line){
 // Verify the entire request before accepting any state transition, including ACK.
 char *digest=strrchr(line,'|');if(!digest)return;
 *digest++=0;
 char expected[9];
 snprintf(expected,sizeof(expected),"%08lx",(unsigned long)fnv(2166136261UL,line));
 if(strcmp(digest,expected) || strstr(line,"||"))return;
 char *save=nullptr;strtok_r(line,"|",&save);
 uint32_t seq,boot,id,ack;
 if(!number(strtok_r(nullptr,"|",&save),seq)||!seq)return;
 const char *op=strtok_r(nullptr,"|",&save), *verb=strtok_r(nullptr,"|",&save);
 if(!op||strcmp(op,"RAW1")||!verb||!number(strtok_r(nullptr,"|",&save),boot)
    ||!number(strtok_r(nullptr,"|",&save),id)||!number(strtok_r(nullptr,"|",&save),ack)
    ||strtok_r(nullptr,"|",&save)){err(seq,"RAW_BAD_REQUEST");return;}
 if(boot!=bootId){err(seq,"RAW_BOOT_CHANGED");return;}
 if(!strcmp(verb,"CONFIG")&&!ack&&(!id||id==rid)){config(seq,id);return;}
 if(!strcmp(verb,"INFO")&&!id&&!ack){reply(seq,false);return;}
 if(!strcmp(verb,"START")&&!ack&&id){
  // The caller supplies the next ordinal for this boot. Replays cannot restart a saved run.
  if(id==rid){reply(seq,false);return;}
  if(pending()||busy()){err(seq,"RAW_BUFFER_PROTECTED");return;}
  if(rid==UINT32_MAX || id!=rid+1){err(seq,"RAW_ID_MISMATCH");return;}
  sensorOK=checkMag(); // Read only. Never alter range to make a run pass.
  Probe::pause();
  frozen=settings();
  rid=id;base=tail=offered=0;why="RUN";phase=LIVE;
  eq.ok=held.ok=false;rn=rhead=0;lcdDiagnosticsMode=lcdResultActive=false;
  reply(seq,false);return;
 }
 if(!rid||id!=rid){err(seq,"RAW_ID_MISMATCH");return;}
 if(!strcmp(verb,"STOP")&&!ack){
  if(phase==LIVE){phase=STOPPED;why="USER";}
  reply(seq,false);return;
 }
 if(ack<base||ack>offered){err(seq,"RAW_ACK_RANGE");return;}
 bool evidence=!strcmp(verb,"EVID1");
 if((!strcmp(verb,"PULL")||evidence)&&pending()){
  base=ack;reply(seq,true,evidence);return;
 }
 if(!strcmp(verb,"CLOSE")&&phase!=LIVE&&ack==tail){
  // Never leave a stale hold or cue on screen after a successful drain.
  if(phase==STOPPED)show("Raw data saved","Check PC");
  base=ack;phase=SAVED;reply(seq,false);return;
 }
 err(seq,"RAW_STATE_MISMATCH");
}
} // namespace Raw1
