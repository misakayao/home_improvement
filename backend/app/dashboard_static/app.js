'use strict';
const $ = id => document.getElementById(id);
const adminMode = location.pathname === '/admin';
const state = {family: null, data: null, settings: {location: null, lessons: []}, weather: null, filter: 'today', weekday: null, date: '', generation: 0, ready: false, weekOffset:0, manualDay:false, pendingRefresh:false};
let draft, toastTimer, refreshing = false, streamController, streamRetry, streamRevision, weatherFetched=0, feedbackTimer;
const weekdays = ['一', '二', '三', '四', '五', '六', '日'];
function el(tag, cls, text) { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; }
function tz() { return state.settings.location?.timezone || 'Asia/Shanghai'; }
function parts(date = new Date(), zone = tz()) { return Object.fromEntries(new Intl.DateTimeFormat('en-CA', {timeZone: zone, year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'}).formatToParts(date).map(p => [p.type,p.value])); }
function dateKey(date = new Date()) { const p = parts(date); return `${p.year}-${p.month}-${p.day}`; }
function localISO(date = new Date()) { const p = parts(date); return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}`; }
function fromLocal(value) { const target = Date.parse(value + ':00Z'); let guess = target; for (let i = 0; i < 4; i++) { const p = parts(new Date(guess)); const observed = Date.parse(`${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}:${p.second}Z`); guess += target-observed; } if (localISO(new Date(guess)) !== value) throw new Error('这个当地时间不存在，请换一个时间'); return new Date(guess).toISOString(); }
function currentWeekday() { return (new Date(dateKey()+'T12:00:00Z').getUTCDay()+6)%7+1; }
function formatTime(value) { return new Intl.DateTimeFormat('zh-CN',{timeZone:tz(),month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).format(new Date(value)); }
function toast(text) { clearTimeout(toastTimer); $('toast').textContent = text; $('toast').hidden = false; toastTimer = setTimeout(() => $('toast').hidden = true, 4000); }
function showLogin() { stopLive(); state.ready=false; state.generation++; state.data=null; state.weather=null; $('home').hidden=true; $('login-screen').hidden=false; document.querySelectorAll('dialog[open]').forEach(d=>d.close()); ['task-list','lessons','members','weather-body'].forEach(id=>$(id).replaceChildren()); }
async function api(path, options = {}) {
  const response = await fetch((adminMode ? '/dashboard' : '/home') + path, {...options, credentials:'same-origin', headers:{'Content-Type':'application/json','X-Dashboard-Request':'1',...(options.headers||{})}});
  let body; try { body = await response.json(); } catch { throw new Error('服务暂时没有响应，请稍后刷新'); }
  if (!response.ok) { if (response.status===401 && path!='/login') showLogin(); throw new Error(typeof body.detail==='string'?body.detail:'请检查填写的内容和时间'); }
  return body;
}
function familyPath() { return '/families/'+state.family; }
function options(select, values, first) { select.replaceChildren(); if(first) select.append(new Option(first,'')); values.forEach(v=>select.append(new Option(v.name,String(v.id)))); }
async function enter() {
  if (adminMode) await api('/session');
  const families = await api('/families'); options($('family'),families); state.family=families[0]?.id || null;
  state.ready=true; $('login-screen').hidden=true; $('home').hidden=false;
  if (!state.family) { $('page-error').textContent='还没有家庭资料，请先完成系统的家庭初始化。'; $('page-error').hidden=false; $('hero-summary').textContent='家的故事，从添加家人开始。'; return; }
  await refresh();
  startLive();
}
async function refresh(announce=false) {
  if (!state.ready || !state.family) return;
  const generation=++state.generation, path=familyPath(); refreshing=true;
  try {
    const [data, settings] = await Promise.all([api(path),api(path+'/settings')]);
    if(generation!==state.generation || !state.ready) return;
    const oldData=state.data, oldSettings=state.settings;
    const locationChanged=JSON.stringify(oldSettings.location)!==JSON.stringify(settings.location);
    state.data=data; state.settings=settings;
    if(locationChanged){state.weather=null;weatherFetched=0;}
    if(announce&&oldData) announceChange(oldData,data,oldSettings,settings);
    $('page-error').hidden=true;
    const chosen=$('assignee-filter').value; options($('assignee-filter'),data.members,'所有家人'); $('assignee-filter').value=chosen;
    updateTime(); renderTasks(); renderMembers(); renderWeather();
    $('updated').textContent='刚刚同步';
    const weather=(!state.weather||Date.now()-weatherFetched>(state.weather?.status==='ok'?600000:30000))?await api(path+'/weather'):state.weather;
    if(generation!==state.generation || !state.ready) return;
    if(weather!==state.weather) weatherFetched=Date.now(); state.weather=weather; updateTime(); renderWeather(); renderFocus();
  } catch(error) { if(generation===state.generation && state.ready) { $('page-error').textContent='这次同步没有完成：'+error.message+'。请点击底部“刷新生活”重试。'; $('page-error').hidden=false; } }
  finally { if(generation===state.generation) {refreshing=false;if(state.pendingRefresh&&!document.querySelector('dialog[open]')){state.pendingRefresh=false;queueMicrotask(()=>refresh(true));}} }
}
function updateTime() {
  const p=parts(), hour=Number(p.hour), key=dateKey();
  if(state.date!==key) { state.date=key; state.weekday=currentWeekday();state.manualDay=false;state.weekOffset=0; }
  let period=hour<6||hour>=20?'night':hour>=17?'evening':'day';
  const daily=state.weather?.daily;
  if(daily?.sunset?.[0]?.slice(0,10)===key && localISO()>=daily.sunset[0]) period=hour>=20?'night':'evening';
  if(daily?.sunrise?.[0]?.slice(0,10)===key && localISO()<daily.sunrise[0]) period='night';
  document.body.dataset.period=period;
  document.querySelector('meta[name="theme-color"]').content=getComputedStyle(document.body).getPropertyValue('--bg').trim();
  $('greeting').textContent=period==='night'?'夜深了，把日子放慢。':period==='evening'?'欢迎回家，今天辛苦了。':hour<12?'早安，新的一天慢慢来。':'午后好，一起照顾小日子。';
  $('greeting-note').textContent=period==='night'?'没做完的小事，可以商量着留给明天。':period==='evening'?'卸下忙碌，把今晚留给彼此。':'生活里的小事，有人记得，也有人一起分担。';
  $('period-label').textContent=period==='night'?'A SOFT END TO THE DAY':period==='evening'?'HOME IS WHERE WE REST':'A LITTLE CARE, EVERY DAY';
  $('date-label').textContent=`${p.year}年${Number(p.month)}月${Number(p.day)}日 · 星期${weekdays[currentWeekday()-1]}`;
  $('clock').textContent=p.hour+':'+p.minute;
  $('clock-date').textContent=`${Number(p.month)}月${Number(p.day)}日 · 星期${weekdays[currentWeekday()-1]}`;
  if(state.data) { selectAutomaticDay(); renderSchedule(); renderTasks(); renderFocus(); }
}
function empty(container, title, note, symbol='♧') { const box=el('div','empty'); box.append(el('span','empty-symbol',symbol),el('strong','',title),el('span','',note)); container.append(box); }
function renderSchedule() {
  const days=$('days'); days.replaceChildren();
  const today=currentWeekday(), base=new Date(dateKey()+'T12:00:00Z'); base.setUTCDate(base.getUTCDate()+state.weekOffset*7);
  weekdays.forEach((day,i)=>{const date=new Date(base); date.setUTCDate(base.getUTCDate()+i+1-today); const button=el('button','day'+(state.weekday===i+1?' selected':'')+(today===i+1&&state.weekOffset===0?' is-today':'')); button.setAttribute('aria-pressed',String(state.weekday===i+1)); button.append(el('span','',today===i+1&&state.weekOffset===0?'今天':'周'+day),el('strong','',String(date.getUTCDate())));button.onclick=()=>{state.weekday=i+1;state.manualDay=true;renderSchedule();};days.append(button);});
  $('schedule-context').textContent=(state.weekOffset===0?'本周':state.weekOffset===1?'下周':state.weekOffset===-1?'上周':'所选周')+' · 星期'+weekdays[state.weekday-1];
  const box=$('lessons'); box.replaceChildren();
  const lessons=(state.settings.lessons||[]).filter(l=>l.weekday===state.weekday).sort((a,b)=>a.time.localeCompare(b.time));
  if(!lessons.length) { empty(box,state.settings.lessons.length?'这一天，没有课程安排':'课表还没放进来',state.settings.lessons.length?'留一点空白，也很好。':(adminMode?'还未录入课表。点击“编辑课表”，添加真实的上课与活动时间。':'还未录入课表，管理员添加后就会显示在这里。'));return; }
  lessons.forEach(l=>{const row=el('details','lesson'),info=el('summary','lesson-info');info.append(el('strong','',l.subject),el('span','child-tag',state.data.children.find(c=>c.id===l.child_id)?.name||'孩子'));
  const timeNow=parts();const isToday=state.weekOffset===0&&state.weekday===currentWeekday();
  const next=upcomingSchedule();if(isToday&&next&&next.offset===0&&next.lesson.time===l.time)row.classList.add('lesson-next');
  if(isToday&&l.time<timeNow.hour+':'+timeNow.minute)row.classList.add('lesson-past');row.append(info,el('small','lesson-detail',l.time+(l.note?' · '+l.note:'')));box.append(row);});
}
function renderTasks() {
  renderVoiceTasks();
  if(!state.data)return;
  const now=new Date(), today=dateKey(), tasks=state.data.tasks;
  const active=tasks.filter(t=>['open','overdue'].includes(t.status));
  const due=active.filter(t=>dateKey(new Date(t.due_at))<=today);
  const done=tasks.filter(t=>t.status==='done'&&t.completed_at&&dateKey(new Date(t.completed_at))===today);
  $('hero-summary').textContent=due.length?`今天有 ${due.length} 件小事待照顾${done.length?'，也已经完成了 '+done.length+' 件':''}。`:(done.length?`今天已一起完成 ${done.length} 件小事，辛苦啦。`:'今天没有到期的小事，留一点时间给彼此。');
  $('truncated').hidden=!state.data.truncated;
  const member=$('assignee-filter').value;
  const filtered=tasks.filter(t=>(!member||t.assignee_id===Number(member))&&(state.filter==='done'?t.status==='done':state.filter==='today'?['open','overdue'].includes(t.status)&&dateKey(new Date(t.due_at))<=today:['open','overdue'].includes(t.status)&&dateKey(new Date(t.due_at))>today));
  filtered.sort((a,b)=>state.filter==='done'?new Date(b.completed_at)-new Date(a.completed_at):new Date(a.due_at)-new Date(b.due_at));
  const box=$('task-list');box.replaceChildren();
  if(!filtered.length){empty(box,state.filter==='done'?'完成的心意，会留在这里':state.filter==='today'?'眼前的小事，暂时都安顿好了':'给接下来的日子，留一点余地',member?'这位家人暂时没有符合筛选的事项。':state.filter==='done'?'标记完成后，这里会记下你们共同照顾生活的痕迹。':(adminMode?'有新的安排时，点“记一件事”，不用都记在脑子里。':'新的小事由管理员记下，这里会自动同步。'),'♡');return;}
  filtered.forEach(t=>{const row=el('div','task'+(t.status==='done'?' done':'')); const check=el('button','check'+(t.status==='done'?' done':''),t.status==='done'?'✓':'');check.setAttribute('aria-label',t.status==='done'?'已完成：'+t.title:'标记完成：'+t.title);check.disabled=!adminMode||t.status==='done';
    if(!adminMode) check.setAttribute('aria-label',(t.status==='done'?'已完成：':'待完成：')+t.title);
    check.onclick=async()=>{if(!adminMode)return;check.disabled=true;try{await api(familyPath()+'/tasks/'+t.id+'/complete',{method:'POST'});toast('又照顾好了一件小事，辛苦啦。');await refresh();}catch(error){toast(error.message);}finally{check.disabled=false;}};
    const copy=el('div','task-copy');copy.append(el('div','task-title',t.title));const meta=el('div','task-meta');const m=state.data.members.find(m=>m.id===t.assignee_id);meta.append(el('span','',(m?.name||'家人')+' · '+(state.data.children.find(c=>c.id===t.child_id)?.name||'孩子')),el('span','',t.status==='done'?'完成于 '+formatTime(t.completed_at):formatTime(t.due_at)+' 前'));
    if(t.status!=='done'&&new Date(t.due_at)<now)meta.append(el('span','task-status','已过约定时间 · 商量一下'));
    copy.append(meta);row.append(check,copy,el('span','avatar',(m?.name||'家').slice(0,1)));box.append(row);});
}
function renderMembers(){const box=$('members');box.replaceChildren();state.data.members.filter(m=>m.active).forEach(m=>{const n=el('div','member');n.append(el('span','avatar',m.name.slice(0,1)),el('span','',m.name));box.append(n);});}
function weatherKind(code){if([71,73,75,77,85,86].includes(code))return ['snow','有雪','❄'];if(code>=95)return ['rain','雷雨','☂'];if(code>=51)return ['rain','有雨','☂'];if(code>=45)return ['cloud','有雾','☁'];if(code>=2)return ['cloud','多云','☁'];return ['clear',code===1?'晴间多云':'晴','☀'];}
function renderWeather(){
  const box=$('weather-body');if(!box)return;const forecastBox=$('forecast-body');if(forecastBox)forecastBox.replaceChildren();box.replaceChildren();const w=state.weather,location=state.settings.location;
  $('city-button').textContent=location?location.name.split(' · ')[0]+(adminMode?' ↗':''):(adminMode?'设置城市 ↗':'城市待设置');document.body.dataset.weather='clear';
  if(!w||w.status!=='ok'){box.append(el('div','empty-small',!location?'先告诉我，我们的家在哪座城市。':!w?'正在看看窗外的天气…':'天气暂时未连上，稍后自动重试。'));$('clothing').textContent=location?'天气数据到达后，再给出今天的穿衣与雨具提醒。':'设置城市后，这里会结合今天的温度和降雨，提醒怎么穿、带些什么。';return;}
  const c=w.current,d=w.daily,[kind,name,icon]=weatherKind(c.weather_code);document.body.dataset.weather=kind;
  const row=el('div','weather-now'),temp=el('div','temperature',String(Math.round(c.temperature_2m)));temp.append(el('sup','','°C'));row.append(temp,el('span','weather-icon',document.body.dataset.period==='night'&&kind==='clear'?'☾':icon));box.append(row);
  const min=d.temperature_2m_min?.[0],max=d.temperature_2m_max?.[0],rain=d.precipitation_probability_max?.[0];
  const num=v=>v===null||v===undefined?'—':Math.round(v);
  box.append(el('div','weather-desc',`${name} · ${num(min)}° / ${num(max)}°`));const detail=el('div','weather-details');detail.append(el('span','',`体感 ${num(c.apparent_temperature)}°`),el('span','',`今日降雨概率 ${num(rain)}%`));box.append(detail);
  const tomorrow=Number(parts().hour)>=18;
  const target=dateKey(new Date(Date.now()+(tomorrow?86400000:0)));
  const forecast=(w.dayparts||[]).filter(item=>item.date===target);
  if(forecast.length){
    const heading=el('div','forecast-heading',(tomorrow?'明天':'今天')+' · 早中晚穿衣与降雨'),grid=el('div','forecast-grid');
    forecast.forEach(item=>{const tile=el('div','forecast-tile');
      tile.append(el('span','',item.label),el('small','',item.hours),el('strong','',`${num(item.temperature_min)}–${num(item.temperature_max)}°`),el('small','',`最高降雨概率 ${num(item.rain_max)}%`));
      if(!item.complete)tile.append(el('small','','数据未齐'));grid.append(tile);
    });(forecastBox||box).append(heading,grid);
  }else box.append(el('p','footnote','早中晚预报暂未更新'));
  const t=c.apparent_temperature;let advice=t>=28?'轻薄透气的夏装更舒服，出门记得带水。':t>=22?'短袖或薄长袖都合适，怕冷的话带件轻薄外套。':t>=16?'长袖搭一件薄外套，进出室内可以灵活增减。':t>=8?'穿上针织衫和外套，长裤也别忘记。':'厚外套和保暖内搭更合适，照顾好手脚的暖意。';
  if(min!=null&&max!=null&&max-min>=8)advice+=' 早晚温差较大，多带一层方便穿脱。';
  if(kind==='snow')advice+=' 今天有雪，选防滑鞋，外层注意防水。';else if(kind==='rain'||rain>=40)advice+=' 门边放把伞，孩子的书包也记得防雨。';
  if(c.wind_speed_10m>=30)advice+=' 风有些大，外层尽量防风。';$('clothing').textContent=advice;
}
function openSettings(){if(!adminMode||!state.data)return;$('all-settings-dialog').close();draft=structuredClone(state.settings);$('settings-error').textContent='';$('city-results').replaceChildren();$('selected-city').textContent=draft.location?'已选：'+draft.location.name+' · '+draft.location.timezone:'尚未设置城市（课表暂用北京时间）';renderLessonEditor();$('settings-dialog').showModal();}
function renderLessonEditor(){const box=$('lesson-editor');box.replaceChildren();draft.lessons.forEach((lesson,index)=>{const row=el('div','lesson-edit');const child=el('select');child.setAttribute('aria-label','第'+(index+1)+'项的孩子');options(child,state.data.children);child.value=String(lesson.child_id);child.onchange=()=>lesson.child_id=Number(child.value);const day=el('select');day.setAttribute('aria-label','第'+(index+1)+'项的星期');weekdays.forEach((d,i)=>day.append(new Option('星期'+d,String(i+1))));day.value=lesson.weekday;day.onchange=()=>lesson.weekday=Number(day.value);const time=el('input');time.type='time';time.value=lesson.time;time.setAttribute('aria-label','第'+(index+1)+'项的时间');time.oninput=()=>lesson.time=time.value;const remove=el('button','quiet','×');remove.setAttribute('aria-label','删除第'+(index+1)+'项');remove.onclick=()=>{draft.lessons.splice(index,1);renderLessonEditor();};const subject=el('input','subject');subject.placeholder='课程 / 活动名称';subject.setAttribute('aria-label','第'+(index+1)+'项的课程名称');subject.value=lesson.subject;subject.maxLength=80;subject.oninput=()=>lesson.subject=subject.value;const note=el('input','note');note.placeholder='小提醒，如带运动鞋（选填）';note.setAttribute('aria-label','第'+(index+1)+'项的提醒');note.value=lesson.note;note.maxLength=160;note.oninput=()=>lesson.note=note.value;row.append(child,day,time,remove,subject,note);box.append(row);});if(!draft.lessons.length)box.append(el('p','footnote','还没有课表。添加后会按星期出现在首页。'));}
$('login-form').onsubmit=async event=>{event.preventDefault();const button=event.submitter;button.disabled=true;$('login-error').textContent='';try{await api('/login',{method:'POST',body:JSON.stringify({password:$('password').value})});$('password').value='';await enter();}catch(error){$('login-error').textContent=error.message;}finally{button.disabled=false;}};
$('logout').onclick=async()=>{try{await api('/logout',{method:'POST'});location.assign('/');}catch(error){toast(error.message);}};
$('family').onchange=()=>{stopLive();state.family=Number($('family').value);state.manualDay=false;state.weekOffset=0;weatherFetched=0;state.weekday=null;state.date='';$('assignee-filter').value='';state.data=null;state.weather=null;['task-list','lessons','members','weather-body'].forEach(id=>$(id).replaceChildren());refresh().then(startLive);};
$('refresh').onclick=()=>{weatherFetched=0;refresh();};
$('task-tabs').onclick=event=>{const button=event.target.closest('[data-filter]');if(!button)return;state.filter=button.dataset.filter;document.querySelectorAll('[data-filter]').forEach(b=>{b.classList.toggle('selected',b===button);b.setAttribute('aria-pressed',String(b===button));});renderTasks();};
$('assignee-filter').onchange=renderTasks;
$('add-task').onclick=()=>{if(!adminMode||!state.data)return;options($('task-child'),state.data.children);options($('task-member'),state.data.members.filter(m=>m.active));$('task-error').textContent='';$('task-title').value='';$('task-due').value=localISO(new Date(Date.now()+3600000));$('task-dialog').showModal();};
$('task-form').onsubmit=async event=>{event.preventDefault();event.submitter.disabled=true;try{await api(familyPath()+'/tasks',{method:'POST',body:JSON.stringify({title:$('task-title').value,child_id:Number($('task-child').value),assignee_id:Number($('task-member').value),due_at:fromLocal($('task-due').value)})});$('task-dialog').close();toast('已经记下，和家人一起慢慢来。');await refresh();}catch(error){$('task-error').textContent=error.message;}finally{event.submitter.disabled=false;}};
document.querySelectorAll('[data-close]').forEach(b=>b.onclick=()=>$(b.dataset.close).close());
['settings-button','edit-schedule','city-button'].forEach(id=>$(id).onclick=openSettings);
$('search-city').onclick=async()=>{const button=$('search-city');button.disabled=true;$('settings-error').textContent='';try{const results=await api('/locations?q='+encodeURIComponent($('city-search').value.trim()));const box=$('city-results');box.replaceChildren();if(!results.length)box.append(el('p','footnote','暂未找到，试试城市拼音或附近的大城市。'));results.forEach(location=>{const b=el('button','location-option',location.name);b.onclick=()=>{draft.location=location;$('selected-city').textContent='已选：'+location.name+' · '+location.timezone;box.replaceChildren();};box.append(b);});}catch(error){$('settings-error').textContent=error.message;}finally{button.disabled=false;}};
$('add-lesson').onclick=()=>{if(!state.data.children.length){$('settings-error').textContent='请先在系统中配置孩子资料。';return;}draft.lessons.push({child_id:state.data.children[0].id,weekday:currentWeekday(),time:'08:00',subject:'',note:''});renderLessonEditor();};
$('save-settings').onclick=async()=>{const button=$('save-settings');button.disabled=true;try{if(draft.lessons.some(l=>!l.subject.trim()||!l.time))throw new Error('请为每项课程填写名称和时间');await api(familyPath()+'/settings',{method:'PUT',body:JSON.stringify(draft)});$('settings-dialog').close();state.date='';toast('家的节奏，已经记好了。');await refresh();}catch(error){$('settings-error').textContent=error.message;}finally{button.disabled=false;}};
document.querySelectorAll('[data-admin-only]').forEach(node=>node.hidden=!adminMode);
$('admin-entry').hidden=adminMode;
$('city-button').disabled=!adminMode;
$('home').hidden=adminMode;
updateTime(); enter().catch(error=>{
  if(adminMode) { showLogin(); if(error.message!=='请登录家庭首页')$('login-error').textContent=error.message; }
  else { $('page-error').textContent='暂时没有同步到家的安排：'+error.message+'。请刷新重试。'; $('page-error').hidden=false; }
});
setInterval(()=>{if(state.ready){updateTime();renderWeather();}},30000);
setInterval(()=>{if(state.ready&&!document.hidden&&!document.querySelector('dialog[open]')&&!refreshing)refresh();},60000);

function upcomingSchedule(){
  const all=state.settings.lessons||[],now=parts(),today=currentWeekday();
  for(let offset=0;offset<8;offset++){
    const weekday=(today-1+offset)%7+1;
    const list=all.filter(l=>l.weekday===weekday&&(offset>0||l.time>=now.hour+':'+now.minute)).sort((a,b)=>a.time.localeCompare(b.time));
    if(list.length)return {offset,weekday,lesson:list[0],lessons:list};
  }
  return null;
}
function selectAutomaticDay(){
  if(state.manualDay)return;
  const next=upcomingSchedule();
  if(next){state.weekday=next.weekday;state.weekOffset=Math.floor((currentWeekday()-1+next.offset)/7);}
}
function renderFocus(){
  const next=upcomingSchedule(),time=parts(),hour=Number(time.hour),open=(state.data?.tasks||[]).filter(t=>['open','overdue'].includes(t.status)).sort((a,b)=>new Date(a.due_at)-new Date(b.due_at));
  const urgent=open.find(t=>dateKey(new Date(t.due_at))<=dateKey(new Date(Date.now()+86400000)));
  const tags=$('packing');tags.replaceChildren();
  const addTag=(text)=>tags.append(el('span','packing-tag',text));
  if(urgent){const owner=state.data.members.find(m=>m.id===urgent.assignee_id)?.name||'家人';$('focus-label').textContent='接下来要留意';$('focus-title').textContent=formatTime(urgent.due_at)+' 前 · '+owner+'：'+urgent.title;$('focus-note').textContent='按正式待办的截止时间显示';}
  else if(next){
    const name=state.data.children.find(c=>c.id===next.lesson.child_id)?.name||'孩子';
    const day=next.offset===0?'今天':next.offset===1?'明天':'周'+weekdays[next.weekday-1];
    $('focus-label').textContent='出门前的准备';
    $('focus-title').textContent=day+'上学前 · '+name+'检查书包和水杯';
    $('focus-note').textContent=next.offset===0?'照着自己的节奏，一步一步来。':'书包可以提前整理，不必赶在出门前。';
  }else{$('focus-label').textContent='此刻，留给生活';$('focus-title').textContent=hour>=18?'今晚，慢慢在一起':'今天，留点时间给彼此';$('focus-note').textContent='暂时没有新的安排。';}
  if(next){
    const subjects=next.lessons.map(l=>l.subject),day=next.offset===0?'今天':next.offset===1?'明天':'周'+weekdays[next.weekday-1];
    if(subjects.some(s=>/足球|体育/.test(s)))addTag(day+'有运动课 · 检查运动鞋');
    if(subjects.some(s=>/美术/.test(s)))addTag('美术用品 · 按老师要求准备');
    if(subjects.some(s=>/书法/.test(s)))addTag('书法用品 · 按老师要求准备');
  }
  if(state.weather?.status==='ok'){
    const c=state.weather.current,rain=state.weather.daily?.precipitation_probability_max?.[0];
    $('clock-weather').textContent=Math.round(c.temperature_2m)+'° · '+weatherKind(c.weather_code)[1]+' · '+(state.settings.location?.name||'西安').split(' · ')[0];
    if(rain>=40||weatherKind(c.weather_code)[0]==='rain')addTag('今天出门 · 记得带伞');
  }else $('clock-weather').textContent='';
}
function announceChange(before,after,oldSettings,newSettings){
  const added=after.tasks.find(t=>!before.tasks.some(old=>old.id===t.id));
  const completed=after.tasks.find(t=>t.status==='done'&&before.tasks.some(old=>old.id===t.id&&old.status!=='done'));
  let message=added?'记下了 · '+added.title:completed?'完成了 · '+completed.title:JSON.stringify(oldSettings.lessons)!==JSON.stringify(newSettings.lessons)?'孩子的课表已更新':null;
  if(!message)return;
  const box=$('update-feedback');box.textContent=message;box.hidden=false;
  clearTimeout(feedbackTimer);feedbackTimer=setTimeout(()=>box.hidden=true,6500);
}
function connectionStatus(connected){$('sync-status').textContent=connected?'实时同步':'正在重连 · 保留最近内容';$('sync-status').dataset.connected=String(connected);}
function stopLive(){clearTimeout(streamRetry);if(streamController)streamController.abort();streamController=null;streamRevision=null;}
async function startLive(){
  stopLive();if(!state.ready||!state.family)return;
  const controller=new AbortController();streamController=controller;let buffer='';
  try{
    const response=await fetch('/home'+familyPath()+'/stream',{headers:{'X-Dashboard-Request':'1'},signal:controller.signal,cache:'no-store'});
    if(!response.ok||!response.body)throw Error('stream unavailable');
    const reader=response.body.getReader(),decoder=new TextDecoder();connectionStatus(true);
    while(true){const part=await reader.read();if(part.done)throw Error('stream ended');buffer+=decoder.decode(part.value,{stream:true});let cut;
      while((cut=buffer.indexOf('\n\n'))>=0){const event=buffer.slice(0,cut);buffer=buffer.slice(cut+2);if(event.includes('event: unavailable'))throw Error('sync unavailable');
        const line=event.split('\n').find(s=>s.startsWith('data: '));if(!line)continue;const value=JSON.parse(line.slice(6));
        if(value.revision!==streamRevision){const announce=streamRevision!==null;streamRevision=value.revision;if(document.querySelector('dialog[open]')||refreshing){state.pendingRefresh=true;}else await refresh(announce);}
      }
    }
  }catch(error){if(controller.signal.aborted)return;connectionStatus(false);streamRetry=setTimeout(()=>startLive(),3000);}
}
$('schedule-auto').onclick=()=>{state.manualDay=false;selectAutomaticDay();renderSchedule();};
$('previous-week').onclick=()=>{state.manualDay=true;state.weekOffset=Math.max(-4,state.weekOffset-1);renderSchedule();};
$('next-week').onclick=()=>{state.manualDay=true;state.weekOffset=Math.min(4,state.weekOffset+1);renderSchedule();};
function setDisplay(ambient){document.body.dataset.display=ambient?'ambient':'detail';$('display-mode').textContent=ambient?'查看日程':'生活屏';$('display-mode').setAttribute('aria-pressed',String(ambient));try{localStorage.setItem('family-display',ambient?'ambient':'detail');}catch{} }
$('display-mode').onclick=()=>setDisplay(document.body.dataset.display!=='ambient');
$('fullscreen').onclick=async()=>{try{if(document.fullscreenElement)await document.exitFullscreen();else await document.documentElement.requestFullscreen();}catch{toast('当前窗口不支持全屏，生活屏仍可正常使用。');}};
try{setDisplay(!adminMode&&localStorage.getItem('family-display')==='ambient');}catch{}
document.addEventListener('keydown',event=>{if(event.key==='Escape')setDisplay(false);});
document.querySelectorAll('dialog').forEach(dialog=>dialog.addEventListener('close',()=>{if(state.pendingRefresh){state.pendingRefresh=false;refresh(true);}}));
window.addEventListener('online',()=>{if(state.ready){refresh();startLive();}});
window.addEventListener('offline',()=>{stopLive();connectionStatus(false);});
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&state.ready&&!document.querySelector('dialog[open]')){refresh();startLive();}});

function renderVoiceTasks(){
 const box=$('voice-task-list');if(!box)return;box.replaceChildren();
 const items=(state.data?.voice_tasks||[]).filter(x=>state.filter==='done'?x.status==='done':x.status==='open');
 if(!items.length){box.append(el('p','footnote','识别到明确事项后会自动记在这里，无需逐条确认。'));return;}
 items.forEach(t=>{const row=el('div','task'),copy=el('div','task-copy');copy.append(el('div','task-title',t.title),el('div','task-meta',(t.person||'负责人待补充')+' · '+(t.time_text||'时间待补充')),el('div','footnote',(t.source==='school_notification'?'家校群：'+t.source_group+' · 通知时间：'+formatTime(t.source_posted_at)+' · 截止日期待核对。 ':'')+'原话：'+t.quote));row.append(copy);
 if(adminMode&&t.status==='open')for(const [label,status] of [['完成','done'],['删除误记','dismissed']]){const b=el('button','quiet',label);b.onclick=async()=>{b.disabled=true;try{const [id,index]=t.id.slice(1).split('.');await api(familyPath()+'/voice-tasks/'+id+'/'+index,{method:'POST',body:JSON.stringify({status})});await refresh();}catch(e){toast(e.message);b.disabled=false;}};row.append(b);}
 box.append(row);});
}

$('load-scene-care').onclick=async()=>{
 const box=$('scene-care-body');box.replaceChildren();
 try{
  const value=await api(familyPath()+'/scene-care');
  const enabled=el('input');enabled.type='checkbox';enabled.checked=value.enabled;enabled.style.width='auto';
  const label=el('label','','启用场景提醒 ');label.prepend(enabled);box.append(label);
  const inputs={};
  for(const key of ['school','park']){
   const lab=el('label','',value.scenes[key].name+' · 不再提醒的物品（逗号分隔）');
   const input=el('input');input.value=(value.ignored[key]||[]).join('，');lab.append(input);inputs[key]=input;box.append(lab);
  }
  const save=el('button','text-button','保存提醒偏好');save.type='button';save.onclick=async()=>{try{await api(familyPath()+'/scene-care',{method:'PUT',body:JSON.stringify({enabled:enabled.checked,school:inputs.school.value.split(/[,，]/).map(x=>x.trim()).filter(Boolean),park:inputs.park.value.split(/[,，]/).map(x=>x.trim()).filter(Boolean)})});toast('提醒偏好已保存');}catch(e){toast(e.message);}};box.append(save);
  const clear=el('button','text-button','清除学习偏好和历史');clear.type='button';clear.onclick=async()=>{try{await api(familyPath()+'/scene-care',{method:'DELETE'});$('load-scene-care').click();}catch(e){toast(e.message);}};box.append(clear);
  for(const c of value.candidates||[])box.append(el('p','footnote',(c.status==='suggested'?'建议学习':'观察中')+' · '+c.addressed_as+'：'+c.action+' · '+c.dates.length+'个不同日期 · '+c.reason));
  const ruleDraft=el('textarea');ruleDraft.rows=5;ruleDraft.style.width='100%';ruleDraft.setAttribute('aria-label','新规则 JSON');ruleDraft.value=JSON.stringify({name:'新提醒规则',cues:['具体人物','具体场景'],message:'请填写提醒内容',start_hour:6,end_hour:22,cooldown_minutes:60},null,2);box.append(ruleDraft);
  const create=el('button','text-button','建立规则草稿');create.type='button';create.onclick=async()=>{try{await api(familyPath()+'/adaptive-rules',{method:'POST',body:JSON.stringify(JSON.parse(ruleDraft.value))});$('load-scene-care').click();}catch(e){toast(e.message);}};box.append(create);
  for(const r of value.rules||[]){const line=el('div');line.append(el('p','footnote',r.policy.name+' · v'+r.version+' · '+r.status+' · 试运行命中 '+r.shadow_hits));const edit=el('textarea');edit.rows=4;edit.style.width='100%';edit.setAttribute('aria-label',r.policy.name+'规则内容');edit.value=JSON.stringify(r.policy,null,2);line.append(edit);
   for(const action of ['shadow','active','paused','rollback','edit','delete']){const names={shadow:'试运行',active:'启用',paused:'暂停',rollback:'回退',edit:'保存修订',delete:'删除规则'};const button=el('button','text-button',names[action]);button.type='button';button.onclick=async()=>{try{const path=familyPath()+'/adaptive-rules/'+r.id;await api(action==='edit'||action==='delete'?path:path+'/status',{method:action==='edit'?'PUT':action==='delete'?'DELETE':'POST',...(action==='delete'?{}:{body:JSON.stringify(action==='edit'?JSON.parse(edit.value):{status:action})})});$('load-scene-care').click();}catch(e){toast(e.message);}};line.append(button);}box.append(line);
  }
  const labels={shadow:'试运行命中（未出声）',submitted:'已提交音箱（尚无听到声音回执）',not_confirmed:'未确认播报',reserved:'已预留，尚未确认播报',preference_saved:'已记住偏好',nothing_to_remind:'物品已准备，无需提醒'};
  for(const event of value.events.slice().reverse().slice(0,10))box.append(el('p','footnote',formatTime(event.at)+' · '+(labels[event.status]||event.status)+' · '+(event.message||'')+(event.error?' · '+event.error:'')));
 }catch(e){box.append(el('p','footnote',e.message));}
};

$('load-agent-memory').onclick=async()=>{
 const box=$('agent-memory-body');box.replaceChildren();
 try{const v=await api(familyPath()+'/agent-memory');box.append(el('p','footnote','长期记忆与待办分开保存。修改后两个语音/对话入口都会读取；不会自动执行这里的文字。'));
 const input=el('textarea');input.style.width='100%';input.rows=12;input.setAttribute('aria-label','家庭长期记忆 JSON');input.value=JSON.stringify(v.value.profile||{},null,2);box.append(input);
 const save=el('button','text-button','保存长期记忆');save.type='button';save.onclick=async()=>{try{await api(familyPath()+'/agent-memory',{method:'PUT',body:JSON.stringify({profile:JSON.parse(input.value)})});toast('长期记忆已更新');}catch(e){toast(e.message);}};box.append(save);
 const clear=el('button','text-button','清空长期记忆');clear.type='button';clear.onclick=async()=>{try{await api(familyPath()+'/agent-memory',{method:'DELETE'});input.value='{}';toast('记忆已清空，正式待办仍保留');}catch(e){toast(e.message);}};box.append(clear);
 }catch(e){box.append(el('p','footnote',e.message));}
};

$('load-voiceprints').onclick=async()=>{
 const box=$('voiceprints-body');box.replaceChildren();try{const v=await api(familyPath()+'/voiceprints');box.append(el('p','footnote','仅在家人知情后开启；保存加密声纹向量与最近一句转写，不保存原音频。不确定的片段不归组。标注且匹配通过后，身份用于理解“我”和待办负责人；不替代管理员权限。未标注或匹配不清时保持未知。'));
 const toggle=el('button','text-button',v.collecting?'停止收集声纹':'家人已知情，开启匿名声纹聚类');toggle.type='button';toggle.onclick=async()=>{try{await api(familyPath()+'/voiceprints-collection',{method:'PUT',body:JSON.stringify({enabled:!v.collecting,consent:!v.collecting})});$('load-voiceprints').click();}catch(e){toast(e.message);}};box.append(toggle);
 for(const p of v.profiles){const row=el('div');row.append(el('p','footnote',p.name+' · '+p.samples+'段 · '+(p.labeled?'已标注':'未标注')+' · 最近原话：'+(p.example||'暂无')));const name=el('input');name.value=p.labeled?p.name:'';name.placeholder='确认是谁，例如姚鑫磊';name.setAttribute('aria-label',p.name+'的姓名');row.append(name);
 const save=el('button','text-button','确认此声音属于该家人');save.type='button';save.onclick=async()=>{try{await api(familyPath()+'/voiceprints/'+p.id+'/label',{method:'PUT',body:JSON.stringify({name:name.value,consent:true})});$('load-voiceprints').click();}catch(e){toast(e.message);}};row.append(save);
 const del=el('button','text-button','删除该组声纹');del.type='button';del.onclick=async()=>{try{await api(familyPath()+'/voiceprints/'+p.id,{method:'DELETE'});$('load-voiceprints').click();}catch(e){toast(e.message);}};row.append(del);box.append(row);}
 }catch(e){box.append(el('p','footnote',e.message));}
};


$("all-settings").onclick=()=>$("all-settings-dialog").showModal();
