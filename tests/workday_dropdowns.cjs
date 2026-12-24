// Offline test fixture. Run with node tests/workday_dropdowns.cjs.
const fs=require('node:fs'), assert=require('node:assert/strict');
const vm=require('node:vm');
const controls=[], profile={first:"Test",last:"Account",phone:"+61400000000",email:"test@example.com",
 street:"New",suburb:"Sydney",postcode:"2000",state:"New South Wales",title:"Mr"};
let menu=[], clicks=0;
class Field {
 constructor(id,v="",choice=null) {
   this.dataset={automationId:id};this.value=v;this.innerText=v;
   this.kind=choice?"button":"input";this.type=choice?"button":"text";this.choice=choice;
   controls.push(this);
 }
 getClientRects(){return [1]}
 getAttribute(){return null}
 closest(){return null}
 matches(s){return s.split(',').includes(this.kind)}
 set value(x){this.v=x}
 get value(){return this.v}
 focus(){}
 dispatchEvent(){}
 click(){
   assert.ok(this.choice);
   menu=[{innerText:this.choice,getClientRects:()=>[1],closest:()=>null,scrollIntoView(){},
     click:()=>{this.innerText=this.choice;menu=[];clicks++}}];
 }
}
const url="https://example.wd3.myworkdayjobs.com/test", win={};
const ctx={location:new URL(url),window:win,top:win,getComputedStyle:()=>({visibility:"visible"}),
 document:{body:{innerText:"My Information test@example.com"},getElementById:()=>null,
 querySelectorAll:s=>s.startsWith("input,")?controls:s.startsWith("[role=")?menu:[]},
 HTMLInputElement:Field,Event,setTimeout:fn=>fn()};
const fill=vm.runInNewContext("("+fs.readFileSync(__dirname+"/../workday/fill.js","utf8")+")",ctx);
new Field("legalNameSection_firstName","Test");
new Field("legalNameSection_lastName","Account");
new Field("countryDropdown","Australia","Australia");
const existing=new Field("addressSection_addressLine1","Existing");
new Field("addressSection_city","Sydney");
new Field("addressSection_postalCode","2000");
new Field("legalNameSection_salutation","Select One","Mr.");
new Field("addressSection_countryRegion","Select One","New South Wales");
new Field("phoneDeviceType","Select One","Mobile");
const code=new Field("countryPhoneCode","-","Australia (+61)");
const phone=new Field("phone-number");
(async()=>{
 assert.match(await fill(url,{...profile,email:"other@example.com"}),/Account or name/);
 assert.equal(clicks,0);
 assert.match(await fill(url,profile),/Filled 5 fields/);
 assert.equal(existing.value,"Existing");
 assert.equal(phone.value,"400000000");
 assert.match(await fill(url,profile),/Filled 0 fields/);
 assert.equal(clicks,4);
 code.innerText="New Zealand (+64)";phone.value="";
 assert.match(await fill(url,profile),/Country Phone Code, Phone Number/);
 assert.equal(phone.value,"");
 assert.equal(clicks,4);
 console.log("Workday dropdown checks passed");
})().catch(err=>{console.error(err);process.exitCode=1});
