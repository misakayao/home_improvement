package com.family.terminal;
import android.app.*;import android.os.*;import android.Manifest;import android.content.pm.PackageManager;import android.media.*;import android.widget.*;import org.json.*;import java.io.*;import java.net.*;
/** Explicit short enrollment; never starts MicService or the task pipeline. */
public class VoiceEnrollActivity extends Activity {
 EditText name;CheckBox consent;TextView status;Button record;volatile boolean cancelled=false,busy=false;volatile AudioRecord audio;
 String base,family,session;
 void message(String s){runOnUiThread(()->status.setText(s));}
 public void onCreate(Bundle b){super.onCreate(b);LinearLayout l=new LinearLayout(this);l.setOrientation(1);l.setPadding(28,32,28,24);ScrollView scroll=new ScrollView(this);scroll.addView(l);setContentView(scroll);
  TextView intro=new TextView(this);intro.setText("声纹录入\n与持续收音独立：每次点击录8秒，录完立即释放麦克风。请同一人单独说话，分3次录制不同句子，每段至少3秒有效语音。仅送家庭后台提取加密声纹，不用于转写待办，不保存原始录音文件。");l.addView(intro);
  name=new EditText(this);name.setSingleLine(true);name.setHint("登记者姓名，如姚鑫磊、宸宸");l.addView(name);consent=new CheckBox(this);consent.setText("登记者知情同意，儿童由监护人确认；此声音对应填写姓名");l.addView(consent);
  record=new Button(this);record.setText("录制一段 · 8秒");l.addView(record);record.setOnClickListener(v->start());Button stop=new Button(this);stop.setText("取消本次录制");l.addView(stop);stop.setOnClickListener(v->cancel());
  status=new TextView(this);status.setText("请先在设备与家校通知设置中登录家庭后台。录满3段后自动确认姓名；已有同名档案会继续补充，最多5段。");l.addView(status);
 }
 void cancel(){cancelled=true;AudioRecord a=audio;if(a!=null)try{a.stop();}catch(Exception ignored){} }
 void start(){if(busy)return;if(!consent.isChecked()||name.getText().toString().trim().isEmpty()){message("请填写姓名并确认录入");return;}if(MicService.running){message("请先在语音设置停止持续收音，再录入声纹");return;}
  android.content.SharedPreferences p=Queue.prefs(this);base=p.getString("base",NativeApi.BASE);family=p.getString("family","1");session=p.getString("session","");if(session.isEmpty())session=getSharedPreferences("voice",0).getString("session","");if(session.isEmpty()){message("请先登录家庭后台");return;}
  if(checkSelfPermission(Manifest.permission.RECORD_AUDIO)!=PackageManager.PERMISSION_GRANTED){requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO},31);return;}
  final String who=name.getText().toString().trim();busy=true;cancelled=false;record.setEnabled(false);message("正在录制8秒，请连续说话…");new Thread(()->{
   ByteArrayOutputStream pcm=new ByteArrayOutputStream();try{int min=AudioRecord.getMinBufferSize(16000,AudioFormat.CHANNEL_IN_MONO,AudioFormat.ENCODING_PCM_16BIT);if(min<=0)throw new IOException("设备不支持录音格式");AudioRecord a=new AudioRecord(MediaRecorder.AudioSource.MIC,16000,AudioFormat.CHANNEL_IN_MONO,AudioFormat.ENCODING_PCM_16BIT,Math.max(min,6400));audio=a;
    try{if(a.getState()!=AudioRecord.STATE_INITIALIZED)throw new IOException("麦克风初始化失败");a.startRecording();byte[] buf=new byte[640];long deadline=SystemClock.elapsedRealtime()+10000;while(!cancelled&&pcm.size()<256000&&SystemClock.elapsedRealtime()<deadline){int n=a.read(buf,0,Math.min(buf.length,256000-pcm.size()));if(n<=0)throw new IOException("录音中断");pcm.write(buf,0,n);}}
    finally{try{a.stop();}catch(Exception ignored){}a.release();audio=null;}
    if(cancelled){message("已取消，本段未上传");return;}message("麦克风已关闭，正在保存声纹…");String path="/families/"+family+"/voiceprints";JSONArray profiles=call("GET",path,null,"application/json").getJSONArray("profiles");int id=0;for(int i=0;i<profiles.length();i++)if(who.equals(profiles.getJSONObject(i).getString("name")))id=profiles.getJSONObject(i).getInt("id");JSONObject label=new JSONObject().put("name",who).put("consent",true);
    if(cancelled){message("已取消，本段未上传");return;}if(id==0)id=call("POST",path,label.toString().getBytes("UTF-8"),"application/json").getInt("id");if(cancelled){message("已取消，本段未上传");return;}
    JSONObject result=call("POST",path+"/"+id+"/samples",Detector.wav(pcm.toByteArray()),"audio/wav");int count=result.getInt("samples");if(count>=3){call("PUT",path+"/"+id+"/label",label.toString().getBytes("UTF-8"),"application/json");message("已保存"+count+"段，姓名已确认。之后声纹匹配通过可参与待办理解。");}else message("已保存"+count+" / 3段，请换一句话再录一次。");
   }catch(Exception e){message(cancelled?"已取消录制":e.getMessage());}finally{pcm.reset();busy=false;runOnUiThread(()->record.setEnabled(true));}
  },"voice-enrollment").start();
 }
 JSONObject call(String method,String path,byte[] body,String type)throws Exception{HttpURLConnection c=(HttpURLConnection)new URL(base+"/dashboard"+path).openConnection();c.setConnectTimeout(8000);c.setReadTimeout(60000);c.setInstanceFollowRedirects(false);c.setRequestMethod(method);c.setRequestProperty("X-Dashboard-Request","1");c.setRequestProperty("Cookie",session);c.setRequestProperty("Content-Type",type);try{if(body!=null){c.setDoOutput(true);try(OutputStream o=c.getOutputStream()){o.write(body);}}int code=c.getResponseCode();if(code==401)throw new IOException("后台登录已过期，请重新登录再录");InputStream in=code>=400?c.getErrorStream():c.getInputStream();ByteArrayOutputStream out=new ByteArrayOutputStream();if(in!=null)try(InputStream stream=in){byte[] b=new byte[4096];int n;while((n=stream.read(b))!=-1){out.write(b,0,n);if(out.size()>200000)throw new IOException("响应过大");}}JSONObject r=new JSONObject(out.toString("UTF-8"));if(code>=400)throw new IOException(r.optString("detail","后台错误 "+code));return r;}finally{c.disconnect();}}
 public void onRequestPermissionsResult(int req,String[] perms,int[] results){super.onRequestPermissionsResult(req,perms,results);if(req==31&&results.length>0&&results[0]==PackageManager.PERMISSION_GRANTED)start();else message("未开启麦克风权限，声纹录入未开始");}
 protected void onPause(){cancel();super.onPause();}
}
