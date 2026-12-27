// Desktop-only checks against the actual sketch loop. No wall-clock assumptions.
#include <assert.h>
#ifdef NDEBUG
#error LCD checks require enabled assertions
#endif

static void runLcdLoop(uint32_t duration){
 uint32_t start=nowUs;
 while(uint32_t(nowUs-start)<duration){
  int before=lcdOps;
  loop();
  assert(lcdOps-before<=1);
 }
}

static int checkLcd(){
 simulateLcd=true;
 regs[13]=255;flag=1;
 xyz[0]=100;xyz[1]=400;xyz[2]=500;
 setupAndDrain();
 assert(sensorOK && lcdOK && lcdOps==0);
 show("Obsolete","Superseded");
 show("Ready","Latest");
 assert(lcdOps==0);
 runLcdLoop(250000); // Includes micros() rollover.
 assert(!strcmp(screen[0],"Ready           ") && !strcmp(screen[1],"Latest          "));
 assert(lcdOps==34);
 show("Ready","Latest");
 runLcdLoop(10000);
 assert(lcdOps==34);
 show("Latest","Ready");
 nextSample=nowUs+1500;
 loop();
 assert(lcdOps==34);
 puts("PASS newest screen only, padded lines, no redundant writes, near-deadline deferral and clock wrap");

 runLcdLoop(900000);
 char eqCmd[]="VS5|1|EQ";
 handleAndDrain(eqCmd);
 assert(eq.ok);
 xyz[0]=1500;
 runLcdLoop(900000);
 char holdCmd[]="VS5|2|STRETCH|12";
 handleAndDrain(holdCmd);
 assert(held.ok);
 runLcdLoop(900000);
 int before=lcdOps;
 char armCmd[]="VS5|3|ARM";
 handleAndDrain(armCmd);
 assert(stage==ARMED && lcdOps==before);
 runLcdLoop(300000);
 assert(!strcmp(screen[0],"Wait            "));
 runLcdLoop(500000);
 assert(cueShown && !strcmp(screen[0],"Release now     "));
 xyz[0]=100;
 runLcdLoop(400000);
 assert(stage==RECORDING && !strcmp(screen[0],"Capturing       "));
 assert(!strcmp(screen[1],"Keep clear      ") && lcdOK);
 assert(n>=PRE+119);
 for(int i=1;i<n;i++)assert(record[i].t-record[i-1].t==INTERVAL_US);
 printf("PASS simulated 3000 us per LCD operation, EQ, hold, wait, release and capture, %d intervals of %lu us\n",
        n-1,(unsigned long)INTERVAL_US);

 before=lcdOps;
 finish("COMPLETE");
 assert(lcdOps==before);
 Raw1::phase=Raw1::LIVE;
 runLcdLoop(50000);
 assert(lcdOps==before && Raw1::tail>=4);
 Raw1::phase=Raw1::EMPTY;
 runLcdLoop(250000);
 assert(!strcmp(screen[0],"Capture saved   "));
 puts("PASS completion queued, RAW1 display suppression and post-stream refresh");

 lcdCostUs=21000;
 show("Delayed","Driver");
 before=lcdOps;
 runLcdLoop(150000);
 assert(!lcdOK && lcdOps==before+1 && uint32_t(nowUs-live.t)<=INTERVAL_US);
 show("Missing LCD","Skip");
 runLcdLoop(30000);
 assert(lcdOps==before+1);
 puts("PASS single 21000 us overrun disables further LCD traffic, magnetic sampling continues");
 return 0;
}
