const assert=require("node:assert/strict"), fs=require("node:fs")
const elements={}
class Element {
 constructor(){this.children=[];this.value=""}
 append(child){this.children.push(child)}
 replaceChildren(){this.children=[]}
}
const document={getElementById:id=>elements[id]??=new Element(),createElement:()=>new Element()}
const localStorage={getItem:()=>null,setItem:()=>{}}
const script=fs.readFileSync("Pulse.html","utf8").split("<script>")[1].split("</script>")[0]
eval(script+`
console.log(el("total").textContent)
const fields=()=>el("detail").children.filter(x=>x.placeholder)
const press=name=>el("detail").children.find(x=>x.textContent===name).onclick()
function fill(){fields()[0].value="Test";fields()[1].value="Evidence"}
fill();press("Record approval");assert.equal(log[0].state,"Approved")
fill();fields()[2].value="0";fields()[3].value="2";press("Record outcome");assert.equal(log[1].delta,2)
show(rows[1]);fill();press("Reject");assert.equal(log[2].state,"Rejected")
`)

async function checkHosted(role){
 const vm=require('node:vm')
 const page={}
 const context={
   location:{protocol:'https:'},
   document:{getElementById:id=>page[id]??=new Element(),createElement:()=>new Element()},
   setInterval:()=>{},
   fetch:async path=>({ok:true,json:async()=>path==='/api/session'?{name:'Alex',role}:[]})
 }
 vm.runInNewContext(script,context)
 await new Promise(resolve=>setImmediate(resolve))
 assert.equal(page.warning.textContent,'Alex · '+role)
 const reviewer=page.detail.children.find(x=>x.placeholder==='Reviewer')
 if(role==='viewer'){
   assert.equal(reviewer,undefined)
   assert(!page.detail.children.some(x=>x.textContent==='Record approval'))
 }else{
   assert.equal(reviewer.value,'Alex')
   assert.equal(reviewer.readOnly,true)
 }
}
Promise.all(['viewer','reviewer'].map(checkHosted)).catch(error=>{
 console.error(error)
 process.exitCode=1
})
