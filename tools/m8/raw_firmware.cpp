// Desktop-only serial harness. Include the actual sketch, stub only peripherals and the clock.
#include "../../studio/firmware/VibraSense7/VibraSense7.ino"
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

WireShim Wire;
SerialShim Serial;
static uint64_t nowUs=0xffff0000;
uint32_t micros(){return nowUs;}
uint32_t millis(){return nowUs/1000;}
static bool simulateLcd=false,simulateProbe=false,simulateTx=false;
void delay(unsigned long ms){if(simulateLcd||simulateProbe||simulateTx)nowUs+=1000*ms;}
#ifdef VS_MOTION_HARNESS
uint32_t esp_random(){static uint32_t id=700;return ++id;}
#else
uint32_t esp_random(){return 31;}
#endif
void SerialShim::begin(unsigned long){}
void WireShim::begin(int,int){}
void WireShim::setClock(uint32_t){}
void WireShim::setTimeOut(uint16_t){}
static int reg,step,flag=5,nbytes=6,xyz[]={-32768,32767,-9};
static uint8_t regs[256]={};
void WireShim::beginTransmission(uint8_t){step=0;}
size_t WireShim::write(uint8_t b){
 if(!step++)reg=b;
 else regs[reg]=(reg==10&&b==128)?0:b;
 return 1;
}
uint8_t WireShim::endTransmission(bool){return 0;}
static int offset;
uint8_t WireShim::requestFrom(uint8_t,uint8_t count){
 offset=0;if(reg==6&&flag<0)return 0;
 return reg==0&&count==6?nbytes:count;
}
int WireShim::read(){
 if(reg==6)return flag;
 if(reg!=0)return regs[reg];
 int byte=offset++;
 return ((uint16_t)xyz[byte/2]>>(8*(byte%2)))&255;
}
LiquidCrystal_I2C::LiquidCrystal_I2C(int,int,int){}
void LiquidCrystal_I2C::init(){}
void LiquidCrystal_I2C::backlight(){}
static char screen[2][17]={};
static int column,lineNumber,lcdOps;
static uint32_t lcdCostUs=3000;
void LiquidCrystal_I2C::setCursor(int col,int row){
 if(!simulateLcd)return;
 column=col;lineNumber=row;
 ++lcdOps;nowUs+=lcdCostUs;
}
void LiquidCrystal_I2C::print(const char *text){
 if(!simulateLcd)return;
 while(*text && column<16){
  screen[lineNumber][column++]=*text++;
  ++lcdOps;nowUs+=lcdCostUs;
 }
}
OneWire::OneWire(int){}
DallasTemperature::DallasTemperature(OneWire*){}

#include "tx_check.h"
#include "lcd_check.h"
#include "probe_check.h"

#ifndef VS_MOTION_HARNESS
int main(int argc,char **argv){
#ifdef _WIN32
 // Keep the sketch's LF and CRLF bytes intact through the Windows pipe.
 if(_setmode(_fileno(stdout),_O_BINARY)==-1)return 1;
#endif
 if(argc==2 && !strcmp(argv[1],"--check-tx"))return checkTx();
 if(argc==2 && !strcmp(argv[1],"--check-lcd"))return checkLcd();
 if(argc==2 && !strcmp(argv[1],"--check-probe"))return checkProbe();
 regs[13]=argc>1?atoi(argv[1]):255;
 setupAndDrain();
 temperature=23.0625f;tempRead=true;tempAt=millis()-12;tempReadUs=micros()-12345;
 char line[160];
 while(fgets(line,sizeof(line),stdin)){
  line[strcspn(line,"\r\n")]=0;
  if(line[0]=='!'){
   int ticks=atoi(line+1);
   for(int i=0;i<ticks;i++){
    nowUs+=10000;tick();
    // As in loop(), let an absent end probe time out after a capture.
    if(!busy() && !Raw1::pending())Probe::service();
   }
  }else if(line[0]=='?'){
   sscanf(line+1,"%d %d %d %d %d",&flag,&nbytes,&xyz[0],&xyz[1],&xyz[2]);
  }else if(line[0]=='@'){
   // Desktop fixture only. Timestamp a fresh 20 C probe sample between captures.
   nowUs+=1000;temperature=20.f;tempRead=true;tempAt=millis();tempReadUs=micros();
  }else if(line[0]=='#'){
   regs[9]=atoi(line+1);
  }else handleAndDrain(line);
  puts("~");fflush(stdout);
 }
 return 0;
}
#endif
