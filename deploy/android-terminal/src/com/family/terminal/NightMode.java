package com.family.terminal;
import java.util.Calendar;
import java.util.TimeZone;
/** Family clock, independent of the Android device's selected timezone. */
public final class NightMode {
 public static boolean isNight(long millis){Calendar c=Calendar.getInstance(TimeZone.getTimeZone("Asia/Shanghai"));c.setTimeInMillis(millis);return c.get(Calendar.HOUR_OF_DAY)<7;}
}
