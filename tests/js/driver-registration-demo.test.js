const {test}=require("node:test");
const assert=require("node:assert/strict");
const vm=require("node:vm");
const fs=require("node:fs");
const path=require("node:path");

test("demo goes from invite to cabinet without networking or persistent data",()=>{
  const fixed={stage:{},steps:{},stepLabel:{},msg:{},reset:{}};
  let nodes={};
  let markup="";
  Object.defineProperty(fixed.stage,"innerHTML",{get:()=>markup,set:value=>{
    markup=value;nodes={};
    for(const match of value.matchAll(/<(?:button|input)[^>]*\bid="([^"]+)"[^>]*>/g)){
      nodes[match[1]]={disabled:/\bdisabled\b/.test(match[0]),checked:false,value:"",onclick:null};
    }
  }});
  const ctx={document:{querySelector:s=>fixed[s.slice(1)]||nodes[s.slice(1)]},window:{scrollTo(){}},
    fetch(){throw Error("Demo must never fetch");},localStorage:{setItem(){throw Error("Demo must never persist");}}};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname,"../../dashboard/static/driver-demo.js"),"utf8"),ctx);
  const click=id=>{assert.ok(nodes[id]?.onclick||fixed[id]?.onclick,id);(nodes[id]?.onclick||fixed[id].onclick)();};
  click("next");assert.ok(nodes.next.disabled);click("fill");click("next");
  assert.ok(nodes.next.disabled);click("fill");click("next");
  nodes.code.value="000000";nodes.consent.checked=true;click("verify");assert.match(fixed.msg.textContent,/246810/);
  nodes.code.value="246810";click("verify");assert.match(markup,/Аренда пока не началась/);
  click("approve");assert.match(markup,/15 000 ₽/);assert.match(markup,/100 км/);assert.match(markup,/2 часа/);
  nodes.read.checked=true;nodes.signcode.value="135790";click("sign");
  nodes.act.checked=true;click("accept");
  assert.match(markup,/Тест успешно завершён/);
  assert.ok(nodes.nonePay.disabled&&nodes.nonePush.disabled&&nodes.noneExpense.disabled);
  click("reset");assert.match(markup,/Начать регистрацию/);
});
