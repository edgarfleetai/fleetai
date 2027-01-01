/* Isolated walkthrough: fictional manual contacts in volatile memory only. No network or storage. */
(() => {
  "use strict";
  const $=s=>document.querySelector(s), root=$("#stage"), steps=$("#steps"), label=$("#stepLabel"), msg=$("#msg");
  const stages=["Приглашение","Контакты","Документы","Подтверждение","Проверка владельцем","Договор","Акт передачи","Личный кабинет"];
  let stage=0, contacts=false, docs=false, phone=false, approved=false, signed=false, accepted=false;
  const blank=()=>({fullName:"",phone:"",second:"",birth:""});
  let fields=blank();
  const example={fullName:"Иванов Иван Тестовый",phone:"+7 (000) 000-00-01",second:"+7 (000) 000-00-02",birth:"1990-01-01"};
  const esc=x=>String(x).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const validPhone=x=>/^[+0-9 ()-]+$/.test(x)&&[10,11].includes(x.replace(/[^0-9]/g,"").length);
  function validContacts(){return fields.fullName.trim().length>=4&&validPhone(fields.phone)&&(!fields.second.trim()||validPhone(fields.second))&&/^\d{4}-\d{2}-\d{2}$/.test(fields.birth);}

  const btn=(id,text,disabled=false,extra="lime")=>`<button type="button" class="btn ${extra} wide" id="${id}" ${disabled?"disabled":""}>${text}</button>`;
  const input=(id,title,type,placeholder,max,mode)=>`<label for="${id}">${title}<input id="${id}" class="inp" type="${type}" value="${esc(fields[id])}" placeholder="${placeholder}" maxlength="${max}" inputmode="${mode}" autocomplete="off" spellcheck="false"></label>`;
  const back=()=>btn("back","Назад",false,"");
  const controls=(primary,withBack=true)=>`<div class="actions">${primary}${withBack?back():""}</div>`;
  const set=(sel,fn)=>{const x=$(sel);if(x)x.onclick=fn;};
  function next(){stage=Math.min(stage+1,stages.length-1);render();}
  function previous(){stage=Math.max(stage-1,0);render();}
  function render(){
    label.textContent=`Шаг ${stage+1} из ${stages.length} · ${stages[stage]}`;
    steps.innerHTML=stages.map((_,i)=>`<span class="${i<=stage?"done":""}"></span>`).join("");
    msg.textContent="";
    if(stage===0){
      root.innerHTML=`<section class="card"><div class="lbl">Приглашение к аренде</div><h1 class="intro">Возьми машину в Клевер Парке</h1><p class="muted">Оформи заявку, пройди проверку и ознакомься с договором. Добавь этот тестовый сайт на экран «Домой» для удобства.</p><div class="row"><span>Автомобиль</span><b>Kia Rio · ДЕМО</b></div><div class="row"><span>Аренда</span><b>13 000 ₽ / нед.</b></div><div class="row"><span>Статус</span><b>Демонстрационная машина</b></div>${controls(btn("next","Начать регистрацию"),false)}</section>`;
    }else if(stage===1){
      root.innerHTML=`<section class="card"><h2>Контактные данные</h2><p class="muted">Введите вымышленные данные вручную или используйте автозаполнение. Настоящие персональные данные не вводите. Значения остаются только в памяти этой страницы и нигде не сохраняются.</p>${input("fullName","Фамилия, имя, отчество","text","Иванов Иван Тестовый",100,"text")}${input("phone","Основной телефон","tel","+7 (000) 000-00-01",24,"tel")}${input("second","Дополнительный телефон (необязательно)","tel","+7 (000) 000-00-02",24,"tel")}${input("birth","Дата рождения","date","",10,"none")}${btn("fill","Заполнить тестовыми данными",false,"")}${controls(btn("next","Продолжить",!validContacts()))}</section>`;
      for(const id of Object.keys(fields))$("#"+id).oninput=e=>{fields[id]=e.target.value;contacts=validContacts();phone=approved=signed=accepted=false;$("#next").disabled=!contacts;};
      set("#fill",()=>{fields={...example};contacts=true;phone=approved=signed=accepted=false;render();});
    }else if(stage===2){
      root.innerHTML=`<section class="card"><h2>Документы</h2><p class="muted">Пример обязательных документов. В реальные файлы и номера здесь не вносятся.</p><div class="row"><span>Паспорт</span><b>${docs?"Добавлен пример ✓":"Не добавлен"}</b></div><div class="row"><span>Водительское удостоверение</span><b>${docs?"Добавлен пример ✓":"Не добавлено"}</b></div><div class="row"><span>Документы для работы в такси</span><b>${docs?"Пример ✓":"При необходимости"}</b></div>${btn("fill","Добавить учебные документы",docs,"")}${controls(btn("next","Продолжить",!docs))}</section>`;
      set("#fill",()=>{docs=true;render();});
    }else if(stage===3){
      root.innerHTML=`<section class="card"><h2>Подтверждение номера и заявка</h2><p class="muted">В рабочей версии потребуется подтверждение основного номера, согласование обработки необходимых данных и отправка заявки владельцу. Здесь SMS не отправляется и согласие не является юридическим.</p><div class="note">Тестовый код: <b>246810</b></div><label>Введите учебный код<input id="code" class="inp" inputmode="numeric" maxlength="6" autocomplete="off" placeholder="000000"></label><label class="check"><input id="consent" type="checkbox"> Я ознакомился с правилами теста и подтверждаю учебную заявку.</label>${controls(btn("verify","Подтвердить и отправить учебную заявку"))}</section>`;
      set("#verify",()=>{if($("#code").value!=="246810"){msg.textContent="Введите учебный код 246810.";return;}if(!$("#consent").checked){msg.textContent="Подтвердите ознакомление с правилами теста.";return;}phone=true;next();});
    }else if(stage===4){
      root.innerHTML=`<section class="card"><h2>Заявка на проверке</h2><div class="note ok">Учебная заявка отправлена. Аренда пока не началась.</div><p class="muted">В рабочем приложении владелец сверяет документы и условия аренды. Для теста можешь сам перейти на его сторону и подтвердить заявку.</p><div class="row"><span>ФИО</span><b>${esc(fields.fullName)}</b></div><div class="row"><span>Документы</span><b>Учебные</b></div><div class="row"><span>Машина</span><b>Kia Rio · ДЕМО</b></div>${controls(btn("approve","Подтвердить заявку как владелец"))}</section>`;
      set("#approve",()=>{if(phone){approved=true;next();}});
    }else if(stage===5){
      root.innerHTML=`<section class="card"><h2>Договор аренды автомобиля</h2><div class="note warn">Учебный черновик, не юридический документ и не подписанный договор. Перед использованием необходима юридическая проверка.</div><div class="contract">
      <h3>1. Стороны и автомобиль</h3><p>Клевер Парк (данные арендодателя уточняются) предоставляет арендатору ${esc(fields.fullName)} (учебные данные) автомобиль Kia Rio · ДЕМО без экипажа. Реальные VIN, госномер, срок и реквизиты указываются перед подписанием.</p>
      <h3>2. Оплата и баланс</h3><p>Учебный тариф 13 000 ₽ в неделю. При подтверждённом отрицательном балансе уведомление направляется сразу, а водитель получает 2 часа на пополнение. При непогашении может быть предусмотрено ограничение следующего запуска только безопасно, на припаркованном автомобиле с заглушённым двигателем, никогда в движении. Реальная блокировка не подключена.</p>
      <h3>3. Допуск и территория</h3><p>Управление только арендатором; передача руля и субаренда без письменного разрешения запрещены. Разрешённая зона: Набережные Челны и 100 км от официальной границы города; за пределами — только по предварительному письменному согласованию. Метод измерения и карта зоны прилагаются к рабочему договору.</p>
      <h3>4. Договорные неустойки (предварительные условия)</h3><ul><li>Передача руля третьему лицу — 15 000 ₽.</li><li>Несогласованный выезд за пределы зоны — 5 000 ₽.</li><li>Намеренное отключение GPS — 10 000 ₽.</li><li>Сокрытие ДТП — 10 000 ₽.</li></ul><p>Только после проверки обстоятельств с возможностью возражения. Неустойки отделяются от штрафов ГИБДД. Ущерб, эвакуация и иные подтверждённые расходы — отдельно в предусмотренных законом случаях, за вычетом страхового возмещения, без двойного взыскания.</p>
      <h3>5. ДТП, ремонт и возврат</h3><p>Немедленно сообщить о ДТП, поломке и штрафе, соблюдать правила безопасности и страхования, не согласовывать ремонт без разрешения. Обычный износ оплачивает парк; виновный ущерб рассматривается отдельно. Передача и возврат оформляются актом, с осмотром и фиксацией состояния. Срок аренды, залог и порядок расторжения согласуются индивидуально.</p>
      <h3>6. Электронное оформление</h3><p>Рабочее электронное подписание требует идентификации, согласованных правил электронной подписи и неизменяемой версии документа. В тесте это имитация.</p></div>
      <label class="check"><input type="checkbox" id="read"> Я прочитал тестовый договор.</label><div class="note">Код учебной подписи: <b>135790</b></div><label>Код<input id="signcode" class="inp" maxlength="6" inputmode="numeric" autocomplete="off" placeholder="000000"></label>${controls(btn("sign","Подписать учебный договор"))}</section>`;
      set("#sign",()=>{if(!approved||!$("#read").checked||$("#signcode").value!=="135790"){msg.textContent="Отметьте ознакомление и введите учебный код 135790.";return;}signed=true;next();});
    }else if(stage===6){
      root.innerHTML=`<section class="card"><h2>Акт приёма-передачи</h2><p class="muted">Перед началом аренды проверяются автомобиль, пробег, комплектность и повреждения. Здесь все значения вымышлены.</p><div class="row"><span>Автомобиль</span><b>Kia Rio · ДЕМО</b></div><div class="row"><span>Пробег</span><b>100 000 км · пример</b></div><div class="row"><span>Ключи / документы</span><b>Пример</b></div><label class="check"><input type="checkbox" id="act"> Подтверждаю учебный осмотр и принимаю демонстрационную машину.</label>${controls(btn("accept","Подтвердить акт и открыть кабинет"))}</section>`;
      set("#accept",()=>{if(!signed||!$("#act").checked){msg.textContent="Подтвердите учебный осмотр.";return;}accepted=true;next();});
    }else{
      root.innerHTML=`<div class="note ok"><b>Тест успешно завершён!</b><br>Регистрация, подтверждение, договор и акт пройдены. Настоящая аренда не создана.</div><section class="card"><div class="lbl">Баланс · демонстрация</div><div class="big">0 ₽</div><p class="muted">Никаких начислений и платежей.</p></section><section class="card"><div class="row"><span>Водитель</span><b>${esc(fields.fullName)}</b></div><div class="row"><span>Машина</span><b>Kia Rio · ДЕМО</b></div><div class="row"><span>Тариф</span><b>13 000 ₽ / нед.</b></div><div class="row"><span>Договор</span><b>Учебный ✓</b></div><div class="row"><span>Акт передачи</span><b>Учебный ✓</b></div></section><section class="card"><h2>Пополнить баланс</h2>${btn("nonePay","Оплатить картой или СБП",true)}<p class="muted">Нет подключения к банку.</p></section><section class="card"><h2>Штрафы и уведомления</h2><p class="muted">Штрафов пока нет.</p>${btn("nonePush","Включить уведомления",true,"")}</section><section class="card"><h2>Отправить расход</h2>${btn("noneExpense","Отправить на проверку",true,"")}</section><section class="card"><h2>История</h2><p class="muted">В учебном кабинете операций нет.</p></section>`;
      if(!accepted){stage=0;render();return;}
    }
    set("#next",()=>{if((stage===1&&!contacts)||(stage===2&&!docs))return;next();});
    set("#back",previous);
    window.scrollTo(0,0);
  }
  set("#reset",()=>{stage=0;fields=blank();contacts=docs=phone=approved=signed=accepted=false;render();});
  render();
})();
