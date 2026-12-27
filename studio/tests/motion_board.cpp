// Host build only. Exercise the CURRENT project's sketch against its mock headers.
// No board access. This test owns simulated time, serial output and QMC registers.
#include <cstdio>
#include <cstdlib>
#include <string>
#include <cmath>
#include <cstdint>
#include <cstring>
#define VS_MOTION_HARNESS
#include "../../tools/m8/raw_firmware.cpp"

static std::string reply;
static int checks=0;
static void require_check(bool pass,const char *what){
  ++checks;
  if(!pass){std::fprintf(stderr,"FAIL %s | %.160s\n",what,reply.c_str());std::exit(2);}
}
static void feed(int z,int count=1,int mode=0){
  xyz[0]=510;xyz[1]=-270;xyz[2]=z;
  flag=mode==1?0:mode==2?-1:mode==3?3:5;
  for(int i=0;i<count;i++){
    nowUs+=10000;tick();
    if(!busy()){
      if(endPending){Probe::mailbox={23.25f,micros(),millis(),true};Probe::ready=true;}
      Probe::service();
    }
  }
  flag=5;
}
static std::string exchangeFrame(std::string frame){
  UartTest::resetOutput();
  handleAndDrain(&frame[0]);
  return reply=UartTest::output;
}
static std::string cmd(const std::string &op){
  return exchangeFrame("VS5|7|"+op);
}
static bool has(const std::string &op,const char* expected){
  return cmd(op).find(expected)!=std::string::npos;
}

#include <iostream>
static void advance(int ticks){
 for(int i=0;i<ticks;i++){
   double t=double(uint32_t(nowUs+10000-firstAt))/1e6;
   double d=t-9.8;
   double y=t<4?.05*cos(11*t):t<7?(t-4)/3:t<9.8?1+.015*sin(t*20):exp(-.42*d)*cos(d*11);
   feed(int(-15800-4500*y),1,n==165?1:n==1199?2:0);
 }
}
int main(int argc,char**){
#ifdef _WIN32
 _setmode(_fileno(stdout),_O_BINARY);
#endif
 simulateTx=true;regs[13]=255;setupAndDrain();
 feed(-15800,110);tempRead=true;temperature=23.25f;tempAt=millis();
 if(argc>1){
   std::string request;
   while(std::getline(std::cin,request)){
     if(request.find("|STATUS")!=std::string::npos && (busy()||endPending))
       advance(150);
     exchangeFrame(request);
     std::cout<<reply<<"#\n"<<std::flush;
   }
   return 0;
 }
 require_check(has("CAPS","MOTION1"),"capability");
 require_check(has("EQ","|EQ|"),"old static mode");
 require_check(has("MOTION|0|46","BAD_STRETCH_MM"),"invalid stroke");
 require_check(has("MOTION|0|12","ARMED"),"start");
 uint32_t id=captureId;
 advance(300);require_check(!strcmp(reason,"MOTION_REST"),"rest");
 advance(200);require_check(!strcmp(reason,"MOTION_PULL"),"pull");
 advance(350);require_check(!strcmp(reason,"MOTION_HOLD"),"pause");
 require_check(has("RESET","CAPTURE_BUSY"),"reset refused");
 advance(170);require_check(!strcmp(reason,"MOTION_GO"),"cue despite early departure");
 advance(300);require_check(!strcmp(reason,"MOTION_DECAY"),"decay");
 advance(1800);require_check(n==3000&&stage==DONE&&endPending==false,"whole record");
 require_check(record[165].valid==0&&record[1199].valid==2,"fault ticks");
 require_check(record[896].b[2]<-18000,"strong values retained");
 require_check(has("META","MOTION_DONE"),"tagged");
 require_check(has("GET|"+std::to_string(id)+"|0|40","|END|"),"download");
 require_check(has("MOTION|0|0","BUFFER_CHANGED")&&n==3000,"protect previous");
 require_check(has("MOTION|"+std::to_string(id)+"|0","ARMED"),"restart");
 advance(230);require_check(has("CANCEL","CANCELLED")&&n==230,"stop and keep");
 require_check(has("META","MOTION_STOP"),"stop tag");
 std::cout<<checks<<" mock firmware checks passed\n";
}
