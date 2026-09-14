package com.family.terminal;
import android.content.*;import org.json.*;import java.net.*;import java.io.*;import java.util.*;
public final class Queue {
 private static boolean busy=false;
 static android.content.SharedPreferences prefs(Context c){return c.getSharedPreferences("school",0);}
 public static synchronized void add(Context c,String group,String text,long time){try{
  android.content.SharedPreferences p=prefs(c);JSONArray q=new JSONArray(p.getString("queue","[]"));String id=UUID.nameUUIDFromBytes((group+"\n"+text+"\n"+time).getBytes("UTF-8")).toString();
  String seen=p.getString("seen_ids","");if(seen.contains(id))return;for(int j=0;j<q.length();j++)if(id.equals(q.getJSONObject(j).getString("request_id")))return;
  if(q.length()>=100){p.edit().putString("status","待发送队列已满100条，请处理后补充遗漏通知").apply();return;}
  q.put(new JSONObject().put("request_id",id).put("group",group).put("text",text).put("posted_at",java.time.Instant.ofEpochMilli(time).toString()));p.edit().putString("queue",q.toString()).putString("status","通知已在手机排队").apply();flush(c);
 }catch(Exception ex){prefs(c).edit().putString("status","通知入队失败").apply();}}
 public static JSONObject call(Context c,String path,JSONObject body)throws Exception{
  android.content.SharedPreferences p=prefs(c);URL url=new URL(p.getString("base","http://192.168.0.6:18080")+"/dashboard"+path);HttpURLConnection h=(HttpURLConnection)url.openConnection();h.setConnectTimeout(8000);h.setReadTimeout(120000);h.setInstanceFollowRedirects(false);h.setRequestMethod("POST");h.setDoOutput(true);h.setRequestProperty("Content-Type","application/json");h.setRequestProperty("X-Dashboard-Request","1");h.setRequestProperty("Cookie",p.getString("session",""));
  try{try(OutputStream o=h.getOutputStream()){o.write(body.toString().getBytes("UTF-8"));}int code=h.getResponseCode();if(code==401)throw new IOException("登录已过期，通知保留在手机，请重新登录");if(code!=200)throw new IOException("后台HTTP "+code+"，通知保留待重试");String cookie=h.getHeaderField("Set-Cookie");if(path.equals("/login")&&cookie!=null)p.edit().putString("session",cookie.split(";",2)[0]).apply();ByteArrayOutputStream out=new ByteArrayOutputStream();try(InputStream in=h.getInputStream()){byte[] b=new byte[4096];int n;while((n=in.read(b))!=-1){out.write(b,0,n);if(out.size()>200000)throw new IOException("响应过大");}}return new JSONObject(out.toString("UTF-8"));}finally{h.disconnect();}
 }
 public static synchronized void flush(Context c){if(busy||!prefs(c).getBoolean("enabled",false))return;busy=true;Context app=c.getApplicationContext();new Thread(()->{try{while(prefs(app).getBoolean("enabled",false)){
  JSONObject item;synchronized(Queue.class){JSONArray q=new JSONArray(prefs(app).getString("queue","[]"));if(q.length()==0)break;item=q.getJSONObject(0);}
  JSONObject result=call(app,"/families/"+prefs(app).getString("family","1")+"/school-notices",item);
  synchronized(Queue.class){android.content.SharedPreferences p=prefs(app);JSONArray q=new JSONArray(p.getString("queue","[]"));if(q.length()>0&&item.getString("request_id").equals(q.getJSONObject(0).getString("request_id")))q.remove(0);String ids=p.getString("seen_ids","")+item.getString("request_id")+"\n";if(ids.length()>38000)ids=ids.substring(ids.indexOf('\n',ids.length()-38000)+1);p.edit().putString("queue",q.toString()).putString("seen_ids",ids).putString("status","已处理通知，提取"+result.getJSONArray("tasks").length()+"项；具体日期请核对").apply();}
 }}catch(Exception ex){prefs(app).edit().putString("status",ex.getMessage()).apply();}finally{synchronized(Queue.class){busy=false;}}},"school-notices").start();}
}
