const $=id=>document.getElementById(id)
let ru=localStorage.lang==='ru'||(!localStorage.lang&&navigator.language.startsWith('ru'))
const t=(a,b)=>ru?a:b
const pages={
 docs:t('Обзор','Overview'),quickstart:t('Быстрый старт','Quickstart'),
 weather:t('Погода','Weather'),forecast:t('Прогноз','Forecast'),locations:t('Города','Locations'),
 status:t('Статус','Status'),changelog:t('История изменений','Changelog')}
const page=location.pathname.slice(1).replace('.html','')||'docs'
const endpoint=({status:'health',locations:'locations',forecast:'forecast'})[page]||'weather'
const url='/api/v1/'+endpoint
document.documentElement.lang=ru?'ru':'en'
document.documentElement.classList.toggle('dark',localStorage.theme==='dark')
$('theme').onclick=()=>localStorage.theme=document.documentElement.classList.toggle('dark')?'dark':'light'
$('lang').textContent=ru?'EN':'RU'
$('lang').onclick=()=>{localStorage.lang=ru?'en':'ru';location.reload()}
$('status').textContent=pages.status
$('nav').innerHTML=Object.entries(pages).map(([k,v],i)=>(i===0?'<b>'+t('Документация','Documentation')+'</b>':i===2?'<b>API</b>':i===5?'<b>'+t('Сервис','Service')+'</b>':'')+'<a class="'+(page===k?'active':'')+'" href="/'+k+'">'+v+'</a>').join('')
$('title').textContent=page==='docs'?t('Погодные данные','Weather data API'):pages[page]||'404'
$('intro').textContent=page==='changelog'?t('Версия 1.0 • Добавлены три набора данных.','Version 1.0 • Three datasets released.'):t('Примеры ответов в JSON. Скопируйте запрос и запустите его без ключа API. Погодные данные демонстрационные.','Explore sample JSON responses. Copy a request and run it without an API key. Weather data is simulated.')
$('endpoint').textContent=url
$('endpoint').href=url
const full=location.origin+url
const samples={curl:'curl -fsS '+full,Python:'from urllib.request import urlopen\nprint(urlopen("'+full+'").read().decode())',JavaScript:'fetch("'+full+'")\n  .then(r => r.json()).then(console.log)'}
let current
for(const [key,value] of Object.entries(samples)){
 const btn=document.createElement('button')
 btn.textContent=key
 btn.onclick=()=>{if(current)current.className='';current=btn;btn.className='active';$('sample').textContent=value}
 $('tabs').append(btn)
 if(key==='curl')btn.click()
}
$('copy').textContent=t('Копировать','Copy')
$('copy').onclick=async()=>{await navigator.clipboard.writeText($('sample').textContent);$('copy').textContent='✓';setTimeout(()=>$('copy').textContent=t('Копировать','Copy'),1200)}
fetch(url).then(r=>{if(!r.ok)throw Error();return r.json()}).then(data=>{$('json').textContent=JSON.stringify(data,null,2);$('response').textContent='HTTP 200 · application/json'}).catch(()=>$('response').textContent=t('Ошибка запроса','Request failed'))
