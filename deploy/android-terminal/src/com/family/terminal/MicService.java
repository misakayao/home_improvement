package com.family.terminal;
import android.app.*;import android.os.*;import android.content.*;import android.media.*;
public class MicService extends Service {
 public static volatile String status="未开启麦克风";public static volatile int segments=0;public static volatile double level=0;public static volatile boolean running=false;
 private volatile boolean alive=false;private Thread thread;private PowerManager.WakeLock wake;private AudioRecord recorder;
 public IBinder onBind(Intent i){return null;}
 public int onStartCommand(Intent i,int flags,int id){
  if(i!=null&&"STOP".equals(i.getAction())){getSharedPreferences("voice",0).edit().putBoolean("auto_record",false).apply();stopSelf();return START_NOT_STICKY;}
  if(alive)return START_NOT_STICKY;
  NotificationManager nm=(NotificationManager)getSystemService(NOTIFICATION_SERVICE);
  if(Build.VERSION.SDK_INT>=26)nm.createNotificationChannel(new NotificationChannel("mic","家庭终端收音状态",NotificationManager.IMPORTANCE_LOW));
  PendingIntent open=PendingIntent.getActivity(this,0,new Intent(this,MainActivity.class),PendingIntent.FLAG_UPDATE_CURRENT|PendingIntent.FLAG_IMMUTABLE);
  PendingIntent stop=PendingIntent.getService(this,1,new Intent(this,MicService.class).setAction("STOP"),PendingIntent.FLAG_UPDATE_CURRENT|PendingIntent.FLAG_IMMUTABLE);
  Notification.Builder b=Build.VERSION.SDK_INT>=26?new Notification.Builder(this,"mic"):new Notification.Builder(this);
  startForeground(1,b.setSmallIcon(android.R.drawable.ic_btn_speak_now).setContentTitle("家庭终端：持续收音已开启").setContentText("停顿后发送本机后台识别；点击停止结束收音").setContentIntent(open).addAction(android.R.drawable.ic_media_pause,"停止收音",stop).setOngoing(true).build());
  alive=true;running=true;status="正在初始化麦克风";
  wake=((PowerManager)getSystemService(POWER_SERVICE)).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK,"family:mic-test");wake.acquire();
  thread=new Thread(()->capture(),"family-mic");thread.start();return START_NOT_STICKY;
 }
 private void capture(){
  Detector d=new Detector();d.listener=pcm->{try{VoicePipeline.submit(this,Detector.wav(pcm));}catch(Exception e){VoicePipeline.status="音频打包失败";}};AudioRecord audio=null;
  try{
   int min=AudioRecord.getMinBufferSize(16000,AudioFormat.CHANNEL_IN_MONO,AudioFormat.ENCODING_PCM_16BIT);
   if(min<=0)throw new IllegalStateException("设备不支持16kHz录音");
   audio=new AudioRecord(MediaRecorder.AudioSource.MIC,16000,AudioFormat.CHANNEL_IN_MONO,AudioFormat.ENCODING_PCM_16BIT,Math.max(min,6400));recorder=audio;
   if(audio.getState()!=AudioRecord.STATE_INITIALIZED)throw new IllegalStateException("麦克风初始化失败");
   audio.startRecording();if(audio.getRecordingState()!=AudioRecord.RECORDSTATE_RECORDING)throw new IllegalStateException("未进入录音状态");
   short[] frame=new short[320];long last=0;
   while(alive){int n=audio.read(frame,0,frame.length);if(n<=0){if(!alive)break;throw new IllegalStateException("麦克风读取异常 "+n);}
    d.feed(frame,n);segments=d.segments;level=d.rms;
    if(System.currentTimeMillis()-last>200){status=d.active?"检测到声音 · 正在分段":"等待说话 · 麦克风检测中";last=System.currentTimeMillis();}
   }
  }catch(Exception e){status="检测已结束："+e.getClass().getSimpleName()+" "+e.getMessage();}
  finally{if(audio!=null){try{audio.stop();}catch(Exception e){}audio.release();}recorder=null;running=false;alive=false;stopSelf();}
 }
 public void onDestroy(){alive=false;running=false;if(recorder!=null)try{recorder.stop();}catch(Exception e){}if(wake!=null&&wake.isHeld())wake.release();if(!status.startsWith("检测已结束"))status="已停止收音";level=0;stopForeground(true);super.onDestroy();}
}
