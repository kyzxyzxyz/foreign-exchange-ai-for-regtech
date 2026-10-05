import {api} from "./api.js";

const esc=v=>String(v??"").replace(/[&<>'"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;","'":"&#39;",'"':"&quot;"}[c]));
const field=(name,label,value="",type="text",extra="")=>`<label>${label}<input name="${name}" type="${type}" value="${esc(value)}" ${extra}></label>`;
const area=(name,label,value="")=>`<label class="admin-span">${label}<textarea name="${name}" rows="3">${esc(value)}</textarea></label>`;
const select=(name,label,value,options)=>`<label>${label}<select name="${name}">${options.map(([v,t])=>`<option value="${v}" ${v===value?"selected":""}>${t}</option>`).join("")}</select></label>`;
const listText=v=>(v||[]).join("\n");

const TYPES={
  logs:{title:"처리 로그",key:x=>`${x.customer_name} · ${x.currency} ${x.amount} · ${x.recipient_name}`,form:x=>
    field("customer_name","고객명",x.customer_name,"text","required")+field("currency","통화",x.currency||"USD","text","required")+
    field("amount","금액",x.amount,"number","required min=0.01 step=0.01")+field("recipient_name","수취인",x.recipient_name,"text","required")+
    field("bank_name","수취은행",x.bank_name,"text","required")+field("swift_bic","SWIFT BIC",x.swift_bic,"text","required minlength=8 maxlength=11")+
    field("reason_code","사유코드",x.reason_code||"")+area("required_documents_checked","필요서류 JSON",JSON.stringify(x.required_documents_checked||{},null,2)),
    parse:d=>({...d,currency:d.currency.toUpperCase(),amount:d.amount,swift_bic:d.swift_bic.toUpperCase(),reason_code:d.reason_code||null,required_documents_checked:parseJson(d.required_documents_checked)})},
  customers:{title:"고객 데이터",key:x=>`${x.identification_no} · ${x.name_ko}`,form:x=>
    field("identification_no","식별번호",x.identification_no,"text","required")+field("name_ko","고객명(한글)",x.name_ko,"text","required")+field("name_eng","고객명(영문)",x.name_eng||"")+
    select("customer_type","고객유형",x.customer_type||"INDIVIDUAL",[["INDIVIDUAL","개인"],["CORPORATE","법인"]])+
    select("residence_status","거주자 구분",x.residence_status||"RESIDENT",[["RESIDENT","거주자"],["NON_RESIDENT","비거주자"],["FOREIGN_RESIDENT","외국인 거주자"]])+
    field("credit_rating","신용등급",x.credit_rating||1,"number","required min=1 max=10")+field("annual_remittance_limit_usd","연간 송금한도(USD)",x.annual_remittance_limit_usd||0,"number","required min=0 step=0.01")+
    field("annual_accumulated_usd","연간 누계(USD)",x.annual_accumulated_usd||0,"number","required min=0 step=0.01")+select("designated_bank_status","지정은행",x.designated_bank_status||"NONE",[["SELF","당행"],["OTHER","타행"],["NONE","없음"]])+
    field("designated_purpose","지정목적",x.designated_purpose||"")+`<label class="admin-check"><input name="is_delinquent_borrower" type="checkbox" ${x.is_delinquent_borrower?"checked":""}> 체납 여부</label>`,
    parse:(d,f)=>({...d,name_eng:d.name_eng||null,credit_rating:Number(d.credit_rating),annual_remittance_limit_usd:d.annual_remittance_limit_usd,annual_accumulated_usd:d.annual_accumulated_usd,designated_purpose:d.designated_purpose||null,is_delinquent_borrower:f.elements.is_delinquent_borrower.checked})},
  "reason-codes":{title:"사유코드",key:x=>`${x.code} · ${x.name}`,form:x=>
    field("code","코드",x.code||"FX-","text","required pattern='FX-[0-9]{4}'")+field("name","명칭",x.name,"text","required")+field("category","분류",x.category,"text","required")+
    area("description","설명",x.description)+area("keywords","키워드 (한 줄에 하나)",listText(x.keywords))+area("required_documents","필요서류 (한 줄에 하나)",listText(x.required_documents))+area("regulation_tags","법령 태그 (한 줄에 하나)",listText(x.regulation_tags))+select("customer_scope","적용 고객",x.customer_scope||"ALL",[["ALL","공통"],["INDIVIDUAL","개인 고객용"],["CORPORATE","법인 고객용"]])+`<label class="admin-check"><input name="is_active" type="checkbox" ${x.is_active!==false?"checked":""}> 활성</label>`,
    parse:(d,f)=>({...d,keywords:lines(d.keywords),required_documents:lines(d.required_documents),regulation_tags:lines(d.regulation_tags),is_active:f.elements.is_active.checked})},
  "purpose-codes":{title:"지정목적코드",key:x=>`${x.code} · ${x.major_name} / ${x.middle_name}`,form:x=>
    field("code","코드",x.code,"text","required")+field("major_name","대분류",x.major_name,"text","required")+field("middle_name","중분류",x.middle_name,"text","required")+field("minor_seq","소분류",x.minor_seq,"text","required")+`<label class="admin-check"><input name="is_active" type="checkbox" ${x.is_active!==false?"checked":""}> 활성</label>`,
    parse:(d,f)=>({...d,is_active:f.elements.is_active.checked})}
};

let token=sessionStorage.getItem("fixarAdminToken")||"";
let currentType="";
let records=[];
const dialog=document.querySelector("#adminDialog");
const content=document.querySelector("#adminContent");

function lines(value){return String(value||"").split(/\n|,/).map(x=>x.trim()).filter(Boolean)}
function parseJson(value){try{const parsed=JSON.parse(value||"{}");if(!parsed||Array.isArray(parsed)||typeof parsed!=="object")throw new Error();return Object.fromEntries(Object.entries(parsed).map(([k,v])=>[k,Boolean(v)]))}catch{throw new Error("필요서류 JSON 형식을 확인하세요. 예: {\"계약서\": true}")}}
function notify(message){window.dispatchEvent(new CustomEvent("fixar:admin-message",{detail:message}))}

async function authenticate(){
  if(token)return true;
  content.innerHTML=`<form id="adminLoginForm" class="admin-login"><label>최고 관리자 암호<input name="password" type="password" autocomplete="current-password" required autofocus></label><button class="btn primary">인증</button></form>`;
  return new Promise(resolve=>{document.querySelector("#adminLoginForm").onsubmit=async e=>{e.preventDefault();try{const result=await api.adminLogin(new FormData(e.currentTarget).get("password"));token=result.token;sessionStorage.setItem("fixarAdminToken",token);resolve(true);await loadList()}catch(error){notify(error.message);resolve(false)}}});
}

async function openAdmin(type){
  currentType=type;document.querySelector("#adminTitle").textContent=`${TYPES[type].title} 관리자 수정`;dialog.showModal();
  if(await authenticate())await loadList();
}

async function loadList(){
  try{records=await api.adminList(currentType,token)}catch(error){if(/401|인증|만료/.test(error.message)){token="";sessionStorage.removeItem("fixarAdminToken");await authenticate();return}throw error}
  const cfg=TYPES[currentType];content.innerHTML=`<div class="admin-toolbar"><button class="btn primary" id="adminAdd">새 데이터 추가</button><button class="btn" id="adminLogout">관리자 로그아웃</button></div><div class="admin-records">${records.map((x,i)=>`<button class="admin-record" data-edit="${i}"><span>${esc(cfg.key(x))}</span><b>수정</b></button>`).join("")||'<p class="empty">저장된 데이터가 없습니다.</p>'}</div><div id="adminEditor"></div>`;
  document.querySelector("#adminAdd").onclick=()=>{markActive(null);showEditor(null)};
  document.querySelector("#adminLogout").onclick=()=>{token="";sessionStorage.removeItem("fixarAdminToken");dialog.close();notify("관리자 인증을 종료했습니다.")};
  content.querySelectorAll("[data-edit]").forEach(b=>b.onclick=()=>{markActive(b);showEditor(records[Number(b.dataset.edit)])});
}

// 목록에서 지금 수정 중인 항목을 표시한다.
function markActive(button){content.querySelectorAll(".admin-record.active").forEach(x=>x.classList.remove("active"));button?.classList.add("active")}

function showEditor(item){
  const cfg=TYPES[currentType];const editor=document.querySelector("#adminEditor");editor.innerHTML=`<form id="adminEditForm" class="admin-edit-form"><h3>${item?"데이터 수정":"새 데이터 추가"}</h3><div class="admin-form-grid">${cfg.form(item||{})}</div><div class="actions"><button class="btn primary">서버에 저장</button><button type="button" class="btn" id="adminCancel">취소</button></div></form>`;editor.scrollIntoView({behavior:"smooth",block:"start"});
  document.querySelector("#adminCancel").onclick=()=>editor.innerHTML="";
  document.querySelector("#adminEditForm").onsubmit=async e=>{e.preventDefault();try{const raw=Object.fromEntries(new FormData(e.currentTarget));const payload=cfg.parse(raw,e.currentTarget);if(item)await api.adminUpdate(currentType,item.id,payload,token);else await api.adminCreate(currentType,payload,token);notify("서버에 저장했습니다.");window.dispatchEvent(new CustomEvent("fixar:data-changed",{detail:currentType}));await loadList()}catch(error){notify(error.message)}};
}

document.querySelectorAll(".admin-open").forEach(button=>button.onclick=()=>openAdmin(button.dataset.adminType));
