class Capture extends AudioWorkletProcessor {
 constructor(){super();this.buffer=new Float32Array(320);this.n=0;this.sum=0;this.count=0;this.phase=0;}
 process(inputs){
  const data=inputs[0]?.[0];if(!data)return true;
  for(const sample of data){
   this.sum+=sample;this.count++;this.phase+=16000;
   if(this.phase>=sampleRate){this.phase-=sampleRate;this.buffer[this.n++]=this.sum/this.count;this.sum=0;this.count=0;
    if(this.n===320){this.port.postMessage(this.buffer);this.buffer=new Float32Array(320);this.n=0;}
   }
  }return true;
 }
}
registerProcessor('family-capture',Capture);
