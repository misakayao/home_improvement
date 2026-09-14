'use strict';
const $=id=>document.getElementById(id), {Segmenter,wav}=RecordingVAD;
let stream,context,node,source,detector,timer,epoch=0,running=false,starting=false,queue=[],busy=false,controller,records=0,ready=false;
function status(t){$('status').textContent=t;}function error(t){$('error').textContent=t;}
function element(tag,text,cls){const e=document.createElement(tag);if(text)e.textContent=text;if(cls)e.className=cls;return e;}
async function api(path,options={}){const r=await fetch('/dashboard'+path,{...options,credentials:'same-origin',headers:{'X-Dashboard-Request':'1',...options.headers}});const b=await r.json();if(!r.ok)throw new Error(typeof b.detail==='string'?b.detail:'请求未完成');return b;}
async function init(){try{await api('/session');const fs=await api('/families');$('family').replaceChildren(...fs.map(f=>new Option(f.name,f.id)));ready=fs.length>0;if(!ready)error('请先配置家庭');}catch{error('请先点右上角管理登录，登录后回到这里刷新。日常首页仍无需密码。');}}
function stop(reason='已停止收音，未完成的音频已丢弃；已转写文字保留。'){
 epoch++;running=false;starting=false;clearTimeout(timer);controller?.abort();controller=null;
 stream?.getTracks().forEach(t=>t.stop());stream=null;node?.disconnect();source?.disconnect();context?.close().catch(()=>{});context=null;node=null;source=null;detector?.reset();detector=null;
 for(const job of queue)job.note.textContent='收音已停止，此段未识别';queue=[];
 document.body.dataset.active='false';$('start').disabled=false;$('stop').disabled=true;$('family').disabled=false;$('silence').disabled=false;$('threshold').disabled=false;status(reason);
}
async function start(){
 if(running||starting)return;if(!ready){await init();if(!ready)return;}
 if(!$('consent').checked){error('请先告知家人并勾选本次收音确认。');return;}
 if(!window.isSecureContext||!navigator.mediaDevices?.getUserMedia){error('麦克风需要 HTTPS 或本机 localhost 地址，请在本机打开 http://127.0.0.1:18080/recording；局域网设备请用 HTTPS。');return;}
 starting=true;$('start').disabled=true;$('stop').disabled=false;const token=++epoch;error('');
 try{
  await api('/session');if(token!==epoch)return;
  const media=await navigator.mediaDevices.getUserMedia({audio:{channelCount:1,echoCancellation:true,noiseSuppression:true,autoGainControl:true},video:false});
  if(token!==epoch){media.getTracks().forEach(t=>t.stop());return;}stream=media;
  context=new AudioContext();if(context.sampleRate<16000)throw new Error('麦克风采样率过低');
  await context.audioWorklet.addModule('/dashboard-assets/capture-worklet.js');if(token!==epoch)return;
  detector=new Segmenter({silence:Number($('silence').value),threshold:Number($('threshold').value),onSegment:enqueue,onState:t=>{if(running)status(t+(busy?' · 上一段识别中':''));}});
  node=new AudioWorkletNode(context,'family-capture');source=context.createMediaStreamSource(stream);
  node.port.onmessage=e=>{if(running&&token===epoch)detector.push(e.data);};source.connect(node);node.connect(context.destination);
  await context.resume();if(token!==epoch)return;running=true;starting=false;
  document.body.dataset.active='true';for(const id of ['family','silence','threshold'])$(id).disabled=true;
  stream.getTracks().forEach(t=>t.onended=()=>stop('麦克风已断开，请重新开启。'));
  status('等待说话 · 麦克风已开启');timer=setTimeout(()=>stop('本次30分钟收音已结束，请按需重新开启。'),30*60*1000);
 }catch(e){if(token===epoch){stop();error('收音未开启：'+e.message);}}
}
function enqueue(samples){
 if(queue.length>=3||records>=30){stop('片段积压或已达30段，收音暂停。请处理/清空后重新开启。');return;}
 $('empty')?.remove();records++;
 const card=element('article',null,'segment'),note=element('p','等待本地识别','hint'),text=element('textarea');text.setAttribute('aria-label','转写原文，可修正');text.hidden=true;
 const analyze=element('button','整理为待办草稿');analyze.hidden=true;
 const drafts=element('div');card.append(element('h3','语音片段 '+records),note,text,analyze,drafts);$('segments').prepend(card);
 const job={audio:wav(samples),note,text,analyze,drafts,token:epoch,family:$('family').value,auto:$('analyze').checked};
 analyze.onclick=()=>analyzeJob(job);queue.push(job);pump();
}
async function pump(){
 if(busy)return;busy=true;
 try{while(queue.length){const job=queue.shift();controller=new AbortController();job.note.textContent='正在本地转写…';
  try{const result=await api('/recording/transcribe',{method:'POST',headers:{'Content-Type':'audio/wav'},body:job.audio,signal:controller.signal});
   if(job.token!==epoch){job.note.textContent='本次已停止，结果已丢弃';continue;}
   job.text.value=result.transcript;job.text.hidden=false;job.analyze.hidden=!result.transcript;job.note.textContent=result.transcript?'转写完成，可修正后整理':'未识别到明确语音';
   if(job.auto&&result.transcript)await analyzeJob(job);
  }catch(e){job.note.textContent=e.name==='AbortError'?'已取消识别':e.message+'；可重新说这一段。';if(e.name!=='AbortError')stop('识别异常，收音已暂停。');}
  finally{job.audio=null;controller=null;}
 }}finally{busy=false;if(running)status('等待说话 · 麦克风已开启');}
}
async function analyzeJob(job){
 if(!job.text.value.trim())return;job.analyze.disabled=true;
 job.note.textContent='正在发送转写文字并整理草稿…';
 try{const data=await api('/recording/drafts',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:job.text.value})});
  const family=await api('/families/'+job.family);job.drafts.replaceChildren();
  job.note.textContent=data.tasks.length?'草稿尚未保存，请补全并逐项确认。':'没有提取到明确待办。';
  for(const task of data.tasks)renderDraft(job,family,task);
 }catch(e){job.note.textContent=e.message;}finally{job.analyze.disabled=false;}
}
function renderDraft(job,family,task){
 const form=element('form',null,'draft');const title=element('input');title.value=task.title;title.required=true;title.maxLength=200;
 const person=element('select'),child=element('select'),due=element('input');due.type='datetime-local';due.required=true;
 person.append(new Option('请选择负责人',''));child.append(new Option('请选择关联孩子',''));person.required=child.required=true;
 family.members.filter(m=>m.active).forEach(m=>person.append(new Option(m.name,m.id)));family.children.forEach(c=>child.append(new Option(c.name,c.id)));
 const hint=element('p','原话负责人：'+(task.person||'未明确')+'；时间：'+(task.time_text||'未明确'),'hint');
 const wrap=(label,input)=>{const l=element('label',label);l.append(input);return l;};const submit=element('button','确认保存待办'),dismiss=element('button','丢弃','secondary'),msg=element('p');dismiss.type='button';dismiss.onclick=()=>form.remove();
 form.append(element('blockquote',task.quote),hint,wrap('要做的事',title),wrap('负责人',person),wrap('关联孩子（现有待办必填）',child),wrap('截止时间（北京时间）',due),submit,dismiss,msg);
 form.onsubmit=async e=>{e.preventDefault();submit.disabled=true;
  try{const r=await api('/families/'+job.family+'/tasks',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({title:title.value,assignee_id:Number(person.value),child_id:Number(child.value),due_at:new Date(due.value+':00+08:00').toISOString()})});msg.textContent='已保存 T'+r.id;for(const n of form.querySelectorAll('input,select,button'))n.disabled=true;
  }catch(e){msg.textContent='保存结果待核实：'+e.message+'。请查看首页待办后再操作，避免重复保存。';}
 };job.drafts.append(form);
}
$('start').onclick=start;$('stop').onclick=()=>stop();$('clear').onclick=()=>{stop();$('segments').replaceChildren();records=0;};
$('consent').onchange=()=>{if(!$('consent').checked)stop();};
window.addEventListener('pagehide',()=>stop());document.addEventListener('visibilitychange',()=>{if(document.hidden&&(running||starting))stop('页面已隐藏，收音自动停止。');});init();
