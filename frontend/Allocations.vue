<script setup lang="ts">
import {computed,ref} from 'vue'
import {ElDialog,ElSelect,ElOption,ElMessageBox} from 'element-plus'
import {Download,Plus,Delete} from '@element-plus/icons-vue'
type Row=Record<string,any>
const props=defineProps<{data:Row,inbound:boolean,can:(a:string,w?:number,s?:number)=>boolean,api:(path:string,body:Row)=>Promise<any>}>()
const emit=defineEmits(['complete','busy','reload'])
const busy=ref(false),error=ref(''),review=ref(false),page=ref(1),size=8
const now=()=>new Date(Date.now()+28800000).toISOString().slice(0,16)
function stampBeijing(){
 const iso=new Date(Date.now()+28800000).toISOString()
 return {day:iso.slice(0,10).replace(/-/g,''),time:iso.slice(11,19).replace(/:/g,'')}
}
function randChars(n:number){
 const chars='ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
 const arr=new Uint8Array(n)
 crypto.getRandomValues(arr)
 return Array.from(arr,v=>chars[v%chars.length]).join('')
}
function genDocNo(){
 const {day,time}=stampBeijing()
 return `RK-${day}-${time}-${randChars(2)}`
}
function genBatch(code?:string){
 const {day}=stampBeijing()
 const tag=(code||'').replace(/[^A-Za-z0-9]/g,'').slice(-4).toUpperCase()
 return tag?`LOT-${day}-${tag}-${randChars(3)}`:`LOT-${day}-${randChars(4)}`
}
function blank():Row{return {qty:'',batch:'',cost:'',places:[{qty:''}]}}
const lines=ref<Row[]>([blank()]),recipient=ref<number>(),occurred=ref(now()),documentNo=ref(props.inbound?genDocNo():''),requestId=ref(crypto.randomUUID())
const product=(r:Row)=>[r.code,r.name,r.brand,r.model,r.spec].filter(Boolean).join(' · ')
const roomName=(id:number)=>props.data.warehouses.find((r:Row)=>r.id===id)?.name
const catalog=computed(()=>new Map<string,Row>(props.data.items.map((i:Row)=>[i.code,i])))
const item=(l:Row)=>catalog.value.get(l.code)
const slots=computed(()=>(props.data.shelves as Row[]).filter(s=>s.active&&props.can(props.inbound?'receive':'issue',s.warehouse_id,s.id)))
const available=computed(()=>{
 const map=new Map<number,Row[]>()
 const valid=new Set(slots.value.map(s=>s.id))
 for(const r of props.data.balances){
 if(!valid.has(r.shelf_id)||r.qty<=0||r.quality!=='合格'||(r.expiry&&r.expiry<now().slice(0,10)))continue
 if(!map.has(r.item_id))map.set(r.item_id,[])
 map.get(r.item_id)!.push(r)
 }
 for(const rows of map.values())rows.sort((a,b)=>(a.expiry||'9999').localeCompare(b.expiry||'9999'))
 return map
})
const choices=computed(()=>[...catalog.value.values()].filter(i=>props.inbound||available.value.has(i.id)))
const stock=(l:Row)=>available.value.get(item(l)?.id)||[]
function racks(l:Row,w?:number){
 const ids=new Set(stock(l).map(r=>r.shelf_id))
 return slots.value.filter(s=>(!w||w===s.warehouse_id)&&(props.inbound||ids.has(s.id)))
}
function rooms(l:Row){
 const ids=new Set(racks(l).map(s=>s.warehouse_id))
 return props.data.warehouses.filter((w:Row)=>ids.has(w.id))
}
function batches(l:Row,p:Row){return stock(l).filter(r=>r.shelf_id===p.shelf_id&&r.warehouse_id===p.warehouse_id)}
function source(l:Row,p:Row){return batches(l,p).find(r=>r.id===p.balance_id)}
function selectShelf(l:Row,p:Row){
 const b=batches(l,p)
 p.balance_id=b.length===1?b[0]?.id:undefined
}
function changeItem(l:Row){
 l.places=[{qty:l.qty}]
 l.expiry=undefined
 l.batch=props.inbound&&item(l)?.expiry_required?genBatch(l.code):''
 l.cost=''
}
function units(x:unknown){
 const s=String(x??'').trim()
 if(!/^\d{1,14}(\.\d{1,4})?$/.test(s))return 0n
 const [a,b='']=s.split('.')
 return BigInt(a!+b.padEnd(4,'0'))
}
function fmt(n:bigint){
 const raw=(n<0n?-n:n).toString().padStart(5,'0')
 return (n<0n?'-':'')+(raw.slice(0,-4)+'.'+raw.slice(-4)).replace(/\.?0+$/,'')
}
const assigned=(l:Row)=>(l.places as Row[]).reduce((n,p)=>n+units(p.qty),0n)
const remaining=(l:Row)=>units(l.qty)-assigned(l)
function addSlot(l:Row){
 l.places.push({qty:remaining(l)>0?fmt(remaining(l)):''})
}
function suggest(l:Row){
 let left=units(l.qty)
 const picks=[]
 for(const r of stock(l)){
 if(left===0n)break
 const take=left<units(r.qty)?left:units(r.qty)
 picks.push({warehouse_id:r.warehouse_id,shelf_id:r.shelf_id,balance_id:r.id,qty:fmt(take)})
 left-=take
 }
 if(picks.length)l.places=picks
}
function validate(l:Row){
 if(!item(l))return '请选择物资'
 if(!units(l.qty))return '请输入正数，最多四位小数'
 if(props.inbound){
 if(!/^\d{1,12}(\.\d{1,6})?$/.test(l.cost))return '请填写单位成本'
 if(item(l)?.expiry_required&&(!l.batch?.trim()||!l.expiry))return '请填写批号和到期日'
 if(l.expiry&&l.expiry<now().slice(0,10))return '该批次已过期'
 }
 const ids=new Set()
 for(const p of l.places){
 if(!p.warehouse_id||!p.shelf_id||!slots.value.some(s=>s.id===p.shelf_id&&s.warehouse_id===p.warehouse_id))return '请选择对应的库房和货架'
 if(!units(p.qty))return '请填写各位置的正数数量'
 if(!props.inbound){
 const r=source(l,p)
 if(!r)return '请选择可用批次'
 if(units(p.qty)>units(r.qty))return r.location+' 库存不足'
 }
 const id=props.inbound?p.shelf_id:p.balance_id
 if(ids.has(id))return '货架及批次重复，请合并填写'
 ids.add(id)
 }
 if(remaining(l)!==0n)return '请核对分配合计'
 return ''
}
function build(){
 if(props.inbound&&!documentNo.value.trim())throw Error('请填写入库单号')
 if(!props.inbound&&(!recipient.value||!occurred.value))throw Error('请选择领用人和领用时间')
 const used=new Set()
 const rows=lines.value.map((l,i)=>{
 let reason=validate(l)
 if(!props.inbound&&used.has(l.code))reason='物资重复，请合并分配'
 if(reason){page.value=Math.floor(i/size)+1;throw Error('第 '+(i+1)+' 项 · '+reason)}
 used.add(l.code)
 const base={qty:l.qty,places:l.places.map((p:Row)=>({warehouse_id:p.warehouse_id,shelf_id:p.shelf_id,qty:p.qty,...(props.inbound?{}:{balance_id:p.balance_id})}))}
 return props.inbound?{...base,code:l.code,cost:l.cost,batch:l.batch||'',expiry:l.expiry||null}:{...base,item_id:item(l)?.id}
 })
 return props.inbound?{document:documentNo.value.trim(),lines:rows}:{request_id:requestId.value,recipient_id:recipient.value,occurred:occurred.value,lines:rows}
}
function inspect(){
 error.value=''
 try{build();review.value=true}catch(e){error.value=(e as Error).message}
}
function lock(value:boolean){busy.value=value;emit('busy',value)}
async function submit(){
 if(busy.value)return
 lock(true)
 try{
 const result=await props.api(props.inbound?'putaway':'issues/batch',build())
 review.value=false
 reset()
 emit('complete',result.document)
 }catch(e){error.value=(e as Error).message;review.value=false}finally{lock(false)}
}
function reset(){lines.value=[blank()];page.value=1;requestId.value=crypto.randomUUID();recipient.value=undefined;occurred.value=now();documentNo.value=props.inbound?genDocNo():'';error.value=''}
async function choose(e:Event){
 const input=e.target as HTMLInputElement
 const file=input.files?.[0];input.value=''
 if(!file)return
 if(lines.value.some(l=>l.code||l.qty)||documentNo.value){
 try{await ElMessageBox.confirm('导入后将替换当前未入账的明细。','替换明细',{confirmButtonText:'继续',cancelButtonText:'取消'})}catch{return}
 }
 lock(true);error.value=''
 try{
 const res=await fetch('/api/receipts/prepare',{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:file})
 if(res.status===401)emit('reload')
 const data=await res.json()
 if(!res.ok)throw Error(data.detail||'文件格式错误')
 lines.value=data.lines;documentNo.value=data.document;page.value=1
 }catch(e){error.value=(e as Error).message}finally{lock(false)}
}
const label=computed(()=>props.inbound?'入库':'领用')
const count=computed(()=>lines.value.reduce((n,l)=>n+l.places.length,0))
const start=computed(()=>(page.value-1)*size)
const person=computed(()=>props.data.recipients?.find((u:Row)=>u.id===recipient.value))
</script>
<template>
<section class="alloc">
<div class="bar">
<h2>{{label}}分配</h2>
<template v-if="inbound"><a href="/api/receipts/template" download="物资入库模板.xlsx"><Download/>下载模板</a>
<label class="upload">导入 Excel<input type="file" accept=".xlsx" @change="choose" :disabled="busy"></label></template>
</div>
<p v-if="inbound">可直接填写，或导入 Excel 后分配库房与货架。每批物资填写一次总数，再按位置拆分。</p>
<p v-else>按物资选择实际取货位置。可按到期日优先分配，核对货架和批次后再提交。</p>
<fieldset :disabled="busy" class="plain">
<label v-if="inbound" class="doc">入库单号<div class="input-with-btn"><input v-model="documentNo" maxlength="80" placeholder="填写或自动生成唯一单号" autocorrect="off" autocapitalize="none" spellcheck="false"><button type="button" class="gen-btn" @click="documentNo=genDocNo()">自动生成</button></div></label>
<div v-else class="pair">
<label>领用人<ElSelect v-model="recipient" filterable placeholder="搜索姓名或账号"><ElOption v-for="p in data.recipients" :key="p.id" :label="(p.name||p.username)+' ('+p.username+')'" :value="p.id"/></ElSelect></label>
<label>领用时间（北京）<input v-model="occurred" type="datetime-local"></label></div>
<article v-for="(l,i) in lines.slice(start,start+size)" :key="start+i" class="material">
<div class="bar"><b>物资 {{start+i+1}}</b>
<span v-if="units(l.qty)" :class="{warn:remaining(l)!==0n}">已分配 {{fmt(assigned(l))}} / {{l.qty}} {{item(l)?.unit}}　{{remaining(l)>0n?'待分配 '+fmt(remaining(l)):remaining(l)<0n?'超出 '+fmt(-remaining(l)):'数量一致'}}</span>
<button v-if="lines.length>1" @click="lines.splice(start+i,1);page=Math.min(page,Math.ceil(lines.length/size))">删除物资</button></div>
<div class="product">
<label>物资<ElSelect filterable v-model="l.code" placeholder="搜索名称、编码、品牌或型号" @change="changeItem(l)">
<ElOption v-for="r in choices" :key="r.id" :label="product(r)" :value="r.code"/></ElSelect></label>
<label>{{label}}总数 {{item(l)?.unit}}<input v-model="l.qty" inputmode="decimal" placeholder="总数量" @input="l.places.length===1 && (l.places[0].qty=($event.target as HTMLInputElement).value)"></label>
<label v-if="inbound">单位成本（元）<input v-model="l.cost" inputmode="decimal" placeholder="每单位成本"></label>
<button v-else class="suggest" :disabled="!units(l.qty)||!item(l)" @click="suggest(l)">按效期分配</button>
</div>
<div class="pair" v-if="inbound"><label>批号{{item(l)?.expiry_required?' *':''}}<div class="input-with-btn"><input v-model="l.batch" maxlength="80" placeholder="效期物资自动生成，可修改" autocorrect="off" autocapitalize="none" spellcheck="false"><button type="button" class="gen-btn" :aria-label="'自动生成第 '+(start+i+1)+' 项批号'" @click="l.batch=genBatch(l.code)">自动生成</button></div></label>
<label>到期日{{item(l)?.expiry_required?' *':''}}<input type="date" v-model="l.expiry"></label></div>
<p v-if="l.unmatched&&!l.places[0]?.shelf_id" class="warn">表内位置未匹配，请重新选择 · {{l.unmatched}}</p>
<div v-for="(p,j) in l.places" :key="j" class="place" :class="{out:!inbound}">
<label>库房<ElSelect filterable v-model="p.warehouse_id" :disabled="!item(l)" placeholder="选择库房" @change="p.shelf_id=undefined;p.balance_id=undefined">
<ElOption v-for="w in rooms(l)" :key="w.id" :label="w.name" :value="w.id"/></ElSelect></label>
<label>货架<ElSelect filterable v-model="p.shelf_id" :disabled="!p.warehouse_id" placeholder="选择货架" @change="selectShelf(l,p)">
<ElOption v-for="s in racks(l,p.warehouse_id)" :key="s.id" :label="s.name" :value="s.id"/></ElSelect></label>
<label v-if="!inbound">批次 / 可用量<ElSelect v-model="p.balance_id" :disabled="!p.shelf_id" placeholder="请选择批次">
<ElOption v-for="r in batches(l,p)" :key="r.id" :label="[r.batch||'无批号',r.expiry,'余 '+fmt(units(r.qty))+item(l)?.unit].filter(Boolean).join(' · ')" :value="r.id"/></ElSelect></label>
<label>分配数量<input v-model="p.qty" inputmode="decimal" placeholder="数量" :class="{excess:!inbound&&source(l,p)&&units(p.qty)>units(source(l,p)?.qty)}"></label>
<button :disabled="l.places.length===1" aria-label="删除位置" @click="l.places.splice(j,1)"><Delete/></button>
</div>
<div class="bar"><button class="more" :disabled="!item(l)" @click="addSlot(l)"><Plus/>增加库房 / 货架</button>
<span class="warn" v-if="l.code&&validate(l)">{{validate(l)}}</span></div>
</article>
<div class="bar">
<button class="more" @click="lines.push(blank());page=Math.ceil(lines.length/size)"><Plus/>添加物资</button>
<template v-if="lines.length>size"><button :disabled="page===1" @click="page--">上一页</button>{{page}} / {{Math.ceil(lines.length/size)}}<button :disabled="page*size>=lines.length" @click="page++">下一页</button></template>
</div>
</fieldset>
<p v-if="error" class="warn" role="alert">{{error}}</p>
<div class="end"><span>{{lines.length}} 条物资明细 · {{count}} 条分配</span><button class="primary" :disabled="busy" @click="inspect">核对{{label}}</button></div>
<ElDialog v-model="review" :title="'核对'+label+'位置与数量'" width="min(920px,96vw)" :close-on-click-modal="false">
<p v-if="inbound">入库单号　{{documentNo}}</p><p v-else>领用人　{{person?.name||person?.username}} ({{person?.username}})　{{occurred.replace('T',' ')}}</p>
<div class="scroll"><table><thead><tr><th>物资 / 总数</th><th>库房</th><th>货架</th><th>批号 / 到期日</th><th v-if="inbound">单位成本</th><th>分配数量</th></tr></thead>
<tbody v-for="(l,i) in lines" :key="i"><tr v-for="(p,j) in l.places" :key="j">
<td v-if="j===0" :rowspan="l.places.length">{{product(item(l)||{})}}<br>共 {{l.qty}} {{item(l)?.unit}}</td>
<td>{{roomName(p.warehouse_id)}}</td><td>{{slots.find(s=>s.id===p.shelf_id)?.name}}</td>
<td>{{(inbound?l.batch:source(l,p)?.batch)||'—'}} / {{(inbound?l.expiry:source(l,p)?.expiry)||'—'}}</td>
<td v-if="inbound">{{l.cost}}</td><td>{{p.qty}} {{item(l)?.unit}}</td></tr></tbody></table></div>
<div class="end"><button :disabled="busy" @click="review=false">返回修改</button><button class="primary" :disabled="busy" @click="submit">确认{{label}}</button></div>
</ElDialog>
</section>
</template>
<style scoped>
.alloc{padding:20px 24px}
h2{font-size:18px;margin:0 auto 0 0}
.bar{flex-wrap:wrap}
a,.more,.suggest{display:inline-flex;align-items:center;gap:5px;text-decoration:none;color:#067566}
a svg{width:16px}
.upload,.suggest{background:#e9f6f3;border-radius:6px;color:#067566;padding:9px 12px;cursor:pointer;position:relative}
.upload input{position:absolute;inset:0;opacity:0;cursor:pointer}
.upload:focus-within{outline:2px solid #087969}
.doc{max-width:460px}
.input-with-btn{display:flex;align-items:stretch;gap:8px;margin-top:6px}
.input-with-btn input{margin-top:0 !important;flex:1;min-width:0}
.gen-btn{flex:none;white-space:nowrap;background:#e9f6f3;color:#067566;border:1px solid #bfe0d8;border-radius:6px;padding:0 12px;font-size:13px;min-height:38px}
.gen-btn:hover{background:#d7efe9}
label{display:block;color:#3b5758;font-size:13px;min-width:0}
.el-select{margin-top:6px;--el-component-size:40px}
.material{padding:16px 20px;margin-top:18px;color:#126b5f;border-color:#cee3de}
.product,.place{display:grid;align-items:end;gap:12px;margin:12px 0}
.product{grid-template-columns:minmax(220px,2.5fr) 1fr 1fr}
.place{grid-template-columns:2fr 2fr 1fr auto;background:#f4f8f7;padding:12px;border-radius:8px}
.place.out{grid-template-columns:1.4fr 1.4fr 1.4fr 1fr auto}
.warn{color:#b54c13}.excess{outline:1px solid #b54c13}
@media(max-width:1040px){.product,.place,.place.out{grid-template-columns:1fr 1fr}.product label:first-child{grid-column:1/-1}}
@media(max-width:600px){.alloc,.material{padding:12px}.place,.place.out,.pair{grid-template-columns:1fr}.product{grid-template-columns:1fr}.end{flex-wrap:wrap}}
</style>
