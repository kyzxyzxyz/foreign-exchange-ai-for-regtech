import {api, setActiveSignal} from "./api.js";
import "./admin.js";

const STEPS = [
  [1,"신청서 업로드","외화송금신청서 처리"],[2,"OCR 결과 확인","OCR 인식 결과 확인 · 수정"],
  [3,"거래 문맥 분석","거래 문맥 분석 · 사유코드 후보"],[4,"사유코드 · 필요서류","사유코드 확정 · 법령 · 필요서류"],
  [5,"SWIFT 조회","수취은행 SWIFT · 제재 조회"],[6,"최종 처리 요약","외환거래 처리 요약"],
  [7,"처리 로그","처리 완료 거래 이력"],[8,"고객 데이터","등록된 고객 정보 조회"],
  [9,"사유코드","사유코드 마스터 조회"],[10,"지정목적코드","지정목적코드 마스터 조회"]
];
const LABELS={INDIVIDUAL:"개인",CORPORATE:"법인",RESIDENT:"거주자",NON_RESIDENT:"비거주자",FOREIGN_RESIDENT:"외국인거주자",SELF:"당행",OTHER:"타행",NONE:"없음"};
const initialState=()=>({step:1,maxReached:1,file:null,previewUrl:null,previewImage:null,ocr:null,customer:null,transaction:null,lookup:null,transactionId:null,analysis:null,candidates:[],reason:null,confirmedReason:null,reasonViews:{},regulations:[],documents:[],docsInfo:null,naEditing:null,procedure:null,swift:null,swiftQueried:null,completed:null,highlightLog:null});
// ③ 사유코드 직접 찾기 검색 순서(늦게 온 이전 검색 결과는 버린다)와 입력 지연 타이머.
let directSeq=0,directTimer=null;
let state=initialState();
let bankMap=new Map();
const $=s=>document.querySelector(s), $$=s=>[...document.querySelectorAll(s)];
const esc=value=>String(value??"").replace(/[&<>'"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;","'":"&#39;",'"':"&quot;"}[c]));
const money=value=>value==null||value===""?"-":new Intl.NumberFormat("ko-KR",{maximumFractionDigits:2}).format(Number(value));
function toast(message){const el=$("#toast");el.textContent=message;el.classList.add("show");clearTimeout(toast.t);toast.t=setTimeout(()=>el.classList.remove("show"),3500)}
function loading(on,text="처리 중입니다."){ $("#loading").hidden=!on; $("#loadingText").textContent=text; }
// 서버 응답을 기다리는 동안 로딩 창을 띄운다. 로딩 창의 '취소' 버튼이나 제한 시간(3분)으로
// 진행 중인 요청을 끊을 수 있다. 끊긴 작업은 다음 단계로 넘어가지 않으니 다시 시도하면 된다.
// (Render 서버가 잠들었다 깨는 데 약 1분, Claude OCR이 최대 2분 걸려 제한 시간은 넉넉히 둔다.)
const TASK_TIMEOUT_MS=3*60*1000;
let currentTask=null;
async function task(text,fn){
  const controller=new AbortController();currentTask=controller;
  const timer=setTimeout(()=>controller.abort(new Error("응답이 3분 넘게 없어 요청을 중단했습니다. 잠시 뒤 다시 시도하세요.")),TASK_TIMEOUT_MS);
  setActiveSignal(controller.signal);loading(true,text);
  try{return await fn()}
  catch(e){const error=controller.signal.aborted?(controller.signal.reason instanceof Error?controller.signal.reason:new Error("요청을 취소했습니다.")):e;toast(error.message);error.handled=true;throw error}
  finally{clearTimeout(timer);if(currentTask===controller){currentTask=null;setActiveSignal(null)}loading(false)}
}
// task가 이미 토스트로 알린 오류는 버튼 핸들러까지 올라가도 콘솔에 "처리되지 않은 오류"로 남기지 않는다.
window.addEventListener("unhandledrejection",event=>{if(event.reason?.handled)event.preventDefault()});
$("#loadingCancel").onclick=()=>currentTask?.abort(new Error("요청을 취소했습니다. 다시 시도할 수 있습니다."));

function renderNav(){
  const nav=$("#stepNav");nav.innerHTML="";
  STEPS.forEach(([n,label])=>{if(n===7){const hr=document.createElement("hr");hr.className="nav-separator";nav.append(hr)}const b=document.createElement("button");b.className=`nav-btn ${n===state.step?"active":""} ${n<state.maxReached&&n<=6?"done":""}`;b.textContent=n<=6?`${n}. ${label}`:label;b.onclick=()=>go(n);nav.append(b)});
}
function go(step){state.step=step;updateRestartButton();$$('.view').forEach(v=>v.hidden=Number(v.dataset.step)!==step);const meta=STEPS.find(x=>x[0]===step);$("#eyebrow").textContent=meta[1];$("#pageTitle").textContent=meta[2];renderNav();setNavOpen(false);window.scrollTo({top:0,behavior:"smooth"});if(step===3){markCandidates();updateAnalyzeGate();updateReasonNext()}if(step===4)loadRegulation();if(step===6)renderSummary();if(step===7)loadLogs();if(step===8)loadCustomers();if(step===9)loadReasons();if(step===10)loadPurposes()}
function advance(step){state.maxReached=Math.max(state.maxReached,step);go(step)}
function setForm(form,obj){Object.entries(obj||{}).forEach(([k,v])=>{const input=form.elements[k];if(input)input.value=v??""})}
// 식별번호·계좌번호는 처음에 가려서 보여 주고, 눈 버튼을 눌러야 전체를 보고 고칠 수 있다.
// 실제 값은 숨은 입력칸(name)에 두므로 저장되는 값은 가려지지 않은 원문이다.
const starOut=s=>s.replace(/[0-9A-Za-z]/g,"*");
function maskSecret(kind,value){const v=value.trim();if(kind==="id"){const m=v.match(/^(\d{6})-?(\d)[\d*]{6}$/);if(m)return `${m[1]}-${m[2]}******`;return v.slice(0,4)+starOut(v.slice(4))}
  const parts=v.split("-");if(parts.length>1)return parts.map((p,i)=>i===0?p:i===parts.length-1?starOut(p.slice(0,-2))+p.slice(-2):starOut(p)).join("-");
  return v.slice(0,3)+starOut(v.slice(3,-2))+v.slice(-2)}
function renderSecret(field){const view=field.querySelector(".secret-view"),real=field.querySelector("input[type=hidden]"),shown=field.classList.contains("shown");
  if(document.activeElement===view&&!view.readOnly)return;view.value=shown||!real.value?real.value:maskSecret(field.dataset.kind,real.value);view.readOnly=!shown&&!!real.value;
  view.title=view.readOnly?"눈 버튼을 눌러 전체 번호를 확인·수정하세요.":""}
function setSecretShown(field,shown){field.classList.toggle("shown",shown);const btn=field.querySelector(".secret-toggle"),text=`${field.dataset.label} ${shown?"가리기":"보기"}`;btn.setAttribute("aria-pressed",String(shown));btn.setAttribute("aria-label",text);btn.title=text;renderSecret(field)}
function refreshSecrets(form){form.querySelectorAll(".secret-field").forEach(f=>setSecretShown(f,false))}
function initSecrets(form){form.querySelectorAll(".secret-field").forEach(field=>{const view=field.querySelector(".secret-view"),real=field.querySelector("input[type=hidden]");
  view.addEventListener("input",()=>{if(!view.readOnly)real.value=view.value});view.addEventListener("blur",()=>renderSecret(field));
  field.querySelector(".secret-toggle").addEventListener("click",()=>setSecretShown(field,!field.classList.contains("shown")))});
  // 숨은 입력칸은 reset으로 비워지지 않으므로 직접 비운다.
  form.addEventListener("reset",()=>{form.querySelectorAll(".secret-field input[type=hidden]").forEach(i=>{i.value=""});setTimeout(()=>refreshSecrets(form))});refreshSecrets(form)}
function formPayload(form){const d=Object.fromEntries(new FormData(form));return {customer_profile:{customer_type:d.customer_type,residence_status:d.residence_status,name_ko:d.name_ko||null,name_eng:d.name_eng||null,identification_no:d.identification_no||null,account_number:d.account_number||null},transaction_request:{raw_transaction_purpose:d.raw_transaction_purpose||null,remittance_currency:(d.remittance_currency||"").toUpperCase()||null,remittance_amount:d.remittance_amount||null,recipient_info:{recipient_type:d.recipient_type||null,recipient_name:d.recipient_name||null,recipient_country:d.recipient_country||null,beneficiary_bank_name:d.beneficiary_bank_name||null,swift_bic:(d.swift_bic||"").trim().toUpperCase()||null}}}}
function resetDownstream(){Object.assign(state,{analysis:null,candidates:[],reason:null,confirmedReason:null,reasonViews:{},regulations:[],documents:[],docsInfo:null,procedure:null,swift:null,swiftQueried:null,completed:null});clearDownstreamViews();}
// ③~⑥ 화면에 남아 있는 이전 거래의 표시 내용을 지운다. 상태(state)만 비우면
// 이미 그려진 분석 결과/후보/법령/SWIFT 결과가 화면에 그대로 남아 헷갈린다.
function clearDownstreamViews(){
  $("#analysisResult").innerHTML="";$("#reasonCandidates").innerHTML="";clearDirectSearch(true);updateReasonNext();
  clearRegulationViews();
  $("#swiftInput").value="";$("#swiftResult").innerHTML="";$("#swiftStale").hidden=true;$("#swiftAckWrap").hidden=true;$("#swiftAck").checked=false;updateSwiftGate();
  $("#summaryGrid").innerHTML="";$("#unresolved").innerHTML="";$("#ackWrap").hidden=true;$("#acknowledge").checked=false;$("#completeBtn").disabled=false;$("#completeBtn").textContent="처리 완료";$("#completeDone").hidden=true;
}
// ④ 법령·필요서류 화면의 표시 내용을 지운다. 사유코드를 다시 확인하면 이전
// 사유코드 기준의 법령·필요서류·지급절차 판정이 남지 않도록 이것부터 비운다.
function clearRegulationViews(){
  $("#reasonSwitch").hidden=true;$("#reasonSwitch").innerHTML="";$("#lookupPanel").innerHTML="";$("#procedureResult").innerHTML="";$("#fxBox").hidden=true;$("#fxInfo").innerHTML="";$("#usdManual").value="";$("#documentsList").innerHTML="";$("#docsJudge").innerHTML="";$("#regulationsList").innerHTML="";
  const documented=$('input[name=documented][value="true"]');if(documented)documented.checked=true;$("#documentsNext").disabled=false;
  $("#procedureAckWrap").hidden=true;$("#procedureAck").checked=false;$("#docsModeNote").hidden=true;$("#docsCaption").textContent="(은행원 직접 확인)";$("#documentsList").classList.remove("docs-reference");
}
// ③ 분석 시작: 분석할 송금 목적이 있어야 켠다.
function updateAnalyzeGate(){const hint=!state.transaction?"②에서 거래정보를 확정해야 분석할 수 있습니다.":!(state.transaction.raw_transaction_purpose||"").trim()?"송금 목적이 비어 있습니다. ②에서 송금 목적을 입력하세요.":"";
  $("#analyzeBtn").disabled=Boolean(hint);$("#analyzeHint").textContent=hint;$("#analyzeHint").hidden=!hint}
// ③ 다음: 후보가 있어야 켠다. ④는 보던 후보(없으면 1순위)부터 연다. 사유코드는 ④ '다음'에서 확정한다.
function updateReasonNext(){const ready=state.candidates.length>0,hint=!ready?(state.analysis?"일치하는 사유코드 후보가 없습니다. 아래 '직접 찾기'에서 사유코드를 고르세요.":"분석 시작 후 진행할 수 있습니다."):state.reason?`④에서 보던 후보(${state.reason.code})로 이어서 비교합니다.`:"후보를 누르거나 '다음'을 누르면 ④에서 법령·필요서류를 비교합니다.";
  $("#reasonNext").disabled=!ready;$("#reasonHint").textContent=hint;$("#reasonHint").hidden=false}
function hasProgress(){return Boolean(state.file)||state.maxReached>1}
function updateRestartButton(){$("#restartBtn").hidden=state.step>6||!hasProgress()}
// 새 거래 시작/처음으로: 상태와 ①~⑥ 화면을 모두 초기화하고 ①로 돌아간다.
function startOver(){
  if(state.previewUrl)URL.revokeObjectURL(state.previewUrl);
  state=initialState();
  $("#confirmForm").reset();delete $("#confirmForm").dataset.tried;markRequired($("#confirmForm"));$("#bankList").innerHTML="";bankMap=new Map();
  $("#filePreview").hidden=true;$("#filePreview").innerHTML="";fileInput.value="";$("#ocrStart").disabled=true;
  $("#ocrWarnings").innerHTML="";$("#documentPreview").innerHTML='<p class="empty">업로드한 신청서가 없습니다.</p>';$("#analysisSource").innerHTML="";
  clearDownstreamViews();
  go(1);
}
// 완료 처리 전이면 입력한 내용이 사라진다는 것을 한 번 확인한다.
function requestStartOver(){
  if(state.maxReached<7&&hasProgress()&&!window.confirm("진행 중인 거래 정보를 모두 지우고 처음으로 돌아갈까요?"))return;
  startOver();
}

// 국가 코드 → 이름(⑥ 요약에 "북한 (KP)"처럼 보여 준다). 목록을 못 불러오면 코드만 보여 준다.
const countryNames=new Map();
const countryLabel=code=>code?(countryNames.has(code)?`${countryNames.get(code)} (${code})`:code):"";
// 실행 환경 표시. 처음 열 때와 OCR·거래 분석을 마칠 때마다 다시 받아, 키가 만료돼 대체된 것도 바로 보이게 한다.
async function loadModeCard(){try{const config=await api.config();$("#modeCard").innerHTML=config.badges.map(x=>`<p class="mode-row"><span>${esc(x.label)}</span><strong>${esc(x.value)}</strong></p>`).join("")+`<p class="mode-warning">⚠ Mock/데모 데이터가 포함되어 있습니다 — 실무 적용 전 검증 필요</p>`;$("#ocrModeInfo").textContent=`현재 OCR 모드: ${config.badges.find(x=>x.label==="OCR")?.value||"-"} · 외화송금신청서만 업로드하세요.`}catch{$("#modeCard").innerHTML="<p>백엔드 연결을 확인해주세요.</p>"}}
async function init(){
  renderNav();go(1);
  loadModeCard();  // 키 확인으로 몇 초 걸릴 수 있어 기다리지 않는다
  // 실행 환경 카드는 펼쳐도 사이드바가 화면 높이 안에 들어올 때만 펼쳐 둔다(낮은 화면에서는 접어 둠).
  const modeWrap=$("#modeCardWrap"),side=$("#sidebar");modeWrap.open=true;if(side.scrollHeight>side.clientHeight)modeWrap.open=false;
  try{const rows=await api.countries();rows.forEach(c=>countryNames.set(c.code,c.name));const option=c=>`<option value="${esc(c.code)}">${esc(c.name)} (${esc(c.code)})</option>`;$("#countrySelect").insertAdjacentHTML("beforeend",`<optgroup label="주요 국가">${rows.filter(c=>c.major).map(option).join("")}</optgroup><optgroup label="전체 국가 (가나다순)">${rows.filter(c=>!c.major).map(option).join("")}</optgroup>`)}catch{toast("국가 목록을 불러오지 못했습니다. 새로고침해 주세요.")}
  markRequired($("#confirmForm"));
}

const fileInput=$("#applicationFile");
// 브라우저/OS가 file.type을 비우거나(특히 드래그앤드롭) 엉뚱한 값(예: application/octet-stream)으로
// 줄 수 있어, MIME 타입만으로 판단/사용하지 않고 항상 파일 확장자를 우선한다.
const extMime=name=>/\.pdf$/i.test(name||"")?"application/pdf":/\.png$/i.test(name||"")?"image/png":/\.jpe?g$/i.test(name||"")?"image/jpeg":"";
const isPdfFile=file=>file&&(extMime(file.name)==="application/pdf"||(!extMime(file.name)&&file.type==="application/pdf"));
const isImageFile=file=>file&&(extMime(file.name).startsWith("image/")||(!extMime(file.name)&&file.type.startsWith("image/")));
// <iframe>/<img>가 blob: URL을 PDF/이미지로 렌더링하려면 그 blob 자체의 Content-Type이
// 정확해야 한다(파일의 원래 file.type을 그대로 물려받으므로), 확장자로 추정한 타입을 명시한
// Blob으로 다시 감싸서 만든다.
function previewableUrl(file){
  const mime=extMime(file.name);
  if(mime&&mime!==file.type)return URL.createObjectURL(new Blob([file],{type:mime}));
  return URL.createObjectURL(file);
}
fileInput.onchange=()=>selectFile(fileInput.files[0]);
function selectFile(file){if(!file)return;if(file.size>20*1024*1024){toast("파일은 20MB 이하여야 합니다.");fileInput.value="";return}state.file=file;state.previewImage=null;$("#ocrStart").disabled=false;updateRestartButton();const box=$("#filePreview");box.hidden=false;if(state.previewUrl)URL.revokeObjectURL(state.previewUrl);state.previewUrl=previewableUrl(file);box.innerHTML=isImageFile(file)?`<img src="${state.previewUrl}" alt="업로드 이미지 미리보기"><p>${esc(file.name)}</p>`:`<strong>📄 ${esc(file.name)}</strong>`}
const dz=$("#dropzone");["dragenter","dragover"].forEach(e=>dz.addEventListener(e,x=>{x.preventDefault();dz.classList.add("drag")}));["dragleave","drop"].forEach(e=>dz.addEventListener(e,x=>{x.preventDefault();dz.classList.remove("drag")}));dz.addEventListener("drop",e=>{fileInput.files=e.dataTransfer.files;selectFile(e.dataTransfer.files[0])});
$("#ocrStart").onclick=async()=>{if(!state.file)return;const result=await task("신청서를 분석하는 중입니다. 최대 2분 정도 걸릴 수 있습니다.",()=>api.ocr(state.file));state.previewImage=result.preview_image||null;delete result.preview_image;state.ocr=result;state.customer=result.customer_profile;state.transaction=result.transaction_request;resetDownstream();renderOcr();advance(2);loadModeCard()};
function renderOcr(){const r=state.ocr;$("#ocrWarnings").innerHTML=(r?.engine?`<p class="law-source">인식: ${esc(r.engine)}</p>`:"")+(r?.warnings||[]).map(w=>`<div class="${w.includes("Mock")?"error":"warning"}">${esc(w)}</div>`).join("");const prev=$("#documentPreview");if(state.previewImage){prev.innerHTML=`<img src="${state.previewImage}" alt="원본 신청서 첫 페이지">`}else if(state.previewUrl){prev.innerHTML=isPdfFile(state.file)?`<iframe src="${state.previewUrl}#page=1" title="신청서 첫 페이지"></iframe>`:`<img src="${state.previewUrl}" alt="원본 신청서">`}const form=$("#confirmForm");setForm(form,state.customer);const recipient=state.transaction?.recipient_info||{};setForm(form,{...state.transaction,...recipient,recipient_country:(recipient.recipient_country||"").trim().toUpperCase()});["customer_type","residence_status","recipient_type"].forEach(n=>form.elements[n].value="");delete form.dataset.tried;markRequired(form);refreshSecrets(form)}
// ② 필수 항목(*): 버튼 옆에 남은 개수를 보여 주고, '다음'을 누른 뒤에는 빈 칸을 강조한다.
function markRequired(form){const fields=[...form.querySelectorAll("[required]")],missing=fields.filter(x=>!x.value.trim());
  fields.forEach(x=>{const label=x.closest("label"),bad=Boolean(form.dataset.tried)&&missing.includes(x);label.classList.toggle("field-invalid",bad);let msg=label.querySelector(".field-error");
    if(bad&&!msg){msg=document.createElement("small");msg.className="field-error";msg.textContent="필수 입력 항목입니다.";label.append(msg)}else if(!bad&&msg)msg.remove()});
  const hint=$("#confirmHint");hint.textContent=missing.length?`필수 항목(*) ${missing.length}개를 선택하세요.`:"";hint.hidden=!missing.length;return missing}
$$("#confirmForm [required]").forEach(x=>x.addEventListener("change",()=>markRequired($("#confirmForm"))));
$("#countrySelect").onchange=async e=>{const list=$("#bankList");list.innerHTML="";bankMap=new Map();if(!e.target.value)return;try{const banks=await api.banks(e.target.value);bankMap=new Map(banks.map(b=>[b.bank_name,b.swift_code]));list.innerHTML=banks.map(b=>`<option value="${esc(b.bank_name)}"></option>`).join("")}catch{}}
initSecrets($("#confirmForm"));
$("#confirmForm").elements.beneficiary_bank_name.addEventListener("change",e=>{const swift=bankMap.get(e.target.value);if(swift)$("#confirmForm").elements.swift_bic.value=swift});
$("#confirmForm").onsubmit=async e=>{e.preventDefault();const form=e.currentTarget;form.dataset.tried="1";const missing=markRequired(form);if(missing.length){missing[0].focus();return}const payload=formPayload(e.currentTarget);const result=await task("거래정보를 저장하고 고객 정보를 조회하는 중입니다.",()=>api.confirm({...payload,ocr_original:state.ocr||null}));state.customer=payload.customer_profile;state.transaction=payload.transaction_request;state.transactionId=result.transaction_id;state.lookup=result.system_lookup;resetDownstream();$("#analysisSource").innerHTML=`<strong>${esc(state.transaction.raw_transaction_purpose||"송금 목적 없음")}</strong><small> ${esc(state.transaction.remittance_currency||"")} ${money(state.transaction.remittance_amount)}</small>`;advance(3)};

$("#analyzeBtn").onclick=async()=>{state.reason=null;state.confirmedReason=null;state.candidates=[];state.reasonViews={};$("#reasonCandidates").innerHTML="";clearDirectSearch(true);updateReasonNext();const analysis=await task("AI가 거래 문맥을 분석하는 중입니다.",()=>api.analyze({customer_profile:state.customer||{},transaction_request:state.transaction||{}}));state.analysis=analysis;loadModeCard();state.candidates=await task("사유코드 후보를 검색하는 중입니다.",()=>api.recommendReason({query_text:`${analysis.normalized_purpose} ${state.transaction?.raw_transaction_purpose||""}`}));renderAnalysis()};
function renderAnalysis(){const a=state.analysis;$("#analysisResult").innerHTML=(a.fallback_notice?`<div class="${a.fallback_notice.includes("Mock")?"error":"warning"}">${esc(a.fallback_notice)}</div>`:"")+`<div class="metrics"><div class="metric"><small>거래 유형</small><strong>${esc(state.analysis.transaction_category)}</strong></div><div class="metric"><small>거래 행위</small><strong>${esc(state.analysis.transaction_action)}</strong></div><div class="metric"><small>거래 성격</small><strong>${esc(state.analysis.transaction_nature)}</strong></div><div class="metric"><small>정규화 목적</small><strong>${esc(state.analysis.normalized_purpose)}</strong></div></div>`+(a.engine?`<p class="law-source">분석: ${esc(a.engine)}</p>`:"");$("#reasonCandidates").innerHTML=state.candidates.length?state.candidates.map((c,i)=>`<button type="button" class="candidate${c.manual?" manual":""}" data-cand="${i}"><span><strong>${c.manual?'<b class="cand-rank">직접 선택</b>':""}${esc(c.reason_code.code)} · ${esc(c.reason_code.name)}<em class="cand-tag" hidden></em></strong><small>${esc(c.reason_code.category)} · ${c.manual?"검색 후보에 없어 직접 찾아 고른 사유코드":`일치 키워드: ${esc(c.matched_keywords.join(", ")||"없음")}`}</small></span><span class="cand-go">법령·필요서류 보기 →</span></button>`).join(""):`<div class="warning">일치하는 사유코드 후보가 없습니다. 아래에서 직접 찾아 고르세요.</div>`;$("#reasonDirect").hidden=false;$$("#reasonCandidates [data-cand]").forEach(b=>b.onclick=()=>openReason(state.candidates[Number(b.dataset.cand)].reason_code));markCandidates();updateReasonNext()}
// 사유코드 후보 재선택: ④에서 다른 후보로 바로 바꿔 볼 수 있게, 한 번 조회한 후보의
// 법령·필요서류(체크 상태 포함)를 사유코드별로 기억한다(state.reasonViews). 다시 고르면
// 검색하지 않고 그대로 보여 준다. 이 신청서의 사유코드는 마지막으로 고른 후보 하나다.
// 사유코드의 적용 고객(개인 고객용 등)과 고객유형이 어긋나면 안내하고 확인 체크를 받는다(막지 않음, 41.133).
const SCOPE_LABELS={ALL:"공통",INDIVIDUAL:"개인",CORPORATE:"법인"};
function renderScopeWarning(){const w=state.docsInfo?.scopeWarning||"";$("#scopeWarning").hidden=!w;$("#scopeWarningText").textContent=w}
function stashReasonView(){if(state.reason)state.reasonViews[state.reason.code]={regulations:state.regulations,documents:state.documents,docsInfo:state.docsInfo}}
function switchReason(reason){stashReasonView();const saved=state.reasonViews[reason.code];state.reason=reason;procedureSeq++;
  Object.assign(state,{regulations:saved?.regulations||[],documents:saved?.documents||[],docsInfo:saved?.docsInfo||null,naEditing:null,procedure:null});
  $("#procedureResult").innerHTML="";$("#procedureAck").checked=false;$("#procedureAckWrap").hidden=true;$("#scopeAck").checked=false;renderScopeWarning();$("#documentsList").innerHTML="";$("#docsJudge").innerHTML="";$("#regulationsList").innerHTML="";
  // 사유코드가 바뀌면 ④부터 다시 확인해야 하므로 ⑤·⑥의 완료 표시를 지운다.
  if(state.maxReached<7)state.maxReached=Math.min(state.maxReached,4);renderNav();markCandidates()}
// ③에서 고른 후보로 ④를 연다(저장하지 않음). 사유코드는 ④ '다음'에서 확정·저장한다.
function openReason(reason){if(reason.code!==state.reason?.code){if(!state.reason)clearRegulationViews();switchReason(reason)}advance(4)}
// ③ 후보 목록에 ④에서 비교 중인 후보·확정한 후보·이미 본 후보를 표시한다.
function markCandidates(){$$("#reasonCandidates .candidate").forEach(card=>{const tag=card.querySelector(".cand-tag"),code=state.candidates[Number(card.dataset.cand)]?.reason_code.code;
  const current=Boolean(state.reason)&&state.reason.code===code,confirmed=state.confirmedReason?.code===code,seen=!current&&Boolean(state.reasonViews[code]);card.classList.toggle("current",current);
  tag.className=`cand-tag ${confirmed?"confirmed":current?"current":"seen"}`;tag.textContent=confirmed?"✓ 확정":current?"비교 중":seen?"✓ 조회함":"";tag.hidden=!confirmed&&!current&&!seen})}
function renderReasonSwitch(){const box=$("#reasonSwitch"),r=state.reason;if(!r){box.hidden=true;box.innerHTML="";return}
  const cur=state.candidates.find(c=>c.reason_code.code===r.code);box.hidden=false;
  box.innerHTML=`<div class="reason-current"><small>비교 중인 사유코드${state.confirmedReason?.code===r.code?' <em class="cand-tag confirmed">✓ 확정</em>':""}</small><strong>${esc(r.code)} · ${esc(r.name)}</strong><span>${esc(r.category)}${cur?.manual?" · 직접 선택":""}</span></div>${state.candidates.length<2?"":`<div class="reason-others"><small>다른 후보로 바꿔 보기 · ✓는 이미 본 후보입니다(체크한 서류도 그대로 남아 있습니다). 아래 '다음'을 누르면 지금 보고 있는 사유코드로 확정됩니다.</small><div class="reason-chips">${state.candidates.map((c,i)=>{const code=c.reason_code.code,active=code===r.code,seen=!active&&Boolean(state.reasonViews[code]);return `<button type="button" class="reason-chip${active?" active":""}" data-reason="${i}"${active?' aria-current="true" disabled':""}>${seen?'<span class="seen">✓</span>':""}${esc(code)} · ${esc(c.reason_code.name)}${c.manual?" <b>(직접 선택)</b>":""}</button>`}).join("")}</div></div>`}`;
  box.querySelectorAll("[data-reason]").forEach(b=>b.onclick=async()=>{switchReason(state.candidates[Number(b.dataset.reason)].reason_code);await loadRegulation()})}
$("#reasonNext").onclick=()=>{const reason=state.reason||state.candidates[0]?.reason_code;if(reason)openReason(reason)};
// 후보에는 유사도 숫자나 순위를 붙이지 않는다(코사인 유사도는 정답 확률이 아니라 0.6~0.8에 몰려 오해를 산다).
// 직접 찾아 고른 사유코드에만 "직접 선택"을 붙인다.
// ③ 검색 후보(상위 5개)에 맞는 사유코드가 없으면 사유코드 마스터에서 직접 찾아 고른다. 고른 사유코드는 후보 끝에
// "직접 선택"으로 붙어 ④에서 같은 방식으로 비교·확정되고, 처리 로그에 "직접 선택"으로 남는다.
function clearDirectSearch(hide){clearTimeout(directTimer);directSeq++;$("#reasonDirectInput").value="";$("#reasonDirectResults").innerHTML="";if(hide)$("#reasonDirect").hidden=true}
function pickDirectReason(reason){let c=state.candidates.find(x=>x.reason_code.code===reason.code);if(!c){c={reason_code:reason,score:null,matched_keywords:[],manual:true};state.candidates.push(c);renderAnalysis()}clearDirectSearch(false);openReason(c.reason_code)}
$("#reasonDirectInput").oninput=e=>{clearTimeout(directTimer);const q=e.target.value.trim();if(!q){$("#reasonDirectResults").innerHTML="";return}
  directTimer=setTimeout(async()=>{const seq=++directSeq;let rows;try{rows=await api.reasons(q)}catch(error){if(seq===directSeq)$("#reasonDirectResults").innerHTML=`<p class="hint">사유코드를 검색하지 못했습니다: ${esc(error.message)}</p>`;return}if(seq!==directSeq)return;const shown=rows.slice(0,8);
    $("#reasonDirectResults").innerHTML=shown.length?shown.map((r,i)=>`<button type="button" class="reason-direct-item" data-direct="${i}"><strong>${esc(r.code)} · ${esc(r.name)}</strong><small>${esc(r.category)} · ${esc(r.description||"")}</small></button>`).join("")+(rows.length>shown.length?`<p class="hint">${rows.length}건 중 ${shown.length}건만 표시합니다. 더 구체적으로 입력하세요.</p>`:""):'<p class="hint">일치하는 사유코드가 없습니다.</p>';
    $$("#reasonDirectResults [data-direct]").forEach(b=>b.onclick=()=>{const {id,...reason}=shown[Number(b.dataset.direct)];pickDirectReason(reason)})},250)};

async function loadRegulation(){renderReasonSwitch();if(!state.reason){updateDocsGate();$("#documentsList").innerHTML='<p class="empty">③에서 사유코드 후보를 고르면 필요서류가 표시됩니다.</p>';$("#regulationsList").innerHTML='<p class="empty">③에서 사유코드 후보를 고르면 필요서류 법적 근거가 표시됩니다.</p>';return}const code=state.reason.code;if(!state.regulations.length&&!state.reasonViews[code]){try{const result=await task("필요서류 법적 근거를 검색하는 중입니다.",()=>api.regulation({reason_code:state.reason,analysis:state.analysis,transaction_request:state.transaction,customer_type:state.customer?.customer_type||null}));if(state.reason?.code!==code)return;state.regulations=result.matches;state.documents=result.required_documents.items;const rd=result.required_documents;state.docsInfo={judgedBy:rd.judged_by||null,notice:rd.judge_notice||null,designation:result.designation||null,scopeWarning:result.customer_scope_warning||null};stashReasonView();renderRegulations();await evaluateProcedure()}catch{}}else{renderRegulations();if(!state.procedure)await evaluateProcedure()}}
function renderRegulations(){$("#lookupPanel").innerHTML=state.lookup?`<div class="metrics"><div class="metric"><small>등록 고객</small><strong>${state.lookup.is_registered_customer?"등록":"미등록/신규"}</strong></div><div class="metric"><small>연간 누계액(USD)${Number(state.lookup.processed_cumulative_usd)>0?` · 당행 처리 ${money(state.lookup.processed_cumulative_usd)} 포함`:""}</small><strong>${money(state.lookup.annual_accumulated_usd)}</strong></div><div class="metric"><small>거래외국환은행</small><strong>${LABELS[state.lookup.designated_bank_status]||"-"}</strong></div><div class="metric"><small>체납 여부</small><strong>${state.lookup.is_delinquent_borrower?"확인 필요":"없음"}</strong></div></div>`:"";$("#documentsList").innerHTML=state.documents.map(renderDocItem).join("")||'<p class="empty">법령 원문에서 필요서류를 찾지 못했습니다. 오른쪽 법적 근거 원문을 직접 확인하세요.</p>';renderDocsJudge();renderScopeWarning();$("#regulationsList").innerHTML=state.regulations.map(m=>`<details class="law-item"><summary>${esc(m.law_name)} ${esc(m.article||"")} ${m.is_sample?'<span class="badge">샘플</span>':""}</summary><div class="law-body"><p>${esc(m.content)}</p><p class="law-source">출처: ${esc(m.file_name)}${m.page_number?`, p.${m.page_number}`:""}</p></div></details>`).join("")||'<div class="warning">관련 법령을 찾지 못했습니다. 최신 원문을 직접 확인하세요.</div>';$$('[data-doc]').forEach(x=>x.onchange=()=>{state.documents[Number(x.dataset.doc)].checked=x.checked;updateDocsGate()});wireNotApplicable();updateDocsGate()}
// 필요서류 "해당 없음" 처리: AI는 서류를 빼지 않고 제안만 하므로(41.127), 은행원이 받지 않은 서류를 받았다고
// 체크하지 않도록 사유를 남기고 해당 없음으로 처리할 수 있게 한다(체크한 것과 같이 다음 단계 조건을 채움).
// AI 제안이 붙은 서류는 "AI 제안 확인"을 미리 골라 두고, 사유에 AI 제안의 이유를 남긴다(Streamlit과 같음).
// 일반 증빙서류(제4-2조)는 지급절차 판정이 증빙/무증빙을 정하고, 판정이 붙인 서류는 판정을 따르므로 제외한다.
const NA_REASONS=["이 거래와 무관한 서류","이전 거래에서 이미 제출","기타(직접 입력)"],NA_AI="AI 제안 확인";
const JUDGE_CAPTION="법령 원문에서 찾은 서류를 모두 보여 주고, 해당 없음·조건부로 보이는 서류에는 AI 제안을 붙였습니다. 제안과 근거를 확인해 '해당 없음'으로 처리하세요.";
const aiNaReason=d=>(d.ai_reason?.trim()?`${NA_AI}: ${d.ai_reason.trim()}`:NA_AI).slice(0,200);
const isGenericEvidence=d=>d.name.replace(/\s/g,"")==="지급등의사유와금액을입증하는서류";
function canMarkNotApplicable(d){return mustCheckDocument(d)&&!d.is_conditional&&!d.fromProcedure&&!isGenericEvidence(d)}
// '해당 없음' 버튼이 없는 서류에는 왜 없는지 이름 아래에 적는다(Streamlit과 같은 문구).
function naLockReason(d){if(!mustCheckDocument(d)||canMarkNotApplicable(d)||d.notApplicable)return "";
  if(d.fromProcedure)return "지급절차 판정 기준 서류 · 개별로 뺄 수 없음";
  if(isGenericEvidence(d))return "제4-2조 공통 증빙 · 필요 없으면 위 지급절차 판정에서 '무증빙' 선택";
  if(d.is_conditional)return "조건부 · 체크하지 않아도 진행";return ""}
function renderDocItem(d,i){
  const badge=d.item_type==="report_duty"?'<span class="badge duty">신고 의무</span>':"";
  const cond=d.applicability==="conditional"&&d.applicability_note?`<small class="doc-note">조건: ${esc(d.applicability_note)}</small>`:"";
  const hint=d.ai_suggestion&&!d.notApplicable?`<small class="doc-ai-hint">${d.ai_verified?"AI 제안":"AI 제안(근거 미확인)"}: ${d.ai_suggestion==="not_applicable"?"이 거래에 해당 없음":"조건부"}${d.ai_reason?` — ${esc(d.ai_reason)}`:""}</small>`:"";
  if(d.notApplicable)return `<div class="doc-row doc-na"><label class="doc-item"><input type="checkbox" data-doc="${i}" disabled><span class="doc-item-text">${badge}<s>${esc(d.name)}</s><small class="doc-na-reason">해당 없음: ${esc(d.notApplicable)}</small></span></label><div class="doc-actions"><button type="button" class="btn doc-na-btn" data-na-undo="${i}">되돌리기</button></div></div>`;
  let actions="";
  if(canMarkNotApplicable(d))actions=state.naEditing===i?`<div class="doc-na-form"><select data-na-reason="${i}" aria-label="해당 없음 사유">${d.ai_suggestion?`<option selected>${NA_AI}</option>`:'<option value="">사유 선택</option>'}${NA_REASONS.map(r=>`<option>${r}</option>`).join("")}</select><input data-na-text="${i}" maxlength="200" placeholder="사유 입력" hidden><button type="button" class="btn primary doc-na-btn" data-na-ok="${i}">확인</button><button type="button" class="btn doc-na-btn" data-na-cancel="${i}">취소</button></div>`:`<button type="button" class="btn doc-na-btn" data-na="${i}">해당 없음</button>`;
  const lock=naLockReason(d)?`<small class="doc-lock">${esc(naLockReason(d))}</small>`:"";
  return `<div class="doc-row${d.fromProcedure?" doc-required":""}"><label class="doc-item"><input type="checkbox" data-doc="${i}" ${d.checked?"checked":""}><span class="doc-item-text">${badge}${esc(d.name)}${cond}${hint}${lock}</span></label>${actions?`<div class="doc-actions">${actions}</div>`:""}</div>`}
function wireNotApplicable(){
  $$('[data-na]').forEach(b=>b.onclick=()=>{state.naEditing=Number(b.dataset.na);renderRegulations();$(`[data-na-reason="${b.dataset.na}"]`)?.focus()});
  $$('[data-na-cancel]').forEach(b=>b.onclick=()=>{state.naEditing=null;renderRegulations()});
  $$('[data-na-reason]').forEach(s=>s.onchange=()=>{const input=$(`[data-na-text="${s.dataset.naReason}"]`);input.hidden=s.value!==NA_REASONS[2];if(!input.hidden)input.focus()});
  $$('[data-na-ok]').forEach(b=>b.onclick=()=>{const i=b.dataset.naOk,choice=$(`[data-na-reason="${i}"]`).value,typed=$(`[data-na-text="${i}"]`).value.trim();const reason=choice===NA_REASONS[2]?typed:choice===NA_AI?aiNaReason(state.documents[Number(i)]):choice;if(!reason){toast("해당 없음 사유를 선택하거나 입력하세요.");return}const d=state.documents[Number(i)];d.notApplicable=reason;d.checked=false;
    // 신고서가 해당 없으면 그 서식의 첨부서류도 함께 해당 없음으로 처리한다(되돌리면 함께 되돌림).
    state.documents.filter(x=>x.attachment_of===d.name&&!x.notApplicable).forEach(x=>{x.notApplicable=`${d.name} 해당 없음에 따름 (${reason})`;x.checked=false;x.naByParent=true});
    state.naEditing=null;renderRegulations()});
  $$('[data-na-undo]').forEach(b=>b.onclick=()=>{const d=state.documents[Number(b.dataset.naUndo)];delete d.notApplicable;delete d.naByParent;
    state.documents.filter(x=>x.attachment_of===d.name&&x.naByParent).forEach(x=>{delete x.notApplicable;delete x.naByParent});renderRegulations()});
}
// 필요서류 적용 판단(AI): 어떤 모델로 판단했는지, 판단하지 못했는지. AI는 서류를 빼지 않고 서류 옆에 제안만 붙인다.
function renderDocsJudge(){const info=state.docsInfo;if(!info){$("#docsJudge").innerHTML="";return}
  $("#docsJudge").innerHTML=(info.notice?`<div class="warning">${esc(info.notice)}</div>`:"")+(info.judgedBy?`<p class="law-source">적용 판단: ${esc(info.judgedBy)} · ${esc(JUDGE_CAPTION)}</p>`:"")}
// ④ 다음 버튼: 체크해야 할 필요서류를 모두 체크해야 하고, 지급절차 판정이 '선택한 방식으로
// 처리 불가'면 판정 결과 확인 체크를 해야 한다(자동으로 막지 않고 은행원이 명시적으로 확인).
// 사유코드 기준 필요서류가 참고용인지는 판정이 정한다(reason_documents_required, 무증빙 처리
// 가능이면 참고용). 판정이 붙인 서류(fromProcedure, 예: 취득경위 입증서류)는 항상 체크해야 한다.
function docsReferenceOnly(){return Boolean(state.procedure)&&!state.procedure.reason_documents_required}
function mustCheckDocument(d){return d.fromProcedure||!docsReferenceOnly()}
// '(요구 시)' 조건부 서류는 체크하지 않아도 진행을 막지 않는다(Streamlit과 같음).
function requiredDocuments(){return state.documents.filter(d=>mustCheckDocument(d)&&!d.is_conditional)}
function updateDocsGate(){
  const referenceOnly=docsReferenceOnly();
  $("#docsModeNote").hidden=!referenceOnly||!state.documents.length;
  $("#docsCaption").textContent=referenceOnly?"(무증빙 - 참고용)":"(은행원 직접 확인)";
  $("#documentsList").classList.toggle("docs-reference",referenceOnly);
  $$("[data-doc]").forEach(x=>{const d=state.documents[Number(x.dataset.doc)];x.disabled=!mustCheckDocument(d)||Boolean(d.notApplicable)});
  const pending=requiredDocuments().filter(x=>!x.checked&&!x.notApplicable),docsPending=pending.length>0;
  const procedureBlocked=Boolean(state.procedure)&&!state.procedure.can_proceed_as_selected;
  $("#procedureAckWrap").hidden=!procedureBlocked;
  const ackMissing=procedureBlocked&&!$("#procedureAck").checked;
  const scopeMissing=Boolean(state.docsInfo?.scopeWarning)&&!$("#scopeAck").checked;
  $("#documentsNext").disabled=!state.reason||docsPending||ackMissing||scopeMissing;
  const hint=!state.reason?"③에서 분석을 마치고 사유코드 후보를 고르세요.":docsPending?(pending.some(canMarkNotApplicable)?`필요서류 ${pending.length}건을 체크하거나 해당 없음으로 처리하세요.`:`필요서류 ${pending.length}건을 확인해 체크하세요.`):ackMissing?"지급절차 판정 결과 확인 체크 후 진행할 수 있습니다.":scopeMissing?"사유코드 안내 확인 체크 후 진행할 수 있습니다.":"";
  $("#documentsHint").textContent=hint;$("#documentsHint").hidden=!hint;
}
$("#procedureAck").onchange=updateDocsGate;$("#scopeAck").onchange=updateDocsGate;
// 판정은 입력이 바뀔 때마다 자동으로 다시 받는다. USD 환산액은 입력을 잠깐 멈추거나 Enter·칸 이동 때 반영한다.
let usdManualTimer;
$$('input[name=documented]').forEach(x=>x.onchange=()=>{updateDocsGate();evaluateProcedure()});
$("#usdManual").oninput=()=>{clearTimeout(usdManualTimer);usdManualTimer=setTimeout(evaluateProcedure,600)};
$("#usdManual").onchange=()=>{clearTimeout(usdManualTimer);evaluateProcedure()};
// 송금 통화가 USD가 아니면 서버가 한국은행 ECOS 매매기준율로 미화 환산한 뒤
// 판정한다. 은행원이 USD 환산액을 직접 입력하면 그 값이 우선한다. 증빙 처리는
// 금액 한도를 보지 않으므로 환산 정보를 숨긴다.
function renderFx(conv,documented){const c=conv||{};$("#fxBox").hidden=documented||c.source==="USD";if($("#fxBox").hidden)return;
  if(c.source==="manual"){$("#fxInfo").innerHTML=`<p class="info">은행원이 입력한 USD 환산액 <strong>USD ${esc(money(c.amount_usd))}</strong>로 판정했습니다.</p>`;return}
  if(c.error){$("#fxInfo").innerHTML=`<p class="warning">미화 자동 환산 실패: ${esc(c.error)} USD 환산액을 직접 입력하세요.</p>`;return}
  const rate=c.currency==="KRW"?"":` · 1 ${esc(c.currency)} = ${esc(money(c.krw_per_unit))}원, 1 USD = ${esc(money(c.krw_per_usd))}원`;
  $("#fxInfo").innerHTML=`<p class="info"><strong>${esc(c.currency)} ${esc(money(c.amount))} → USD ${esc(money(c.amount_usd))}</strong>${rate}<br><small>${esc(c.source)} ${esc(c.rate_date||"")} 기준 · 참고용이며 창구 적용 환율은 은행원이 확인합니다.</small></p>`}
// 증빙/무증빙 전환과 환산액 입력이 연달아 일어나면 응답 순서가 뒤바뀔 수 있어
// 마지막 요청의 응답만 화면에 반영한다.
let procedureSeq=0;
// 거래외국환은행 지정 대상일 수 있는지는 ④ 법령 검색 응답의 결과(근거 조문이 제10-11조제1항 어느 호의 조문인지)를 쓴다.
// 사유코드 구분("자본거래")으로 짐작하지 않는다(해외유학·체재 경비 같은 경상거래도 지정 대상이다).
function designationPayload(){const d=state.docsInfo?.designation;return {designation_required:Boolean(d?.required),designation_basis:d?.basis||null,designation_notice:d?d.notice||null:"거래외국환은행 지정 대상인지 확인하지 못했습니다. 제10-11조제1항 원문과 대조하세요."}}
async function evaluateProcedure(){if(!state.reason)return;const seq=++procedureSeq;const documented=$("input[name=documented]:checked").value==="true";const t=state.transaction||{};const manual=$("#usdManual").value.trim();const result=await api.procedure({designated_bank_status:state.lookup?.designated_bank_status||"NONE",...designationPayload(),is_documented:documented,amount_usd:manual&&Number(manual)>=0?manual:null,currency:t.remittance_currency||null,amount:t.remittance_amount??null,accumulated_usd:state.lookup?.annual_accumulated_usd||0,residence_status:state.customer?.residence_status||null,prior_small_exception_count:state.lookup?.small_amount_exception_count||0});if(seq!==procedureSeq||!state.reason)return;state.procedure=result;
  // 한도를 넘고 건당 5천불도 넘으면 무증빙으로 처리할 수 없어 서버가 증빙 기준으로 판정해 준다.
  if(result.forced_documented_reason)$('input[name=documented][value="true"]').checked=true;
  syncProcedureDocuments(result.additional_documents||[]);renderFx(state.procedure.usd_conversion,documented);const dg=state.docsInfo?.designation;$("#procedureResult").innerHTML=`${state.procedure.forced_documented_reason?`<div class="warning">${esc(state.procedure.forced_documented_reason)}</div>`:""}<div class="${state.procedure.can_proceed_as_selected?"success":"warning"}"><strong>${esc(state.procedure.message)}</strong><br><small>${esc(state.procedure.citation)}</small></div>${dg?.required?`<p class="law-source">거래외국환은행 지정 대상일 수 있음 · ${esc(dg.basis)}${dg.reason?` — ${esc(dg.reason)}`:""}</p>`:""}${state.procedure.notice?`<div class="warning">${esc(state.procedure.notice)}</div>`:""}`;$("#procedureAck").checked=false;updateDocsGate()}
// 판정이 요구하는 서류(예: 비거주자·외국인거주자가 증빙으로 보낼 때의 취득경위 입증서류)를
// 사유코드 기준 필요서류 뒤에 붙인다. 판정이 바뀌면 이전에 붙인 항목은 빼고 다시 붙인다.
function syncProcedureDocuments(names){const prev=new Map(state.documents.filter(d=>d.fromProcedure).map(d=>[d.name,d.checked]));const base=state.documents.filter(d=>!d.fromProcedure),extra=names.map(name=>({name,checked:prev.get(name)||false,fromProcedure:true}));
  // '(요구 시)' 조건부 서류는 선택 사항이라 판정이 붙인 필수 서류보다도 뒤, 맨 끝에 둔다.
  state.documents=[...base.filter(d=>!d.is_conditional),...extra,...base.filter(d=>d.is_conditional)];renderRegulations()}
$("#documentsNext").onclick=async()=>{if(!state.reason)return;const reason=state.reason,checked=Object.fromEntries(state.documents.filter(x=>!x.notApplicable).map(x=>[x.name,x.checked])),notApplicable=Object.fromEntries(state.documents.filter(x=>x.notApplicable).map(x=>[x.name,x.notApplicable]));// 지금 보고 있는 사유코드를 이 신청서의 사유코드로 확정하고, 그 기준의 필요서류 확인 내역을 함께 저장한다.
  if(state.transactionId)await task("사유코드와 필요서류 확인 내역을 저장하는 중입니다.",async()=>{await api.confirmReason(state.transactionId,reason.code,Boolean(state.candidates.find(c=>c.reason_code.code===reason.code)?.manual));return api.documents(state.transactionId,checked,notApplicable)});
  state.confirmedReason=reason;$("#swiftInput").value=state.transaction?.recipient_info?.swift_bic||"";$("#swiftStale").hidden=!(state.swift&&$("#swiftInput").value.trim().toUpperCase()!==state.swiftQueried);updateSwiftGate();advance(5)};

$("#swiftInput").oninput=e=>{$("#swiftStale").hidden=!(state.swift&&e.target.value.trim().toUpperCase()!==state.swiftQueried);updateSwiftGate()};
$("#swiftForm").onsubmit=async e=>{e.preventDefault();const code=$("#swiftInput").value.trim().toUpperCase();if(!/^[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?$/.test(code)){toast("SWIFT BIC는 8자리 또는 11자리 형식이어야 합니다.");return}state.swift=await task("SWIFT·제재 데이터를 조회하는 중입니다.",()=>api.swift(code,state.transaction?.recipient_info?.recipient_country));state.swiftQueried=code;$("#swiftStale").hidden=true;renderSwift()};
function renderSwift(){const r=state.swift;if(!r.found){$("#swiftResult").innerHTML=`<div class="error">${esc(r.message)}</div>`;$("#swiftAck").checked=false;updateSwiftGate();return}const countryWarned=Boolean(r.country_warnings?.length);$("#swiftResult").innerHTML=`<div class="${r.is_sanctioned?"error":countryWarned?"warning":"success"}">${r.is_sanctioned?"확인 필요 — 제재 데이터 등재 은행":countryWarned?"확인 필요 — 수취 국가":"정상"}</div><div class="metrics"><div class="metric"><small>수취은행</small><strong>${esc(r.bank_name)}</strong></div><div class="metric"><small>수취은행 국가</small><strong>${esc(r.country_name?`${r.country_name} (${r.country_code})`:r.country_code)}</strong></div><div class="metric"><small>SWIFT BIC</small><strong>${esc(r.swift_code)}</strong></div><div class="metric"><small>예상 소요시간</small><strong>${esc(r.estimated_days||"-")}</strong></div></div>${r.sanction_reason?`<div class="warning">제재 사유: ${esc(r.sanction_reason)}</div>`:""}${(r.country_warnings||[]).map(w=>`<div class="warning">${esc(w)}</div>`).join("")}${r.handling_note?`<p>${esc(r.handling_note)}</p>`:""}<p class="law-source">이 조회만으로 실제 송금 가능 여부를 자동 확정하지 않습니다.</p>`;$("#swiftAck").checked=false;updateSwiftGate()}
// ⑤ 다음 버튼: 지금 입력된 BIC로 조회해야 켜진다(조회 전이거나 조회 뒤 입력값을
// 바꾸면 꺼짐). 제재 데이터 등재 은행이거나 수취 국가 경고·처리 안내사항이 있으면 확인 체크도 해야 한다.
function updateSwiftGate(){
  const r=state.swift;
  const queried=Boolean(r)&&$("#swiftInput").value.trim().toUpperCase()===state.swiftQueried;
  // SWIFT 마스터에 없는 BIC는 수취은행을 확인할 수 없어 진행을 막는다(제재 은행은 마스터에 있어 조회된다).
  const notFound=queried&&!r.found;
  const needsAck=queried&&Boolean(r.found&&(r.is_sanctioned||r.handling_note||r.country_warnings?.length));
  const ackMissing=needsAck&&!$("#swiftAck").checked;
  $("#swiftAckWrap").hidden=!needsAck;
  $("#swiftNext").disabled=!queried||notFound||ackMissing;
  const hint=!r?"SWIFT BIC를 조회한 뒤 진행할 수 있습니다.":!queried?"변경된 SWIFT BIC로 다시 조회하세요.":notFound?"등록된 SWIFT BIC로 다시 조회해야 진행할 수 있습니다.":ackMissing?"조회 결과 확인 체크 후 진행할 수 있습니다.":"";
  $("#swiftHint").textContent=hint;$("#swiftHint").hidden=!hint;
}
$("#swiftAck").onchange=updateSwiftGate;$("#swiftNext").onclick=()=>advance(6);

function summaryItem(label,value,sub=""){return `<div class="summary-item"><small>${label}</small><strong>${esc(value||"-")}</strong>${sub?`<p>${esc(sub)}</p>`:""}</div>`}
function renderSummary(){const t=state.transaction||{},r=t.recipient_info||{};$("#summaryGrid").innerHTML=summaryItem("고객",state.customer?.name_ko||state.customer?.name_eng,`${LABELS[state.customer?.customer_type]||"-"} / ${LABELS[state.customer?.residence_status]||"-"}`)+summaryItem("송금",`${t.remittance_currency||""} ${money(t.remittance_amount)}`,state.procedure?(state.procedure.cumulative_added_usd!=null?`무증빙 · 처리 완료 시 연간 누계 +USD ${money(state.procedure.cumulative_added_usd)}`:"증빙 · 연간 누계 미반영"):"")+summaryItem("수취인",r.recipient_name,countryLabel(r.recipient_country))+summaryItem("수취은행",r.beneficiary_bank_name,r.swift_bic)+summaryItem("거래 분석",state.analysis?.normalized_purpose,state.analysis?.transaction_nature)+summaryItem("사유코드",state.confirmedReason?`${state.confirmedReason.code} · ${state.confirmedReason.name}`:"확정된 사유코드 없음")+summaryItem("SWIFT",state.swift?.found?(state.swift.is_sanctioned?"제재 데이터 등재":state.swift.country_warnings?.length?"확인 필요 — 수취 국가":"정상"):"조회 결과 없음",state.swift?.estimated_days?`예상 ${state.swift.estimated_days}`:"")+summaryItem("필요서류",docsReferenceOnly()&&!requiredDocuments().length?"무증빙 - 증빙서류 불필요":requiredDocuments().length?`${requiredDocuments().filter(x=>x.checked||x.notApplicable).length}/${requiredDocuments().length} 확인`:"정보 없음",requiredDocuments().filter(x=>x.notApplicable).map(x=>`해당 없음: ${x.name} (${x.notApplicable})`).join(" · "));const issues=[];if(state.swift?.found&&state.swift.is_sanctioned)issues.push("SWIFT 조회 결과 제재 데이터 등재 은행입니다.");(state.swift?.country_warnings||[]).forEach(w=>issues.push(w));const swiftBlocked=Boolean(state.swift&&!state.swift.found);if(swiftBlocked)issues.push("등록되지 않은 SWIFT BIC입니다. ⑤에서 등록된 BIC로 다시 조회해야 처리를 완료할 수 있습니다.");if(state.procedure&&!state.procedure.can_proceed_as_selected)issues.push(`지급절차 판정: ${state.procedure.message}`);if(state.docsInfo?.scopeWarning)issues.push(`사유코드: ${state.docsInfo.scopeWarning}`);if(!state.confirmedReason)issues.push("사유코드를 확정하지 않았습니다. ④에서 '다음'을 누르면 보고 있는 사유코드로 확정됩니다.");else if(state.reason&&state.reason.code!==state.confirmedReason.code)issues.push(`④에서 ${state.reason.code}를 보고 있지만 확정된 사유코드는 ${state.confirmedReason.code}입니다. 바꾸려면 ④에서 '다음'을 눌러 다시 확정하세요.`);if(requiredDocuments().some(x=>!x.checked&&!x.notApplicable))issues.push("필요서류가 모두 확인되지 않았습니다.");if(!state.swift)issues.push("SWIFT 조회를 하지 않았습니다.");else if($("#swiftInput").value.trim().toUpperCase()!==state.swiftQueried)issues.push("SWIFT 입력값 변경 후 재조회하지 않았습니다.");$("#unresolved").innerHTML=issues.length?`<div class="warning"><strong>확인이 필요한 항목</strong><ul>${issues.map(x=>`<li>${esc(x)}</li>`).join("")}</ul></div>`:"";$("#ackWrap").hidden=!issues.length;$("#acknowledge").checked=false;$("#completeBtn").disabled=!state.transactionId||issues.length>0;$("#acknowledge").onchange=e=>$("#completeBtn").disabled=!state.transactionId||swiftBlocked||!e.target.checked
  // 이미 처리 완료한 거래는 다시 완료하지 않게 막고, 완료 사실을 남겨 둔다.
  const done=state.completed&&state.completed.id===state.transactionId;$("#completeBtn").textContent=done?"✓ 처리 완료됨":"처리 완료";$("#completeDone").hidden=!done
  if(done){$("#completeBtn").disabled=true;$("#ackWrap").hidden=true;$("#completeDone").innerHTML=`<strong>✓ 처리 완료</strong> · 처리 번호 #${esc(state.completed.id)} · ${esc(state.completed.at)} · 처리 로그에서 확인할 수 있습니다.`}}
// 무증빙으로 처리하면 이번 송금액이 같은 고객의 다음 조회부터 연간 누계에 더해지도록 판정 결과를 함께 보낸다.
$("#completeBtn").onclick=async()=>{if(!state.transactionId||state.completed?.id===state.transactionId)return;const p=state.procedure;await task("거래를 완료 처리하는 중입니다.",()=>api.complete(state.transactionId,{cumulative_added_usd:p?.cumulative_added_usd??null,small_amount_exception:Boolean(p?.small_amount_exception)}));
  state.completed={id:state.transactionId,at:new Date().toLocaleString("sv-SE",{timeZone:"Asia/Seoul",hour12:false}).slice(0,16)};state.maxReached=7;renderNav();renderSummary();showDoneDialog()};
// 처리 완료 알림: 화면 가운데에 완료 사실과 요약을 띄우고, 처리 로그로 가거나 새 거래를 시작하게 한다.
function showDoneDialog(){const t=state.transaction||{},r=t.recipient_info||{},p=state.procedure,docs=requiredDocuments(),reason=state.confirmedReason,manual=state.candidates.find(c=>c.reason_code.code===reason?.code)?.manual;
  const rows=[["고객",state.customer?.name_ko||state.customer?.name_eng],["송금",`${t.remittance_currency||""} ${money(t.remittance_amount)}`],["수취인",[r.recipient_name,r.beneficiary_bank_name].filter(Boolean).join(" · ")],
    ["사유코드",reason?`${reason.code} · ${reason.name}${manual?" (직접 선택)":""}`:"-"],["필요서류",docsReferenceOnly()&&!docs.length?"무증빙 - 증빙서류 불필요":docs.length?`${docs.filter(x=>x.checked).length}건 받음${docs.some(x=>x.notApplicable)?` · 해당 없음 ${docs.filter(x=>x.notApplicable).length}건`:""} / 전체 ${docs.length}건`:"-"]];
  if(p?.cumulative_added_usd!=null)rows.push(["연간 누계 반영",`+USD ${money(p.cumulative_added_usd)}`]);
  $("#doneSub").textContent=`처리 번호 #${state.completed.id} · ${state.completed.at}`;$("#doneSummary").innerHTML=rows.map(([k,v])=>`<dt>${esc(k)}</dt><dd>${esc(v||"-")}</dd>`).join("");
  const dialog=$("#doneDialog");if(!dialog.open)dialog.showModal();$("#doneLogs").focus()}
$("#doneClose").onclick=()=>$("#doneDialog").close();
$("#doneLogs").onclick=()=>{$("#doneDialog").close();state.highlightLog=state.completed?.id??null;$("#logSearch").value="";go(7)};
$("#doneNew").onclick=()=>{$("#doneDialog").close();startOver()};
$("#resetBtn").onclick=requestStartOver;$("#restartBtn").onclick=requestStartOver;

const OCR_CORRECTION_EXCLUDES=new Set(["고객유형","고객 유형","거주자구분","거주자 구분","customer_type","residence_status"]);
function meaningfulCorrections(row){return Object.fromEntries(Object.entries(row.ocr_corrections||{}).filter(([key,value])=>!OCR_CORRECTION_EXCLUDES.has(key)&&String(value?.ocr??"").trim()!==""&&String(value?.ocr??"")!==String(value?.confirmed??"")))}
async function loadLogs(){const rows=await api.logs($("#logSearch").value);const corrections=rows.map(meaningfulCorrections);$("#logsBody").innerHTML=rows.map((x,i)=>`<tr class="clickable${x.id===state.highlightLog?" just-done":""}" data-log="${i}"><td>${esc(x.completed_at)}</td><td>${esc(x.customer_name)}</td><td>${esc(x.currency)} ${money(x.amount)}</td><td>${esc(x.recipient_name)}</td><td>${esc(x.bank_name)}</td><td>${esc(x.swift_bic)}</td><td>${esc(x.reason_code||"-")}${x.reason_code_manual?' <span class="badge">직접 선택</span>':""}</td><td><span>${esc(x.documents_summary)}</span>${x.cumulative_usd!=null?`<span class="badge">누계 +${money(x.cumulative_usd)}</span>`:""}${Object.keys(corrections[i]).length?'<span class="badge corrected">OCR 수정</span>':""}</td></tr>`).join("");$("#logsBody .just-done")?.scrollIntoView({block:"center"});$$('[data-log]').forEach(tr=>tr.onclick=()=>{const c=corrections[Number(tr.dataset.log)];$("#correctionDetail").innerHTML=Object.keys(c).length?`<div class="info"><strong>OCR 수정 내역</strong>${Object.entries(c).map(([k,v])=>`<p>${esc(k)}: ${esc(v.ocr)} → ${esc(v.confirmed)}</p>`).join("")}</div>`:""})}
async function loadCustomers(){const rows=await api.customers($("#customerSearch").value,$("#customerTypeFilter").value);$("#customersBody").innerHTML=rows.map(x=>`<tr><td>${esc(x.identification_no)}</td><td>${esc(x.name_ko)}</td><td>${esc(LABELS[x.customer_type])}</td><td>${esc(LABELS[x.residence_status])}</td><td>${esc(x.credit_rating)}</td><td>${money(x.annual_remittance_limit_usd)}</td><td>${money(x.annual_accumulated_usd)}</td><td>${esc(LABELS[x.designated_bank_status])}</td><td>${esc(x.designated_purpose||"-")}</td><td>${x.is_delinquent_borrower?'<span class="badge danger">확인</span>':"-"}</td></tr>`).join("")}
async function loadReasons(){const rows=await api.reasons($("#reasonSearch").value);$("#reasonsBody").innerHTML=rows.map(x=>`<tr><td>${esc(x.code)}</td><td>${esc(x.name)}</td><td>${esc(x.category)}</td><td>${esc(SCOPE_LABELS[x.customer_scope]||"공통")}</td><td title="${esc(x.description)}">${esc(x.description)}</td><td>${esc(x.required_documents.join(", "))}</td></tr>`).join("")}
async function loadPurposes(){const rows=await api.purposes($("#purposeSearch").value);$("#purposesBody").innerHTML=rows.map(x=>`<tr><td>${esc(x.code)}</td><td>${esc(x.major_name)}</td><td>${esc(x.middle_name)}</td><td>${esc(x.minor_seq)}</td></tr>`).join("")}
let debounce;[["#logSearch",loadLogs],["#customerSearch",loadCustomers],["#customerTypeFilter",loadCustomers],["#reasonSearch",loadReasons],["#purposeSearch",loadPurposes]].forEach(([s,fn])=>$(s).addEventListener("input",()=>{clearTimeout(debounce);debounce=setTimeout(fn,250)}));
$$('[data-go]').forEach(b=>b.onclick=()=>go(Number(b.dataset.go)));// 휴대폰·태블릿 메뉴: 메뉴 버튼이 열린 메뉴에 가려지므로 바깥(어두운 배경)을 누르거나 Esc로도 닫는다.
function setNavOpen(open){$("#sidebar").classList.toggle("open",open);$("#navBackdrop").classList.toggle("open",open);$("#mobileNav").setAttribute("aria-expanded",String(open))}
$("#mobileNav").onclick=()=>setNavOpen(!$("#sidebar").classList.contains("open"));
$("#navBackdrop").onclick=()=>setNavOpen(false);
document.addEventListener("keydown",e=>{if(e.key==="Escape"&&$("#sidebar").classList.contains("open"))setNavOpen(false)});
// 모바일에서 메뉴를 열면 메뉴 버튼이 가려지므로, 메뉴 밖을 누르면 닫는다.
document.addEventListener("click",e=>{const side=$("#sidebar");if(side.classList.contains("open")&&!side.contains(e.target)&&!e.target.closest("#mobileNav")){side.classList.remove("open");$("#mobileNav").setAttribute("aria-expanded","false")}});
window.addEventListener("fixar:admin-message",event=>toast(event.detail));
window.addEventListener("fixar:data-changed",event=>({logs:loadLogs,customers:loadCustomers,"reason-codes":loadReasons,"purpose-codes":loadPurposes}[event.detail]?.()));
init();
