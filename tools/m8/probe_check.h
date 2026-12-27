// Drive worker steps explicitly. During a simulated driver call only the
// acquisition loop runs. No OS scheduler or physical bus timing is simulated.
static bool present=false,asyncConversion=false,startDuringRead=false;
static int searches=0,requests=0,reads=0;
static float probeValue=-127;

static void runProbeLoop(int ms){
 assert(!Probe::mux.held);
 for(int i=0;i<ms;i++){
  uint32_t before=micros();
  loop();
  assert(uint32_t(micros()-before)==1000 && uint32_t(micros()-live.t)<=INTERVAL_US);
 }
}
static void rawOp(const char *verb,unsigned ack=0){
 char cmd[100];
 int len=snprintf(cmd,sizeof(cmd),"VS5|9|RAW1|%s|31|1|%u",verb,ack);
 snprintf(cmd+len,sizeof(cmd)-len,"|%08lx",(unsigned long)fnv(2166136261UL,cmd));
 handleAndDrain(cmd);
}
void DallasTemperature::begin(){++searches;runProbeLoop(150);}
unsigned char DallasTemperature::getDS18Count(){return present?1:0;}
void DallasTemperature::setWaitForConversion(bool wait){asyncConversion=!wait;}
void DallasTemperature::setResolution(int resolution){assert(resolution==12 && present);}
void DallasTemperature::requestTemperatures(){
 assert(asyncConversion);++requests;runProbeLoop(8);
}
float DallasTemperature::getTempCByIndex(int index){
 assert(index==0);++reads;runProbeLoop(35);
 if(startDuringRead){startDuringRead=false;rawOp("START");}
 return probeValue;
}
static void checkWindow(){
 assert(rn==PRE);
 for(int i=1;i<rn;i++){
  const auto &s=ring[(rhead+i)%PRE];
  assert(s.valid==1 && uint32_t(s.t-ring[(rhead+i-1)%PRE].t)==INTERVAL_US);
 }
}
static int checkProbe(){
 simulateProbe=true;
 nowUs=(uint64_t(UINT32_MAX)-3500)*1000;
 regs[13]=255;flag=1;
 xyz[0]=100;xyz[1]=400;xyz[2]=500;
 canStart=false;setupAndDrain();Probe::afterCapture();runProbeLoop(900);
 assert(!Probe::started && !endPending && tempEnd==-999 && Probe::recent()==-999);
 checkWindow();
 puts("PASS worker creation failure leaves magnetic references available and post-run temperature unavailable");
 canStart=true;Probe::begin();
 assert(Probe::started && searches==0 && sensorOK && regs[9]==0x1d);
 loop();Probe::step();loop();
 assert(searches==1 && !tempRead && !tempReadUs && Probe::recent()==-999);
 runProbeLoop(1700);Probe::step();
 assert(searches==1 && requests==0 && reads==0);
 checkWindow();
 puts("PASS missing probe, no fabricated reading, bounded rediscovery and magnetic references available");

 present=true;probeValue=23.0625f;
 runProbeLoop(100);Probe::step();Probe::step();Probe::step();
 assert(searches==2 && requests==1 && millis()>UINT32_MAX-800);
 runProbeLoop(799);Probe::step();assert(reads==0);
 runProbeLoop(1);Probe::step();
 uint32_t first=micros();
 assert(reads==1 && !tempRead && millis()<800);
 runProbeLoop(3);
 assert(tempRead && tempReadUs==first && Probe::recent()==probeValue);
 checkWindow();
 puts("PASS asynchronous 800 ms conversion across rollover, read completion timestamp, 150/8/35 ms simulated discovery/request/read delays");

 runProbeLoop(1800);Probe::step();runProbeLoop(800);
 startDuringRead=true;probeValue=24;
 Probe::step();
 assert(Raw1::phase==Raw1::LIVE && Raw1::frozen.thermTime==first && Raw1::frozen.temp==23.0625f);
 runProbeLoop(60);Probe::step();
 assert(Raw1::tail==6 && tempReadUs==first && temperature==23.0625f);
 rawOp("STOP");runProbeLoop(900);Probe::step();
 assert(requests==2 && reads==2 && Raw1::phase==Raw1::STOPPED);
 rawOp("PULL");rawOp("CLOSE",Raw1::tail);
 loop();Probe::step();
 assert(Raw1::phase==Raw1::SAVED && requests==3 && reads==2 && tempReadUs==first);
 runProbeLoop(800);Probe::step();loop();
 assert(Probe::recent()==24 && tempReadUs!=first && Raw1::frozen.thermTime==first);
 puts("PASS RAW1 start during read discards late result, protects pre-run evidence through STOP, fresh conversion after CLOSE");

 checkWindow();
 char eqCmd[]="VS5|1|EQ",holdCmd[]="VS5|2|STRETCH|12",armCmd[]="VS5|3|ARM",cancelCmd[]="VS5|4|CANCEL";
 handleAndDrain(eqCmd);assert(eq.ok);
 xyz[0]=1500;runProbeLoop(900);handleAndDrain(holdCmd);assert(held.ok);
 runProbeLoop(900);Probe::step();assert(requests==4);
 handleAndDrain(armCmd);assert(stage==ARMED && tempStart==24);
 runProbeLoop(900);Probe::step();assert(cueShown);
 xyz[0]=100;runProbeLoop(200);Probe::step();
 assert(stage==RECORDING && reads==3 && requests==4 && n>PRE+100);
 for(int i=1;i<n;i++)assert(record[i].t-record[i-1].t==INTERVAL_US);
 handleAndDrain(cancelCmd);assert(stage==DONE && endPending);
 probeValue=-127;
 loop();Probe::step();assert(requests==5);
 runProbeLoop(800);Probe::step();loop();
 assert(!endPending && tempEnd==-999 && tempRead && temperature==-999 && tempReadUs==micros()-1000);
 printf("PASS no new probe operations while armed or recording, %d intervals of 10000 us, disconnected post-run probe clears pending status\n",n-1);

 Probe::pause();Probe::afterCapture();present=false;
 loop();Probe::step();loop();
 assert(!endPending && tempEnd==-999 && !tempRead && tempReadUs==0);
 present=true;
 const float values[]={85.f,NAN,21.5f};
 for(float value : values){
  Probe::pause();Probe::afterCapture();probeValue=value;
  loop();Probe::step();Probe::step();Probe::step();
  runProbeLoop(800);Probe::step();loop();
  assert(!endPending && tempRead && tempEnd==(value==21.5f?value:-999));
 }
 puts("PASS absent end probe, invalid 85 C and nonfinite readings stay unavailable, valid post-run result recovers");

 Probe::pause();Probe::afterCapture();runProbeLoop(1501);
 assert(!endPending && tempEnd==-999);
 runProbeLoop(3500);assert(Probe::recent()==-999);
 Probe::step();runProbeLoop(800);Probe::step();loop();
 assert(Probe::recent()==21.5f && tempEnd==-999);
 assert(sensorOK && regs[9]==0x1d);
 puts("PASS stalled worker releases post-run wait, stale status expires and late reading cannot replace end value");
 return 0;
}
