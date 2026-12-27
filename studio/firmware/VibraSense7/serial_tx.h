#pragma once
#include <stdarg.h>

// One outstanding reply. The loop owns the buffer until publish(), then only
// the transmitter touches it until the last byte is accepted by the driver.
namespace Tx {
constexpr size_t MAX_WRITE=64;
char frame[24*26+112]; // largest EVID1 payload plus header, checksum and terminator
size_t length=0,sent=0;
bool failed=false;
struct Download {
 unsigned long seq,id;
 long start,count,index;
 uint32_t hash;
};
Download block={};
TaskHandle_t task=nullptr;
portMUX_TYPE mux=portMUX_INITIALIZER_UNLOCKED;
bool active=false;

bool pending(){
 portENTER_CRITICAL(&mux);
 bool result=active;
 portEXIT_CRITICAL(&mux);
 return result;
}
void clearFrame(){
 sent=length=0;failed=false;frame[0]=0;
}
void append(const char *format,...){
 if(failed)return;
 va_list args;
 va_start(args,format);
 int n=vsnprintf(frame+length,sizeof(frame)-length,format,args);
 va_end(args);
 if(n<0||(size_t)n>=sizeof(frame)-length){failed=true;return;}
 length+=n;
}
void hex(uint32_t value,unsigned digits){
 if(failed||digits>=sizeof(frame)-length){failed=true;return;}
 while(digits)frame[length++]="0123456789abcdef"[(value>>(4*--digits))&15];
 frame[length]=0;
}
void checksum(){
 if(!failed)append("|%08lx\n",(unsigned long)fnv(2166136261UL,frame));
}
// GET is legal only in DONE. No command may modify record[] during this reply.
// Format one DATA line at a time, then finish with the original payload hash.
void nextRow(){
 clearFrame();
 if(block.index==block.start+block.count){
  append("VS5|%lu|END|%lu|%ld|%ld|%08lx\n",block.seq,block.id,block.start,block.count,(unsigned long)block.hash);
  block.count=0;
  return;
 }
 const Sample &s=record[block.index];
 append("VS5|%lu|DATA|%lu|",block.seq,block.id);
 size_t payload=length;
 append("%ld,%lu,%d,%d,%d,%u,%u\n",block.index,(unsigned long)s.t,s.b[0],s.b[1],s.b[2],s.status,s.valid);
 if(!failed)block.hash=fnv(block.hash,frame+payload);
 ++block.index;
}
// At most one bounded write. A zero return leaves the exact suffix pending.
bool pump(){
 if(sent==length && block.count)nextRow();
 if(!failed){
  int room=Serial.availableForWrite();
  if(room<=0)return false;
  size_t amount=length-sent;
  if(amount>MAX_WRITE)amount=MAX_WRITE;
  if(amount>(size_t)room)amount=room;
  sent+=Serial.write((const uint8_t*)frame+sent,amount);
  if(sent<length||block.count)return false;
 }
 block.count=0;
 portENTER_CRITICAL(&mux);
 active=false;
 portEXIT_CRITICAL(&mux);
 return true;
}
void worker(void*){
 for(;;){
  if(!ulTaskNotifyTake(pdTRUE,portMAX_DELAY))continue;
  while(!pump())delay(1);
 }
}
void publish(){
 if(failed||(!length&&!block.count))return;
 portENTER_CRITICAL(&mux);
 active=true;
 portEXIT_CRITICAL(&mux);
 if(task)xTaskNotifyGive(task);
}
void begin(){
 const int core=(portNUM_PROCESSORS>1 && ARDUINO_RUNNING_CORE==0)?1:0;
 if(xTaskCreatePinnedToCore(worker,"VS5-TX",4096,nullptr,tskIDLE_PRIORITY,&task,core)!=pdPASS)
  task=nullptr;
 clearFrame();
 append("VIBRASENSE5 READY 115200\r\n");
 publish();
}
// If no task could be allocated, preserve communication with bounded polling.
// As with the LCD, one slow synchronous driver call can then miss a deadline.
void fallback(){
 if(!task && pending() && (int32_t)(nextSample-micros())>=5500)pump();
}
} // namespace Tx
