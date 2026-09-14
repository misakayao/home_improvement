package com.family.terminal;
import android.service.notification.*;import android.app.Notification;import android.os.Bundle;import android.content.*;
public class NoticeService extends NotificationListenerService {
 public void onNotificationPosted(StatusBarNotification sbn){
  if(!"com.alibaba.android.rimet".equals(sbn.getPackageName()))return;
  Notification n=sbn.getNotification();if((n.flags&Notification.FLAG_GROUP_SUMMARY)!=0)return;
  Bundle e=n.extras;String title=String.valueOf(e.getCharSequence(Notification.EXTRA_TITLE,""));String conversation=String.valueOf(e.getCharSequence(Notification.EXTRA_CONVERSATION_TITLE,""));
  getSharedPreferences("school",0).edit().putString("seen","最近钉钉通知标题："+title+"；会话："+conversation).apply();
  android.content.SharedPreferences p=getSharedPreferences("school",0);String group=p.getString("group","").trim();
  if(!p.getBoolean("enabled",false)||group.isEmpty()||!(group.equals(title)||group.equals(conversation)))return;
  CharSequence content=e.getCharSequence(Notification.EXTRA_BIG_TEXT);if(content==null)content=e.getCharSequence(Notification.EXTRA_TEXT,"");String text=content.toString().trim();
  if(text.isEmpty()||text.length()>1600){p.edit().putString("status","通知正文为空或过长，请手动补充").apply();return;}
  Queue.add(this,group,text,sbn.getPostTime());
 }
 public void onListenerConnected(){Queue.flush(this);}
}
