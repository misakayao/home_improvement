package com.family.terminal;
import android.content.Context;import org.json.*;import java.util.*;import java.util.concurrent.*;
public final class VoicePipeline {
 public static class Item {public String requestId=java.util.UUID.randomUUID().toString();public String source="麦克风";public String speaker="未识别说话人";public String speakerEvidence="";public String text="",message="等待处理";public JSONArray tasks=new JSONArray();public java.util.Set<Integer> saved=Collections.synchronizedSet(new HashSet<Integer>());public volatile boolean busy=false;}
 public static final List<Item> items=Collections.synchronizedList(new ArrayList<Item>());public static volatile String status="语音后台已接入";
 private static final ThreadPoolExecutor worker=new ThreadPoolExecutor(1,1,0,TimeUnit.SECONDS,new ArrayBlockingQueue<Runnable>(3));
 public static void submit(Context context,byte[] wav){submit(context,wav,false);}
 public static void submit(Context context,byte[] wav,boolean test){
  Context c=context.getApplicationContext();Item item=new Item();if(test)item.source="固定语音自测";synchronized(items){if(items.size()>=30){Item old=null;for(int j=items.size()-1;j>=0;j--){Item q=items.get(j);if(!q.busy){old=q;break;}}if(old==null){status="处理队列已满";return;}items.remove(old);}item.busy=true;items.add(0,item);}
  try{worker.execute(()->{
   try{status="正在本机后台转写";item.message="正在转写";JSONObject r=NativeApi.call(c,test?"/recording/transcribe":"/recording/transcribe?family_id=1",wav,"audio/wav");item.text=r.optString("transcript","");item.speakerEvidence=r.optString("speaker_evidence","");JSONObject sp=r.optJSONObject("speaker");if(sp!=null)item.speaker=sp.isNull("name")?"未知说话人":sp.optString("name","未知说话人")+("recognized".equals(sp.optString("status"))?"（已识别）":"（待标注）");
    if(item.text.trim().isEmpty()){item.message="未识别到明确语音";return;}
    analyze(c,item);
   }catch(Exception e){item.message=e.getMessage();status="处理失败："+e.getMessage();}
   finally{item.busy=false;if(!item.text.isEmpty())status="已有语音结果，请查看草稿";}
  });}catch(RejectedExecutionException e){items.remove(item);status="识别队列已满，此段未上传，请稍后重说";}
 }
 public static void analyze(Context c,Item item){item.busy=true;try{item.message="正在分析待办";JSONObject payload=new JSONObject().put("text",item.text);boolean auto=item.source.equals("麦克风");if(auto){payload.put("request_id",item.requestId);if(!item.speakerEvidence.isEmpty())payload.put("speaker_evidence",item.speakerEvidence);}JSONObject r=NativeApi.json(c,auto?"/families/1/voice-tasks":"/recording/drafts",payload);item.tasks=r.getJSONArray("tasks");item.message=item.tasks.length()>0?(auto?"已自动记入首页待办":"自测草稿，不自动保存"):"未发现新待办或已去重";}catch(Exception e){item.message="分析未完成，可修正原文后重试："+e.getMessage();}finally{item.busy=false;}}
 public static void retry(Context c,Item item){if(item.busy)return;item.requestId=java.util.UUID.randomUUID().toString();item.speakerEvidence="";item.speaker="原文已修正，身份需重新识别";item.busy=true;new Thread(()->analyze(c,item)).start();}
}
