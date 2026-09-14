// Bounded energy endpoint detector, not speaker identification. 16 kHz mono frames.
(function(root){
class Segmenter {
  constructor({silence=2,threshold=.018,onSegment=()=>{},onState=()=>{}}={}) {
    this.silence=silence;this.threshold=threshold;this.onSegment=onSegment;this.onState=onState;this.reset();
  }
  reset(){this.pre=[];this.frames=[];this.active=false;this.quiet=0;this.voiced=0;this.total=0;this.attack=0;}
  push(frame){
    const f=new Float32Array(frame),dt=f.length/16000;
    const rms=Math.sqrt(f.reduce((s,x)=>s+x*x,0)/f.length),speech=rms>=this.threshold;
    if(!this.active){
      this.pre.push(f);while(this.pre.reduce((s,x)=>s+x.length,0)>8000)this.pre.shift();
      this.attack=speech?this.attack+dt:0;
      if(this.attack<.12)return;
      this.active=true;this.frames=this.pre;this.pre=[];this.voiced=this.attack;
      this.total=this.frames.reduce((s,x)=>s+x.length,0)/16000;this.onState('正在收音');
    }else {this.frames.push(f);this.total+=dt;if(speech)this.voiced+=dt;}
    this.quiet=speech?0:this.quiet+dt;
    if(this.quiet>=this.silence||this.total>=30)this.flush();
  }
  flush(){
    if(this.active&&this.voiced>=.25){
      const samples=new Float32Array(this.frames.reduce((s,x)=>s+x.length,0));let offset=0;
      for(const f of this.frames){samples.set(f,offset);offset+=f.length;}
      this.onSegment(samples);
    }
    this.reset();this.onState('等待说话');
  }
}
function wav(samples){
 const b=new ArrayBuffer(44+samples.length*2),v=new DataView(b);
 const str=(at,s)=>[...s].forEach((c,i)=>v.setUint8(at+i,c.charCodeAt(0)));
 str(0,'RIFF');v.setUint32(4,36+samples.length*2,true);str(8,'WAVE');str(12,'fmt ');
 v.setUint32(16,16,true);v.setUint16(20,1,true);v.setUint16(22,1,true);v.setUint32(24,16000,true);
 v.setUint32(28,32000,true);v.setUint16(32,2,true);v.setUint16(34,16,true);str(36,'data');v.setUint32(40,samples.length*2,true);
 samples.forEach((x,i)=>v.setInt16(44+i*2,Math.round(Math.max(-1,Math.min(1,x))*32767),true));return b;
}
root.RecordingVAD={Segmenter,wav};if(typeof module!=='undefined')module.exports=root.RecordingVAD;
})(globalThis);
