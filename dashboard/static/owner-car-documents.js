/* Private documents stay on this device. No uploads or network synchronization. */
const CAR_DOC_TYPES=[["sts","СТС"],["pts","ПТС / ЭПТС"],["authority","Доверенность / договор собственности"],["license","Лицензия / разрешение"],["insurance","ОСАГО / КАСКО"]];
function carDocDb(){
  return new Promise((resolve,reject)=>{
    const req=indexedDB.open("fleet-owner-vehicle-documents-v1",1);
    req.onupgradeneeded=()=>req.result.createObjectStore("files");
    req.onsuccess=()=>resolve(req.result);req.onerror=()=>reject(req.error);
  });
}
async function carDocStore(mode,fn){
  const db=await carDocDb();
  return new Promise((resolve,reject)=>{
    const tx=db.transaction("files",mode);let req;
    try{req=fn(tx.objectStore("files"));}catch(e){db.close();reject(e);return;}
    tx.oncomplete=()=>{db.close();resolve(req.result);};
    tx.onabort=tx.onerror=()=>{db.close();reject(tx.error||req.error);};
  });
}
async function carDocKey(password,salt){
  const base=await crypto.subtle.importKey("raw",new TextEncoder().encode(password),"PBKDF2",false,["deriveKey"]);
  return crypto.subtle.deriveKey({name:"PBKDF2",salt,iterations:600000,hash:"SHA-256"},base,{name:"AES-GCM",length:256},false,["encrypt","decrypt"]);
}
function carDocDownload(bytes,name,type){
  const u=URL.createObjectURL(new Blob([bytes],{type})),a=document.createElement("a");
  a.href=u;a.download=name;document.body.appendChild(a);a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(u),60000);
}
async function carDocPanel(code,getJSON,esc){
  const root=document.getElementById("carDocsPanel");
  if(!root||root.dataset.car!==code)return;
  try{
    const {record:r}=await getJSON("/api/v4/cars/"+encodeURIComponent(code)+"/documents");
    if(!root.isConnected)return;
    const fs=[["Код парка",r.car_code],["Марка",r.car_make],["Модель",r.car_model],["Год",r.car_year],["Цвет",r.color],["Госномер по договору",r.car_plate],["VIN",r.car_vin],["СТС",r.car_sts],["Основание владения",r.authority],["Срок доверенности",r.authority_expiry]];
    root.innerHTML=`<div class="kv">${fs.map(([label,value])=>`<div><div class="l">${esc(label)}</div><div class="v">${value?esc(value):'<span style="color:var(--muted)">Нужно уточнить</span>'}</div></div>`).join("")}</div>
      ${r.car_plate&&r.plate_in_fleet&&r.car_plate.toUpperCase().replace(/\s/g,"")!==r.plate_in_fleet.toUpperCase().replace(/\s/g,"")?'<div class="note warn">Госномер в договоре отличается от базы: сверьте СТС перед выдачей.</div>':""}
      <h2>Лицензия в существующей системе</h2><p>${r.license_present?`<a class="btn" href="/api/v4/cars/${encodeURIComponent(code)}/documents/license">Скачать имеющийся PDF</a>`:"Не прикреплена в существующей системе."}</p>
      <h2>Документы на этом устройстве</h2><div class="note">Файлы шифруются вашим паролем и сохраняются только в этом браузере, не передаются на сервер и не синхронизируются. При очистке данных сайта файлы исчезнут. Сохраните оригиналы отдельно. Водители эти файлы не увидят. Данные договоров пока берутся из проверенного реестра, а не из загруженных файлов.</div>
      <label class="field">Пароль для шифрования / просмотра (не менее 12 символов)<input id="carDocPassword" type="password" class="inp" autocomplete="off"></label>
      <div id="carDocRows"></div><div id="carDocMessage" role="status" class="note"></div>`;
    const rows=root.querySelector("#carDocRows"),status=root.querySelector("#carDocMessage"),password=root.querySelector("#carDocPassword");
    const redraw=async()=>{
      rows.replaceChildren();
      for(const [kind,label] of CAR_DOC_TYPES){
        const id=code+":"+kind,old=await carDocStore("readonly",s=>s.get(id));if(!root.isConnected)return;
        const row=document.createElement("div");row.className="row glass";
        const title=document.createElement("span");title.textContent=label+(old?" · сохранён локально":" · нет файла");row.appendChild(title);
        const file=document.createElement("input");file.type="file";file.accept=".pdf,.jpg,.jpeg,.png";file.setAttribute("aria-label","Прикрепить "+label);
        file.addEventListener("change",async()=>{
          try{
            const f=file.files[0];if(!f)return;
            if(password.value.length<12)throw Error("Введите пароль не короче 12 символов.");
            if(f.size===0||f.size>10*1024*1024||!["application/pdf","image/jpeg","image/png"].includes(f.type))throw Error("Нужен PDF, JPG или PNG до 10 МБ.");
            const bytes=new Uint8Array(await f.arrayBuffer());
            const pdf=f.type==="application/pdf"&&new TextDecoder().decode(bytes.slice(0,5))==="%PDF-";
            const jpg=f.type==="image/jpeg"&&bytes[0]===255&&bytes[1]===216&&bytes[2]===255;
            const png=f.type==="image/png"&&[137,80,78,71,13,10,26,10].every((v,i)=>bytes[i]===v);
            if(!pdf&&!jpg&&!png)throw Error("Формат файла не соответствует содержимому.");
            if(old&&!confirm("Заменить локальную копию документа?"))return;
            const salt=crypto.getRandomValues(new Uint8Array(16)),iv=crypto.getRandomValues(new Uint8Array(12)),key=await carDocKey(password.value,salt);
            const meta=new TextEncoder().encode(JSON.stringify({name:f.name,type:f.type}));
            const payload=new Uint8Array(4+meta.length+bytes.length);new DataView(payload.buffer).setUint32(0,meta.length);payload.set(meta,4);payload.set(bytes,4+meta.length);
            const cipher=await crypto.subtle.encrypt({name:"AES-GCM",iv,additionalData:new TextEncoder().encode(id)},key,payload);
            await carDocStore("readwrite",s=>s.put({salt,iv,cipher},id));password.value="";status.textContent="Документ сохранён только на этом устройстве.";await redraw();
          }catch(e){status.textContent=e.message;}finally{file.value="";}
        });
        row.appendChild(file);
        if(old){
          const download=document.createElement("button");download.className="btn";download.textContent="Скачать";
          download.onclick=async()=>{try{
            if(password.value.length<12)throw Error("Введите пароль.");
            const key=await carDocKey(password.value,old.salt),plain=await crypto.subtle.decrypt({name:"AES-GCM",iv:old.iv,additionalData:new TextEncoder().encode(id)},key,old.cipher);
            const size=new DataView(plain).getUint32(0),meta=JSON.parse(new TextDecoder().decode(plain.slice(4,4+size)));
            carDocDownload(plain.slice(4+size),meta.name,meta.type);password.value="";status.textContent="Файл подготовлен.";
          }catch(_){status.textContent="Не удалось открыть: проверьте пароль.";}};row.appendChild(download);
          const del=document.createElement("button");del.className="btn";del.textContent="Удалить локальную копию";
          del.onclick=async()=>{if(confirm("Удалить только локальную копию? Оригинал не изменится.")){await carDocStore("readwrite",s=>s.delete(id));await redraw();}};row.appendChild(del);
        }
        rows.appendChild(row);
      }
    };
    await redraw();
  }catch(e){if(root.isConnected){root.innerHTML='<div class="note warn">Не удалось загрузить документы.</div>';}}
}
