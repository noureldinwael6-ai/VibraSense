// Called only on a command between ticks. Report peak age and fault age separately.
namespace HoldWindow {
char detail[104],metrics[80];
Sample saved[PRE];
unsigned long savedSeq=0;
void remember(unsigned long seq){
 for(int i=0;i<PRE;i++)saved[i]=ring[(rhead+i)%PRE];
 savedSeq=seq;
}

// Keep the untrimmed mean and sample SD. A single noisy low reading can
// inflate peak-to-peak range without moving the centre. Compare consecutive
// 100 ms means, the two halves, and local excursions separately.
bool moving(int axis,const Ref &ref,int lo,int hi){
 static_assert(PRE==80,"Revisit hold timing for another window length");
 float sd=ref.sd[axis],mean=ref.b[axis],low=32768,high=-32768;
 float half=0,lag=0,prev=0,energy=0,sum=0,tail=0;
 for(int i=0;i<PRE;i++){
   float d=ring[(rhead+i)%PRE].b[axis]-mean;
   lag+=d*prev;energy+=d*d;prev=d;
   half+=(i<40?d:-d);
   if(i>=PRE-3)tail+=d;
   sum+=d;
   if(i%10==9){
     low=fminf(low,sum/10);high=fmaxf(high,sum/10);sum=0;
   }
 }
 float drift=fabsf(half)/40;
 bool reject=sd>40 || mean-lo>145 || hi-mean>145 || hi-lo>220 ||
             high-low>fmaxf(40,1.6f*sd) || drift>fmaxf(20,.8f*sd) ||
             fabsf(tail/3)>fmaxf(45,2*sd) || fabsf(prev)>100 ||
             (sd>20 && fabsf(lag)>.70f*energy);
 if(reject||!metrics[0])
   snprintf(metrics,sizeof(metrics),"%c:%d:%d:%.2f:%.2f:%.2f","XYZ"[axis],lo,hi,sd,high-low,drift);
 return reject;
}
const char *inspect(Ref &out){
 out={};metrics[0]=0;
 int low[3]={32768,32768,32768}, high[3]={-32768,-32768,-32768};
 int peak=-1,axis=-1,overruns=0,priority=0;
 uint32_t now=micros(),peakAt=now,eventAt=now;
 const char *issue=nullptr;
 auto fault=[&](const char *code,int rank,uint32_t when){
   if(rank>=priority){issue=code;priority=rank;eventAt=when;}
 };
 if(rn<PRE)fault("WAIT_1_SECOND",1,now);
 uint32_t prev=0;
 for(int i=0;i<rn;i++){
   const Sample &s=ring[(rhead+PRE-rn+i)%PRE];
   if(i && (!uint32_t(s.t-prev)||uint32_t(s.t-prev)>45000))fault("WAIT_STABLE",2,s.t);
   prev=s.t;
   if(s.valid==2){fault("I2C_ERROR",5,s.t);continue;}
   if(s.status&4)overruns++;
   if(s.valid==0){fault("STALE",3,s.t);continue;}
   if(s.status&2)fault("OVERFLOW",6,s.t);
   for(int a=0;a<3;a++){
     int v=s.b[a];
     if(v==INT16_MIN||v==INT16_MAX)fault("DIGITAL_RAIL",7,s.t);
     if(abs(v)>=peak){peak=abs(v);axis=a;peakAt=s.t;}
     if(v<low[a])low[a]=v;
     if(v>high[a])high[a]=v;
     out.b[a]+=v;
   }
   if(s.valid==3 && !(s.status&2))fault("DIGITAL_RAIL",7,s.t);
 }
 if(rn && uint32_t(now-prev)>45000)fault("WAIT_STABLE",2,prev);
 if(!issue){
   int widest=0;
   for(int a=0;a<3;a++){
     out.b[a]/=PRE;
     float var=0;int excursion=-1;uint32_t at=now;
     for(int i=0;i<PRE;i++){
       const Sample &s=ring[(rhead+i)%PRE];
       float d=s.b[a]-out.b[a];var+=d*d;
       if(abs(int(s.b[a]))>=excursion){excursion=abs(int(s.b[a]));at=s.t;}
     }
     out.sd[a]=sqrtf(var/(PRE-1));
     if(out.sd[a]>out.sd[widest]){widest=a;if(!issue)metrics[0]=0;}
     if(!issue&&moving(a,out,low[a],high[a])){
       axis=a;peak=excursion;peakAt=at;fault("HOLD_STILL",4,at);
     }
   }
 }
 out.ok=!issue;
 const Sample &last=ring[(rhead+PRE-1)%PRE];
 char current[12]="NA";
 if(rn&&axis>=0&&last.valid==1)snprintf(current,sizeof(current),"%d",int(last.b[axis]));
 snprintf(detail,sizeof(detail),"%s:%c:%s:%d:%lu:%lu:%d:%d",
          issue?issue:peak>=18000?"FIELD_ADVISORY":"READY",axis<0?'-':"XYZ"[axis],current,peak,
          (unsigned long)(uint32_t(now-peakAt)/1000),(unsigned long)(uint32_t(now-eventAt)/1000),rn,overruns);
 return issue?detail:nullptr;
}
}
