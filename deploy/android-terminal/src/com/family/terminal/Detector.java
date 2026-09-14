package com.family.terminal;
import java.io.*;
public final class Detector {
 public interface Listener{void segment(byte[] pcm);}
 public int segments=0;public boolean active=false;public double quiet=0,voice=0,total=0,attack=0,rms=0;
 public Listener listener;private short[] pre=new short[8000];private int pos=0,count=0;private ByteArrayOutputStream clip=new ByteArrayOutputStream();
 private void sample(short x){clip.write(x&255);clip.write((x>>8)&255);}
 public void feed(short[] data,int n){
  double sum=0;for(int i=0;i<n;i++)sum+=(double)data[i]*data[i];rms=Math.sqrt(sum/n)/32768.;double dt=n/16000.;boolean sound=rms>.018;
  if(!active){for(int i=0;i<n;i++){pre[pos]=data[i];pos=(pos+1)%pre.length;count=Math.min(count+1,pre.length);}attack=sound?attack+dt:0;if(attack<.12)return;
   active=true;voice=attack;total=count/16000.;quiet=0;clip.reset();for(int i=0;i<count;i++)sample(pre[(pos-count+i+pre.length)%pre.length]);count=pos=0;
  }else{for(int i=0;i<n;i++)sample(data[i]);total+=dt;if(sound)voice+=dt;}
  quiet=sound?0:quiet+dt;
  if(quiet>=2||total>=30){if(voice>=.25){segments++;if(listener!=null)listener.segment(clip.toByteArray());}clip.reset();active=false;attack=voice=total=quiet=0;}
 }
 public static byte[] wav(byte[] pcm)throws Exception{ByteArrayOutputStream b=new ByteArrayOutputStream();DataOutputStream d=new DataOutputStream(b);d.writeBytes("RIFF");le(d,36+pcm.length);d.writeBytes("WAVEfmt ");le(d,16);d.write(new byte[]{1,0,1,0});le(d,16000);le(d,32000);d.write(new byte[]{2,0,16,0});d.writeBytes("data");le(d,pcm.length);d.write(pcm);return b.toByteArray();}
 private static void le(DataOutputStream d,int n)throws Exception{d.write(n&255);d.write(n>>8&255);d.write(n>>16&255);d.write(n>>24&255);}
}
