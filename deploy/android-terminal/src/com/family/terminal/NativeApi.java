package com.family.terminal;
import java.io.*;import java.net.*;import org.json.*;import android.content.*;
public final class NativeApi {
 public static final String BASE="http://192.168.0.6:18080";
 public static void session(Context c,String value){c.getSharedPreferences("voice",0).edit().putString("session",value).apply();}
 public static boolean configured(Context c){return !c.getSharedPreferences("voice",0).getString("session","").isEmpty();}
 public static JSONObject call(Context c,String path,byte[] data,String type)throws Exception{
  HttpURLConnection h=(HttpURLConnection)new URL(BASE+"/dashboard"+path).openConnection();
  h.setInstanceFollowRedirects(false);h.setConnectTimeout(8000);h.setReadTimeout(120000);h.setRequestProperty("X-Dashboard-Request","1");h.setRequestProperty("Cookie",c.getSharedPreferences("voice",0).getString("session",""));
  try{if(data!=null){h.setRequestMethod("POST");h.setDoOutput(true);h.setRequestProperty("Content-Type",type);h.setFixedLengthStreamingMode(data.length);try(OutputStream o=h.getOutputStream()){o.write(data);}}
   int code=h.getResponseCode();if(code==401)throw new IOException("后台登录已过期，请点后台登录");
   InputStream input=code>=400?h.getErrorStream():h.getInputStream();ByteArrayOutputStream b=new ByteArrayOutputStream();if(input!=null)try(InputStream in=input){byte[] buf=new byte[4096];int n;while((n=in.read(buf))!=-1){b.write(buf,0,n);if(b.size()>200000)throw new IOException("响应过大");}}
   String text=b.toString("UTF-8");if(code>=400)throw new IOException("后台HTTP "+code+"："+text.substring(0,Math.min(text.length(),220)));
   String cookie=h.getHeaderField("Set-Cookie");if(path.equals("/login")&&cookie!=null)session(c,cookie.split(";",2)[0]);return new JSONObject(text);
  }finally{h.disconnect();}
 }
 public static JSONObject json(Context c,String path,JSONObject value)throws Exception{return call(c,path,value.toString().getBytes("UTF-8"),"application/json");}
}
