// Deterministic task interleaving. The actual loop runs while the simulated
// UART driver is stalled. No wall-clock throughput or RTOS timing is inferred.
#ifdef NDEBUG
#error Serial checks require enabled assertions
#endif
static bool canStart=true,canStartTx=true,notified=false,pumping=false;
int xTaskCreatePinnedToCore(void(*entry)(void*),const char*,uint32_t,void*,int priority,TaskHandle_t *task,int core){
 assert(priority==tskIDLE_PRIORITY && core!=ARDUINO_RUNNING_CORE);
 if(entry==Probe::worker)return canStart?pdPASS:0;
 assert(entry==Tx::worker && task);
 if(!canStartTx)return 0;
 *task=&notified;return pdPASS;
}
void xTaskNotifyGive(TaskHandle_t task){
 assert(task==&notified && !notified && !pumping && Tx::pending());
 notified=true;
}
uint32_t ulTaskNotifyTake(int clear,uint32_t wait){
 assert(clear==pdTRUE && wait==portMAX_DELAY && notified);
 notified=false;return 1;
}
static void driveTx(){
 if(!pumping)ulTaskNotifyTake(pdTRUE,portMAX_DELAY);
 pumping=!Tx::pump();
 assert(pumping==Tx::pending());
}
static void drainTx(){while(Tx::pending())driveTx();}
static void setupAndDrain(){setup();drainTx();}
static void handleAndDrain(char *cmd){assert(!Tx::pending());handle(cmd);drainTx();}

namespace UartTest {
char input[512]={},output[8192]={};
size_t pos=0,used=0,accept=5;
int room=7,costMs=0,stallMs=0,calls=0;
void feed(const char *cmd){
 assert(!input[pos] && strlen(cmd)<sizeof(input));
 strcpy(input,cmd);pos=0;
}
void resetOutput(){assert(!Tx::pending());used=0;output[0]=0;}
void pass(){
 uint32_t before=micros();
 loop();
 assert(uint32_t(micros()-before)==1000 && uint32_t(micros()-live.t)<=INTERVAL_US);
}
void step(){
 pass();
 if(Tx::task && Tx::pending())driveTx();
}
void run(int ms){
 uint64_t until=nowUs+1000ULL*ms;
 while(nowUs<until)step();
}
void finishReply(){
 uint64_t deadline=nowUs+4000000;
 while(input[pos]||Tx::pending()){
  assert(nowUs<deadline);
  step();
 }
}
void request(const char *cmd){resetOutput();feed(cmd);finishReply();}
void raw(const char *verb,unsigned ack=0){
 resetOutput();
 char cmd[96];
 int at=snprintf(cmd,sizeof(cmd),"VS5|77|RAW1|%s|31|1|%u",verb,ack);
 snprintf(cmd+at,sizeof(cmd)-at,"|%08lx\n",(unsigned long)fnv(2166136261UL,cmd));
 feed(cmd);pass(); // Dispatch, but leave the worker asleep.
 assert(Tx::pending() && notified && !used);
}
}
int SerialShim::available(){assert(!Tx::pending());return UartTest::input[UartTest::pos]!=0;}
int SerialShim::read(){assert(available());return UartTest::input[UartTest::pos++];}
int SerialShim::availableForWrite(){assert(!Tx::mux.held);return UartTest::room;}
size_t SerialShim::write(const uint8_t *buf,size_t count){
 using namespace UartTest;
 assert(!Tx::mux.held && room>0 && count>0 && count<=(size_t)room && count<=64);
 if(count>accept)count=accept;
 if(!simulateTx)return fwrite(buf,1,count,stdout);
 ++calls;
 int ms=costMs+stallMs;stallMs=0;
 if(ms)assert(Tx::task && Tx::pending());
 while(ms-->0)pass();
 assert(used+count<sizeof(output));
 memcpy(output+used,buf,count);used+=count;output[used]=0;
 return count;
}

namespace UartTest {
void checkLegacy(){
 room=0;
 feed("VS5|1|HELLO\r\n");
 run(40);
 assert(!calls && !used && !pos && rn>=4);
 room=128;accept=0;run(3);
 assert(calls==3 && !used && !pos);
 accept=5;costMs=3;stallMs=25;finishReply();
 assert(!strcmp(output,"VIBRASENSE5 READY 115200\r\nVS5|1|HELLO|5.1|QMC5883L|100|1|1|IDLE\n"));
 puts("PASS zero room, zero progress, partial writes, 25 ms extra driver stall and ordered startup/HELLO");
 run(850);request("VS5|2|EQ\n");assert(eq.ok && strstr(output,"\r\n"));
 xyz[0]=1500;run(850);request("VS5|3|STRETCH|12\n");assert(held.ok);
 run(850);
 room=0;resetOutput();feed("VS5|4|ARM\nVS5|5|STATUS\nVS5|6|RESET\n");
 run(650);assert(stage==ARMED && cueShown && !used);
 xyz[0]=100;run(80);
 assert(stage==RECORDING);
 room=9;stallMs=35;finishReply();
 assert(strstr(output,"VS5|4|ARMED|31\nVS5|5|STATUS|RECORDING|31|")==output);
 assert(strstr(output,"\nVS5|6|ERR|CAPTURE_BUSY\n") && stage==RECORDING);
 request("VS5|7|CANCEL\n");
 assert(stage==DONE && n>PRE+70 && !strcmp(output,"VS5|7|OK|CANCELLED\n"));
 for(int i=1;i<n;i++)assert(record[i].t-record[i-1].t==INTERVAL_US);
 printf("PASS blocked ARM, release, STATUS, busy rejection and CANCEL, %d legacy intervals of 10000 us\n",n-1);

 char expected[5000]={},row[100];
 size_t len=0;
 uint32_t hash=2166136261UL;
 for(int i=0;i<40;i++){
  snprintf(row,sizeof(row),"%d,%d,1500,400,500,1,1\n",i,i*10000);
  hash=fnv(hash,row);
  len+=snprintf(expected+len,sizeof(expected)-len,"VS5|8|DATA|31|%s",row);
 }
 snprintf(expected+len,sizeof(expected)-len,"VS5|8|END|31|0|40|%08lx\nVS5|9|OK|RESET\n",(unsigned long)hash);
 resetOutput();feed("VS5|8|GET|31|0|40\nVS5|9|RESET\n");
 room=17;accept=7;costMs=2;run(100);
 assert(used>0 && stage==DONE);
 size_t prefix=used;
 room=0;run(120);assert(used==prefix && stage==DONE);
 room=17;finishReply();
 assert(!strcmp(output,expected) && stage==IDLE);
 puts("PASS all 40 legacy GET rows and END checksum survive a mid-block pause before queued RESET");
}
void checkFrame(const char *kind,const char *state,unsigned base,unsigned tail,unsigned rows){
 char expected[800];
 size_t len=snprintf(expected,sizeof(expected),"VS5|77|%s|31|1|%s|%u|%u|",kind,state,base,tail);
 for(unsigned i=base;i<base+rows;i++){
  const Sample &s=Raw1::retained[i%CAP];
  assert(s.b[0]==-32768 && s.b[1]==32767 && s.b[2]==-9 && s.status==5 && s.valid==3);
  len+=snprintf(expected+len,sizeof(expected)-len,"%08lx80007ffffff70503%s",
                (unsigned long)s.t,!strcmp(kind,"EVID1")?"06":"");
 }
 snprintf(expected+len,sizeof(expected)-len,"|%08lx\n",(unsigned long)fnv(2166136261UL,expected));
 assert(!strcmp(expected,output));
}
void checkRaw(){
 xyz[0]=-32768;xyz[1]=32767;xyz[2]=-9;flag=5;
 room=0;raw("START");run(320);
 assert(Raw1::phase==Raw1::LIVE && Raw1::tail>=31 && !used);
 room=128;accept=9;costMs=3;finishReply();
 checkFrame("RAW1","LIVE|RUN",0,0,0);
 raw("PULL");unsigned frozen=Raw1::tail;
 stallMs=27;finishReply();
 checkFrame("RAW1","LIVE|RUN",0,frozen,24);
 assert(Raw1::tail>frozen && Raw1::base==0 && Raw1::offered==24);
 puts("PASS RAW1 full 24-row frame and checksum under slow partial writes while acquisition advances");

 raw("EVID1");frozen=Raw1::tail;
 run(50);size_t prefix=used;
 assert(prefix>0 && prefix<624);
 accept=0;run(20);assert(used==prefix);
 room=0;int before=calls;
 run(33000);
 assert(used==prefix && calls==before && Raw1::phase==Raw1::STOPPED && Raw1::base==0 && Raw1::tail==CAP);
 room=32;accept=6;costMs=1;finishReply();
 checkFrame("EVID1","LIVE|RUN",0,frozen,24);
 assert(Raw1::retained[CAP-1].t<Raw1::retained[0].t);
 for(int i=1;i<CAP;i++)assert(uint32_t(Raw1::retained[i].t-Raw1::retained[i-1].t)==INTERVAL_US);
 puts("PASS EVID1 in flight across 33 s blocked output, 3199 intervals of 10000 us across rollover, FULL at 3200 unacknowledged rows");
 raw("EVID1");finishReply();checkFrame("EVID1","STOPPED|FULL",0,CAP,24);
 raw("PULL",25);finishReply();
 assert(!strcmp(output,"VS5|77|ERR|RAW_ACK_RANGE\n") && Raw1::base==0);
 raw("PULL",24);finishReply();checkFrame("RAW1","STOPPED|FULL",24,CAP,24);
 assert(Raw1::base==24 && Raw1::tail==CAP);
 puts("PASS exact EVID1 replay, over-ACK rejected and subsequent bounded ACK advances only the acknowledged prefix");
}
}
static int checkTx(){
 using namespace UartTest;
 simulateTx=true;nowUs=uint64_t(UINT32_MAX)-12000000;
 regs[13]=255;flag=1;xyz[0]=100;xyz[1]=400;xyz[2]=500;
 setup();assert(Tx::task && notified);
 checkLegacy();checkRaw();
 resetOutput();canStartTx=false;Tx::begin();assert(!Tx::task);
 room=0;costMs=0;run(30);assert(!used);
 room=4;nextSample=micros()+1500;pass();assert(!used);
 finishReply();assert(!strcmp(output,"VIBRASENSE5 READY 115200\r\n"));
 request("VS5|10|RESET\n");assert(!strcmp(output,"VS5|10|ERR|RAW_BUFFER_PROTECTED\n"));
 puts("PASS worker allocation failure falls back to deadline-aware polling and preserves the RAW1 buffer");
 return 0;
}
