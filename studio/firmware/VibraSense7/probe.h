#pragma once

// The Dallas driver can block even with asynchronous conversion (discovery,
// ROM search and scratchpad reads). Only this worker touches the OneWire bus.
namespace Probe {
constexpr uint32_t CONVERSION_MS=800, REFRESH_MS=1800, END_LIMIT_MS=1500;
struct Result {float value;uint32_t us,ms;bool read;};
portMUX_TYPE mux=portMUX_INITIALIZER_UNLOCKED;
Result mailbox={};
bool enabled=false,restart=true,ready=false; // protected by mux
bool started=false; // loop only
uint32_t finishedAt=0;

// No driver calls or waits under the lock. A call already underway can finish
// across a pause/resume, but its result cannot enter the next capture.
void pause(){
 portENTER_CRITICAL(&mux);
 enabled=false;restart=true;ready=false;
 portEXIT_CRITICAL(&mux);
 endPending=false; // RAW1 may interrupt a legacy post-run check.
}

void step(){
 static bool connected=false;
 static enum {DISCOVER, CONFIGURE, REQUEST, READ_TEMP, REST} action=DISCOVER;
 static uint32_t since=0;
 portENTER_CRITICAL(&mux);
 bool active=enabled,reset=restart;
 if(active)restart=false;
 portEXIT_CRITICAL(&mux);
 if(!active)return;
 if(reset)action=connected?REQUEST:DISCOVER;
 if(action==REST){
  if(uint32_t(millis()-since)<REFRESH_MS)return;
  action=connected?REQUEST:DISCOVER;
 }
 Result result={-999,0,0,false};
 if(action==DISCOVER){
  ds.begin();
  ds.setWaitForConversion(false);
  if(ds.getDS18Count()){action=CONFIGURE;return;}
 }else if(action==CONFIGURE){
  ds.setResolution(12);
  connected=true;action=REQUEST;return;
 }else if(action==REQUEST){
  ds.requestTemperatures();
  since=millis();action=READ_TEMP;return;
 }else{
  if(uint32_t(millis()-since)<CONVERSION_MS)return;
  float t=ds.getTempCByIndex(0);
  result.us=micros();result.read=true;
  if(isfinite(t)&&t>=-55&&t<=125&&t!=85.f)result.value=t;
  else connected=false; // Rediscover on the next cycle after a failed read.
 }
 result.ms=since=millis();action=REST;
 portENTER_CRITICAL(&mux);
 if(enabled&&!restart){mailbox=result;ready=true;}
 portEXIT_CRITICAL(&mux);
}
void worker(void*){
 for(;;){step();delay(10);}
}
void begin(){
 // Prefer the core opposite the Arduino loop. On a single core the loop
 // preempts this idle-priority task. Failure leaves temperature unavailable.
 const int core=(portNUM_PROCESSORS>1 && ARDUINO_RUNNING_CORE==0)?1:0;
 started=xTaskCreatePinnedToCore(worker,"DS18B20",4096,nullptr,tskIDLE_PRIORITY,nullptr,core)==pdPASS;
}
void afterCapture(){
 finishedAt=millis();tempEnd=-999;endPending=started;
}
void service(){
 if(!started)return;
 Result result;
 portENTER_CRITICAL(&mux);
 enabled=true;
 bool received=ready;
 if(received){result=mailbox;ready=false;}
 portEXIT_CRITICAL(&mux);
 if(endPending&&uint32_t(millis()-finishedAt)>=END_LIMIT_MS)endPending=false;
 if(!received)return;
 tempRead=result.read;tempReadUs=result.us;tempAt=result.ms;
 temperature=result.value;
 if(endPending){tempEnd=temperature;endPending=false;}
}
float recent(){
 return tempRead&&uint32_t(millis()-tempAt)<5000?temperature:-999;
}
} // namespace Probe
