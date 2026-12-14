// Reduce fill cost only during sustained motion. Restore full resolution after settling.
export function frameBudget(){
 let last=-Infinity,start=0,count=0,scale=1;
 return (time,moving,locked=false)=>{
   if(locked||time-last>230){start=time;count=0;scale=1}
   if(moving&&!locked){
     last=time;count++;
     if(time-start>=650){
       const ms=(time-start)/Math.max(1,count-1);
       if(ms>24)scale=Math.max(.65,scale-.175);
       else if(ms<15)scale=Math.min(1,scale+.175);
       start=time;count=1;
     }
   }
   return scale;
 };
}
