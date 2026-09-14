(function () {
  var calendar = null, shown = '';
  function render() {
    if (!calendar) return;
    var parts = new Intl.DateTimeFormat('en-US', {timeZone:'Asia/Shanghai', month:'2-digit', day:'2-digit'}).formatToParts(new Date());
    var month = parts.filter(function(p){return p.type === 'month';})[0].value;
    var day = parts.filter(function(p){return p.type === 'day';})[0].value;
    var key = month + '-' + day;
    if (key === shown) return;
    shown = key;
    document.getElementById('history-date').textContent = Number(month) + '月' + Number(day) + '日';
    var box = document.getElementById('history-events');
    while (box.firstChild) box.removeChild(box.firstChild);
    var rows = (calendar[key] || []).slice().sort(function(a,b){var useful=/科学|科技|铁路|火车|图书|博物|大学|航天|卫星|电子|文化|发现|发明/;return Number(useful.test(b.text))-Number(useful.test(a.text)) || b.year-a.year;}).slice(0,3);
    if (!rows.length) { box.textContent = '今天暂未收录中国历史事件，明天再来翻一页。'; return; }
    rows.forEach(function(row) {
      var item = document.createElement('article'), year = document.createElement('strong'), body = document.createElement('p'), link = document.createElement('a');
      item.className = 'history-event';
      year.textContent = (row.year < 0 ? '公元前' + Math.abs(row.year) : row.year) + '年';
      body.textContent = row.text;
      link.textContent = '史料来源 ↗'; link.href = row.source; link.target = '_blank'; link.rel = 'noreferrer';
      item.appendChild(year); item.appendChild(body); item.appendChild(link); box.appendChild(item);
    });
  }
  fetch('/dashboard-assets/history-days.json').then(function(r){if(!r.ok)throw new Error('history');return r.json();}).then(function(data){calendar=data;render();}).catch(function(){document.getElementById('history-events').textContent='历史卡片暂未加载，请刷新后再看。';});
  setInterval(render, 30000);
  document.addEventListener('visibilitychange', render);
}());


/* Fit all entries when possible; otherwise page the history card independently. */
(function () {
  var box=document.getElementById('history-events'),card=box.parentElement;
  var controls=document.createElement('div'),previous=document.createElement('button'),next=document.createElement('button'),label=document.createElement('span');
  controls.className='history-controls';controls.hidden=true;
  previous.textContent='‹';previous.setAttribute('aria-label','上一条历史');next.textContent='›';next.setAttribute('aria-label','下一条历史');
  previous.type=next.type='button';controls.appendChild(previous);controls.appendChild(label);controls.appendChild(next);card.insertBefore(controls,box.nextSibling);
  var index=0,cycling=false,pauseUntil=0,last=Date.now(),signature='';
  function entries(){return Array.prototype.slice.call(box.querySelectorAll('.history-event'));}
  function display(){var rows=entries();if(!rows.length)return;index=(index+rows.length)%rows.length;rows.forEach(function(row,i){row.hidden=cycling&&i!==index;});label.textContent=(index+1)+' / '+rows.length;box.scrollTop=0;}
  function fit(){var rows=entries();var sig=box.clientWidth+':'+box.clientHeight+':'+rows.map(function(r){return r.textContent;}).join('|');if(sig===signature)return;signature=sig;rows.forEach(function(r){r.hidden=false;});cycling=rows.length>1&&box.scrollHeight>box.clientHeight+2;controls.hidden=!cycling;card.classList.toggle('history-cycling',cycling);display();last=Date.now();}
  function pause(){pauseUntil=Date.now()+30000;}
  previous.onclick=function(){pause();index--;display();};next.onclick=function(){pause();index++;display();};
  ['pointerdown','touchstart','wheel','keydown','focusin'].forEach(function(event){card.addEventListener(event,pause,{passive:true});});
  var hovered=false;card.addEventListener('mouseenter',function(){hovered=true;});card.addEventListener('mouseleave',function(){hovered=false;pause();});
  window.addEventListener('resize',function(){signature='';fit();});
  new MutationObserver(function(){signature='';fit();}).observe(box,{childList:true});
  if(window.ResizeObserver)new ResizeObserver(function(){fit();}).observe(box);
  setInterval(function(){fit();var now=Date.now();if(!cycling||document.hidden||hovered||card.contains(document.activeElement)||now<pauseUntil||document.querySelector('dialog[open]')||matchMedia('(prefers-reduced-motion: reduce)').matches){last=now;return;}if(now-last>=12000){index++;display();last=now;}},1000);
  fit();
}());
