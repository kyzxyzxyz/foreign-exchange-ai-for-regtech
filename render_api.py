"""FIXAR Vanilla Web UI용 FastAPI 연결 계층.

Render에서 ``uvicorn render_api:app``으로 실행하고, netlify/ 정적 화면이 이 API를
호출한다. 업무 로직은 Streamlit 화면과 같은 services/, schemas/, database/, rag/
코드를 그대로 재사용한다.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import os
import time
import uuid
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import Boolean, String, select
from sqlalchemy.orm import Mapped, mapped_column

from config.settings import get_settings
from database.connection import Base, get_session, init_db
from database.encryption import blind_index
from database.models import (
    CustomerProfile as CustomerORM,
    ReasonCode as ReasonCodeORM,
    RegisteredCustomerMaster,
    SwiftSanctionMaster,
    SystemLookupData as SystemLookupORM,
    TransactionRequest as TransactionORM,
    TransactionStatus,
)
from rag.retriever import RagRetriever
from rag.ver04_pipeline import search_required_documents_v4
from schemas.analysis import TransactionAnalysisInput
from schemas.customer import CustomerProfile
from schemas.reason_code import ReasonCode
from schemas.transaction import TransactionRequest
from services.designated_purpose_codes import all_purpose_code_entries
from services.fx_rate import convert_to_usd
from services.ocr._common import pdf_preview_data_url
from services.llm import get_llm_service
from services.runtime_status import mode_badges
from services.payment_procedure import evaluate_payment_procedure
from services.reason_code.mapper import ReasonCodeMapper
from services.reason_code.applicability import judge_required_documents
from services.reason_code.customer_scope import customer_scope_warning, stored_customer_scope
from services.reason_code.designation import judge_designation
from services.reason_code.document_record import documents_record, documents_summary
from services.swift.country_check import country_warnings
from services.swift.service import SwiftService
from services.system_lookup import get_system_lookup_service
from services.system_lookup.processed import ProcessedRemittances, processed_by_identification
from services.ocr import get_ocr_service
from services.ocr.base import OCRError, OCRExtractionResult
from utils.kst import format_kst
from utils.masking import mask_account_number, mask_identification_no
from utils.countries import countries as country_list, country_name, is_known_country
from utils.validation import is_valid_swift_bic_format, normalize_swift_bic

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
ALLOWED = {".pdf": {"application/pdf"}, ".jpg": {"image/jpeg"}, ".jpeg": {"image/jpeg"}, ".png": {"image/png"}}
# 브라우저·OS에 따라 파일 종류를 모르면 이 값으로 보낸다. 실제 형식은 아래
# _magic_ok()가 파일 앞부분으로 확인하므로 이 값도 받는다.
GENERIC_CONTENT_TYPES = {"application/octet-stream"}

class PurposeCodeMaster(Base):
    """관리자 화면에서 추가·수정 가능한 지정목적코드 서버 마스터."""
    __tablename__ = "purpose_code_master"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    major_name: Mapped[str] = mapped_column(String(100))
    middle_name: Mapped[str] = mapped_column(String(150))
    minor_seq: Mapped[str] = mapped_column(String(50))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

class AdminLoginPayload(BaseModel):
    password: str = Field(min_length=1, max_length=300)

class AdminLogPayload(BaseModel):
    customer_name: str = Field(min_length=1, max_length=200)
    # ISO 3자리로 강제하지 않는다 - /api/transactions/confirm이 "달러"/"USD $"
    # 같은 원문 통화를 그대로 저장할 수 있게 되면서, 그 값을 가진 로그를
    # 관리자가 조회·수정할 때도 막히면 안 된다(_validate_transaction 참고).
    currency: str = Field(min_length=1, max_length=20)
    amount: Decimal = Field(gt=0)
    recipient_name: str = Field(min_length=1, max_length=200)
    bank_name: str = Field(min_length=1, max_length=200)
    swift_bic: str = Field(min_length=8, max_length=11)
    reason_code: str | None = Field(default=None, max_length=20)
    required_documents_checked: dict[str, bool | dict[str, str]] = Field(default_factory=dict)

class AdminCustomerPayload(BaseModel):
    identification_no: str = Field(min_length=1, max_length=50)
    name_ko: str = Field(min_length=1, max_length=100)
    name_eng: str | None = Field(default=None, max_length=100)
    account_number: str = Field(min_length=1, max_length=20)
    customer_type: str = Field(pattern=r"^(INDIVIDUAL|CORPORATE)$")
    residence_status: str = Field(pattern=r"^(RESIDENT|NON_RESIDENT|FOREIGN_RESIDENT)$")
    credit_rating: int = Field(ge=1, le=10)
    annual_remittance_limit_usd: Decimal = Field(ge=0)
    annual_accumulated_usd: Decimal = Field(ge=0)
    designated_bank_status: str = Field(pattern=r"^(SELF|OTHER|NONE)$")
    designated_purpose: str | None = Field(default=None, max_length=20)
    is_delinquent_borrower: bool = False

class AdminReasonPayload(BaseModel):
    code: str = Field(pattern=r"^FX-\d{4}$")
    name: str = Field(min_length=1, max_length=200)
    category: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=5000)
    keywords: list[str] = Field(default_factory=list)
    required_documents: list[str] = Field(default_factory=list)
    regulation_tags: list[str] = Field(default_factory=list)
    customer_scope: str = Field(default="ALL", pattern=r"^(ALL|INDIVIDUAL|CORPORATE)$")
    is_active: bool = True

class AdminPurposePayload(BaseModel):
    code: str = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9_-]+$")
    major_name: str = Field(min_length=1, max_length=100)
    middle_name: str = Field(min_length=1, max_length=150)
    minor_seq: str = Field(min_length=1, max_length=50)
    is_active: bool = True

class ConfirmPayload(BaseModel):
    customer_profile: CustomerProfile
    transaction_request: TransactionRequest
    ocr_original: OCRExtractionResult | None = None

class AnalysisPayload(BaseModel):
    customer_profile: CustomerProfile
    transaction_request: TransactionRequest

class QueryPayload(BaseModel):
    query_text: str = Field(min_length=1, max_length=3000)

class ReasonConfirmPayload(BaseModel):
    code: str = Field(pattern=r"^FX-\d{4}$")
    # ③ 검색 후보에 없어 은행원이 직접 찾아 고른 사유코드인지(처리 로그에 "직접 선택"으로 표시).
    manual: bool = False

class DocumentsPayload(BaseModel):
    checked: dict[str, bool]
    # 은행원이 "해당 없음"으로 처리한 서류와 사유(서류 이름 → 사유). 받은 서류(checked=True)와 겹치면 안 된다.
    not_applicable: dict[str, str] = Field(default_factory=dict)

class RegulationPayload(BaseModel):
    reason_code: ReasonCode
    analysis: dict[str, Any] | None = None
    transaction_request: TransactionRequest | None = None
    # ②에서 확정한 고객유형. 사유코드의 적용 고객과 어긋나면 확인 문구를 돌려준다(41.133).
    customer_type: str | None = Field(default=None, max_length=20)

class ProcedurePayload(BaseModel):
    designated_bank_status: str = Field(pattern=r"^(SELF|OTHER|NONE)$")
    # 거래외국환은행 지정 대상(제10-11조제1항)인지와 그 근거·안내. ④ 법령 검색 응답의 designation을 그대로 넘긴다.
    designation_required: bool = False
    designation_basis: str | None = Field(default=None, max_length=500)
    designation_notice: str | None = Field(default=None, max_length=500)
    is_documented: bool
    # 은행원이 직접 입력한 USD 환산액. 있으면 자동 환산보다 우선한다.
    amount_usd: Decimal | None = None
    accumulated_usd: Decimal = Decimal("0")
    # 신청서의 송금 통화·금액 원문. USD가 아니면 한국은행 ECOS 환율로 환산한다.
    currency: str | None = Field(default=None, max_length=20)
    amount: Decimal | None = None
    # 비거주자·외국인거주자는 거주자 무증빙 예외(제4-3조) 대신 제4-4조를 적용한다.
    residence_status: str | None = Field(default=None, pattern=r"^(RESIDENT|NON_RESIDENT|FOREIGN_RESIDENT)$")
    # 같은 고객이 올해 이미 건당 5천불 이하 예외로 처리한 횟수(② 조회 결과). 안내 문구에 쓴다.
    prior_small_exception_count: int = Field(default=0, ge=0, le=1000)

class CompletePayload(BaseModel):
    # ④ 지급절차 판정 결과. 무증빙으로 처리하면 이번 송금액을 연간 누계에 더한다.
    cumulative_added_usd: Decimal | None = Field(default=None, ge=0)
    small_amount_exception: bool = False

@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    with get_session() as session:
        if not session.execute(select(PurposeCodeMaster.id).limit(1)).first():
            for entry in all_purpose_code_entries():
                session.add(PurposeCodeMaster(code=entry.code,major_name=entry.major_name,middle_name=entry.middle_name,minor_seq=entry.minor_seq,is_active=True))
    yield

# 자동 API 문서(/docs, /redoc, /openapi.json)는 관리자 API까지 전체 목록을 공개하므로
# 기본으로 끈다. 로컬에서 확인할 때만 ENABLE_API_DOCS=true로 켠다.
_docs_enabled=os.getenv("ENABLE_API_DOCS","").strip().lower() in {"1","true","yes"}
app = FastAPI(title="FIXAR API", version="1.0.0", lifespan=lifespan,
              docs_url="/docs" if _docs_enabled else None, redoc_url="/redoc" if _docs_enabled else None,
              openapi_url="/openapi.json" if _docs_enabled else None)
origins=[x.strip().rstrip("/") for x in os.getenv("FRONTEND_ORIGINS","http://localhost:5500,http://127.0.0.1:5500").split(",") if x.strip()]
app.add_middleware(CORSMiddleware,allow_origins=origins,allow_credentials=False,allow_methods=["GET","POST","PUT","OPTIONS"],allow_headers=["Content-Type","Authorization"])

@app.middleware("http")
async def disable_api_cache(request,call_next):
    response=await call_next(request)
    if request.url.path.startswith("/api/"):response.headers["Cache-Control"]="no-store"
    return response

def _admin_secret() -> bytes:
    password=os.getenv("ADMIN_PASSWORD","")
    if not password: raise HTTPException(503,"관리자 기능이 비활성화되어 있습니다. 서버에 ADMIN_PASSWORD를 설정하세요.")
    return hashlib.sha256((os.getenv("ADMIN_TOKEN_SECRET") or password).encode()).digest()

def _issue_admin_token() -> str:
    expires=int(time.time())+60*60
    body=base64.urlsafe_b64encode(str(expires).encode()).decode().rstrip("=")
    signature=hmac.new(_admin_secret(),body.encode(),hashlib.sha256).hexdigest()
    return f"{body}.{signature}"

def require_admin(authorization: str | None = Header(default=None)) -> None:
    if not authorization or not authorization.startswith("Bearer "): raise HTTPException(401,"최고 관리자 인증이 필요합니다.")
    token=authorization[7:]
    try:
        body,signature=token.split(".",1)
        expected=hmac.new(_admin_secret(),body.encode(),hashlib.sha256).hexdigest()
        padded=body+"="*(-len(body)%4)
        expires=int(base64.urlsafe_b64decode(padded).decode())
    except Exception as exc: raise HTTPException(401,"관리자 인증 정보가 올바르지 않습니다.") from exc
    if not hmac.compare_digest(signature,expected) or expires<int(time.time()): raise HTTPException(401,"관리자 인증이 만료되었거나 올바르지 않습니다.")

@app.post("/api/admin/login")
def admin_login(payload:AdminLoginPayload):
    configured=os.getenv("ADMIN_PASSWORD","")
    if not configured: raise HTTPException(503,"서버에 ADMIN_PASSWORD가 설정되지 않았습니다.")
    # compare_digest는 str이면 ASCII만 받으므로(한글 암호 입력 시 500) 바이트로 비교한다.
    if not hmac.compare_digest(payload.password.encode("utf-8"),configured.encode("utf-8")): raise HTTPException(401,"최고 관리자 암호가 올바르지 않습니다.")
    return {"token":_issue_admin_token(),"expires_in":3600}

@app.get("/")
def root(): return {"service":"FIXAR API","status":"ok"}

@app.get("/api/health")
def health(): return {"status":"ok"}

@app.get("/api/config")
def config():
    # 기능마다 지금 쓸 수 있는 순위와 대체 순위(API → 로컬 Ollama → Mock). Streamlit 사이드바와 같은 내용이다.
    return {"badges":[{"label":label,"value":value} for label,value in mode_badges()]}

@app.get("/api/countries")
def countries(): return country_list()

@app.get("/api/banks")
def banks(country: str = Query(min_length=2,max_length=2)):
    code=country.upper()
    with get_session() as session:
        rows=session.execute(select(SwiftSanctionMaster).where(SwiftSanctionMaster.country_code==code).order_by(SwiftSanctionMaster.bank_name)).scalars().all()
        return [{"bank_name":r.bank_name,"swift_code":r.swift_code,"is_sanctioned":r.is_sanctioned} for r in rows]

def _magic_ok(path: Path, suffix: str) -> bool:
    head=path.read_bytes()[:8]
    return (suffix==".pdf" and head.startswith(b"%PDF-")) or (suffix in {".jpg",".jpeg"} and head.startswith(b"\xff\xd8\xff")) or (suffix==".png" and head.startswith(b"\x89PNG\r\n\x1a\n"))

@app.post("/api/ocr")
def ocr(file: UploadFile = File(...)):
    suffix=Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED or (file.content_type and file.content_type not in ALLOWED[suffix]|GENERIC_CONTENT_TYPES):
        raise HTTPException(415,"PDF, JPG, PNG 신청서만 업로드할 수 있습니다.")
    upload_dir=Path(get_settings().data_dir)/"uploads";upload_dir.mkdir(parents=True,exist_ok=True)
    # Mock OCR의 파일명 키워드 시나리오는 보존하되 경로문자와 특수문자는 제거한다.
    safe_stem=re.sub(r"[^0-9A-Za-z가-힣_-]+","_",Path(file.filename or "application").stem)[:80] or "application"
    path=upload_dir/f"{uuid.uuid4().hex}_{safe_stem}{suffix}"
    size=0
    try:
        with path.open("wb") as out:
            while chunk:=file.file.read(1024*1024):
                size+=len(chunk)
                if size>MAX_UPLOAD_BYTES: raise HTTPException(413,"파일은 20MB 이하여야 합니다.")
                out.write(chunk)
        if not _magic_ok(path,suffix): raise HTTPException(415,"파일 내용과 확장자가 일치하지 않습니다.")
        result=get_ocr_service().extract(path)
        result.source_file_name=file.filename
        # PDF는 ② 원본 미리보기를 이미지로도 보낸다(브라우저 PDF 뷰어가 막혀도 보이도록). 거래 저장 요청에는 넣지 않는다.
        preview=pdf_preview_data_url(path) if suffix==".pdf" else None
        return {**jsonable_encoder(result),"preview_image":preview}
    except OCRError as exc: raise HTTPException(422,str(exc)) from exc
    finally:
        # 신청서에는 개인정보가 있어 OCR이 끝나면(성공·실패 모두) 서버에 남기지 않는다.
        path.unlink(missing_ok=True)

def _display(value: Any)->str:
    if value is None:return ""
    return str(value.value if hasattr(value,"value") else value)

def _corrections(original: OCRExtractionResult|None, customer: CustomerProfile, tx: TransactionRequest):
    if not original:return None
    pairs={"고객명(한글)":(original.customer_profile.name_ko,customer.name_ko),"고객명(영문)":(original.customer_profile.name_eng,customer.name_eng),"식별번호":(original.customer_profile.identification_no,customer.identification_no),"출금 계좌번호":(original.customer_profile.account_number,customer.account_number),"송금 목적/적요":(original.transaction_request.raw_transaction_purpose,tx.raw_transaction_purpose),"송금 통화":(original.transaction_request.remittance_currency,tx.remittance_currency),"송금 금액":(original.transaction_request.remittance_amount,tx.remittance_amount),"수취인명":(original.transaction_request.recipient_info.recipient_name,tx.recipient_info.recipient_name),"수취 국가":(original.transaction_request.recipient_info.recipient_country,tx.recipient_info.recipient_country),"수취은행명":(original.transaction_request.recipient_info.beneficiary_bank_name,tx.recipient_info.beneficiary_bank_name),"SWIFT BIC":(original.transaction_request.recipient_info.swift_bic,tx.recipient_info.swift_bic)}
    # OCR 원본이 비어 있던 필드는 담당자가 새로 입력해도 OCR 수정으로 보지 않는다.
    return {k:{"ocr":_display(a),"confirmed":_display(b)} for k,(a,b) in pairs.items() if _display(a).strip() and _display(a)!=_display(b)} or None

def _validate_transaction(tx: TransactionRequest):
    if tx.remittance_amount is not None and (not tx.remittance_amount.is_finite() or tx.remittance_amount<=0): raise HTTPException(422,"송금 금액은 0보다 큰 유한한 숫자여야 합니다.")
    # 통화는 ISO 3자리로 강제하지 않는다 - "달러"/"USD"/"$" 등 OCR·은행원이 입력한
    # 원문 그대로 받아 다음 단계(③ 거래 문맥 분석)의 LLM이 정규화하도록 설계되어
    # 있다(섹션 3). 여기서 형식을 막으면 그 설계와 어긋나 원문이 아예 저장/전달되지
    # 못한다.
    # 수취 국가는 ⑤에서 국가 단위 제재·수취은행 국가와 대조하므로 필수다.
    country=(tx.recipient_info.recipient_country or "").strip().upper()
    if not country: raise HTTPException(422,"수취 국가를 선택하세요.")
    if not is_known_country(country): raise HTTPException(422,"수취 국가는 ISO 2자리 국가 코드로 입력하세요.")
    tx.recipient_info.recipient_country=country
    bic=tx.recipient_info.swift_bic
    if bic and not is_valid_swift_bic_format(bic): raise HTTPException(422,"SWIFT BIC는 8자리 또는 11자리 형식이어야 합니다.")

@app.post("/api/transactions/confirm")
def confirm(payload: ConfirmPayload):
    c,t=payload.customer_profile,payload.transaction_request
    if not c.customer_type or not c.residence_status or not t.recipient_info.recipient_type: raise HTTPException(422,"고객유형, 거주자구분, 수취인 유형은 필수입니다.")
    _validate_transaction(t)
    lookup=get_system_lookup_service().get_customer_data(c.identification_no,c.account_number) if (c.identification_no or c.account_number) else None
    with get_session() as session:
        cr=CustomerORM(customer_type=c.customer_type,residence_status=c.residence_status,name_ko=c.name_ko,name_eng=c.name_eng,identification_no=c.identification_no,account_number=c.account_number);session.add(cr);session.flush()
        tr=TransactionORM(customer_id=cr.id,raw_transaction_purpose=t.raw_transaction_purpose,remittance_currency=(t.remittance_currency or "").upper() or None,remittance_amount=t.remittance_amount,recipient_type=t.recipient_info.recipient_type,recipient_name=t.recipient_info.recipient_name,recipient_country=(t.recipient_info.recipient_country or "").upper() or None,beneficiary_bank_name=t.recipient_info.beneficiary_bank_name,swift_bic=normalize_swift_bic(t.recipient_info.swift_bic),status=TransactionStatus.CONFIRMED,ocr_corrections=_corrections(payload.ocr_original,c,t));session.add(tr);session.flush()
        if lookup:
            session.add(SystemLookupORM(customer_id=cr.id,annual_accumulated_usd=lookup.annual_accumulated_usd,designated_bank_status=lookup.designated_bank_status,is_bank_designated=lookup.designated_bank_status!="NONE",designated_purpose=lookup.designated_purpose,is_delinquent_borrower=lookup.is_delinquent_borrower))
        return {"customer_id":cr.id,"transaction_id":tr.id,"system_lookup":jsonable_encoder(lookup) if lookup else {"annual_accumulated_usd":"0","designated_bank_status":"NONE","designated_purpose":None,"is_delinquent_borrower":False,"is_registered_customer":False,"credit_rating":None,"annual_remittance_limit_usd":None,"processed_cumulative_usd":"0","small_amount_exception_count":0}}

@app.post("/api/analysis")
def analyze(payload: AnalysisPayload):
    c,t=payload.customer_profile,payload.transaction_request;r=t.recipient_info
    if not t.raw_transaction_purpose: raise HTTPException(422,"송금 목적을 입력하세요.")
    data=TransactionAnalysisInput(raw_transaction_purpose=t.raw_transaction_purpose,remittance_currency=t.remittance_currency,remittance_amount=str(t.remittance_amount) if t.remittance_amount is not None else None,recipient_name=r.recipient_name,recipient_country=r.recipient_country,recipient_type=_display(r.recipient_type) or None,beneficiary_bank_name=r.beneficiary_bank_name,customer_type=_display(c.customer_type),residence_status=_display(c.residence_status))
    try:return get_llm_service().analyze_transaction(data)
    except Exception as exc: raise HTTPException(503,str(exc)) from exc

@app.post("/api/reason-codes/recommend")
def recommend(payload: QueryPayload): return ReasonCodeMapper().search(payload.query_text,top_k=5)

@app.put("/api/transactions/{transaction_id}/reason-code")
def confirm_reason(transaction_id:int,payload:ReasonConfirmPayload):
    with get_session() as session:
        tx=session.get(TransactionORM,transaction_id);rc=session.execute(select(ReasonCodeORM).where(ReasonCodeORM.code==payload.code,ReasonCodeORM.is_active.is_(True))).scalar_one_or_none()
        if not tx or not rc: raise HTTPException(404,"거래 또는 사유코드를 찾지 못했습니다.")
        tx.confirmed_reason_code=rc.code;tx.reason_code_manual=payload.manual;tx.status=TransactionStatus.ANALYZED
    return {"ok":True}

@app.post("/api/regulations/search")
def regulations(payload:RegulationPayload):
    rc=payload.reason_code
    analysis=payload.analysis or {}
    tx=payload.transaction_request
    retriever=RagRetriever()
    # ver04(rag/ver04_pipeline.py): 기존 계층형 검색을 1차 후보로 쓰고, 거래 목적·주체·대상·행위·
    # 법적 절차로 조문을 다시 고른 뒤 거래별 서류와 공통 지급증빙을 따로 추출해 합친다.
    # Streamlit(frontend/regulation.py)과 같은 함수를 쓴다.
    result=search_required_documents_v4(
        retriever,rc,
        normalized_purpose=analysis.get("normalized_purpose") or "",
        raw_purpose=(tx.raw_transaction_purpose if tx else "") or "",
        transaction_action=analysis.get("transaction_action") or "",
        top_k=5,
    )
    # 1순위 핵심 조문과 필요서류를 뽑은 조문만 보여 준다(재선별 상위 후보를 빈 칸 채우듯 보여 주지 않음).
    matches=result.evidence_matches
    # 원문에서 찾은 서류 후보가 이 거래에 해당하는지 LLM이 후보 안에서만 판단한다(services/reason_code/applicability.py).
    required=judge_required_documents(result.required_documents,reason_code=rc,regulation_matches=matches,analysis=analysis,article_lookup=retriever.article_text)
    # 거래외국환은행 지정 대상일 수 있는지(근거 조문이 제10-11조제1항 어느 호의 조문인지) 원문 참조 관계로 찾는다.
    designation=judge_designation(regulation_matches=matches,article_lookup=retriever.article_text)
    # 사유코드의 적용 고객(마스터 값)과 고객유형이 어긋나면 확인 문구를 붙인다. 막지 않는다.
    scope_warning=customer_scope_warning(code=rc.code,name=rc.name,scope=stored_customer_scope(rc.code),customer_type=payload.customer_type)
    return {"matches":matches,"required_documents":required,"embedding_backend":retriever.embedding_backend,"designation":designation.as_dict(),"customer_scope_warning":scope_warning}

@app.post("/api/payment-procedure")
def procedure(payload:ProcedurePayload):
    for value,label in ((payload.amount_usd,"USD 환산액"),(payload.amount,"송금액"),(payload.accumulated_usd,"누계액")):
        if value is not None and (not value.is_finite() or value<0): raise HTTPException(422,f"{label}이 올바르지 않습니다.")
    amount_usd=payload.amount_usd
    if amount_usd is not None:
        conversion={"source":"manual","amount_usd":str(amount_usd)}
    else:
        converted,error=convert_to_usd(payload.currency,payload.amount)
        if converted:
            amount_usd=converted.amount_usd
            conversion={"source":converted.source,"currency":converted.currency,"amount":str(converted.amount),"amount_usd":str(converted.amount_usd),
                        "rate_to_usd":str(converted.rate_to_usd),"krw_per_unit":str(converted.krw_per_unit) if converted.krw_per_unit is not None else None,
                        "krw_per_usd":str(converted.krw_per_usd) if converted.krw_per_usd is not None else None,
                        "rate_date":converted.rate_date.isoformat() if converted.rate_date else None}
        else:
            conversion={"source":None,"error":error}
    result=evaluate_payment_procedure(designated_bank_status=payload.designated_bank_status,designation_required=payload.designation_required,
                                      designation_basis=payload.designation_basis,designation_notice=payload.designation_notice,
                                      is_documented=payload.is_documented,amount_usd=amount_usd,accumulated_usd=payload.accumulated_usd,
                                      residence_status=payload.residence_status,prior_small_exception_count=payload.prior_small_exception_count)
    return {**jsonable_encoder(result),"usd_conversion":conversion}

@app.put("/api/transactions/{transaction_id}/documents")
def documents(transaction_id:int,payload:DocumentsPayload):
    with get_session() as session:
        tx=session.get(TransactionORM,transaction_id)
        if not tx: raise HTTPException(404,"거래를 찾지 못했습니다.")
        tx.required_documents_checked=documents_record(payload.checked,payload.not_applicable);tx.status=TransactionStatus.DOCS_CHECKED
    return {"ok":True}

@app.get("/api/swift/{code}")
def swift(code:str,country:str|None=Query(default=None,max_length=2)):
    normalized=normalize_swift_bic(code)
    if not is_valid_swift_bic_format(normalized): raise HTTPException(422,"SWIFT BIC 형식을 확인하세요.")
    result=SwiftService().lookup(normalized or "")
    body=jsonable_encoder(result);body["found"]=not hasattr(result,"found") or result.found
    # 수취 국가가 국가 단위 제재 대상이거나 수취은행 국가와 다르면 확인 항목으로 알려 준다.
    body["country_warnings"]=country_warnings(country,result.country_code) if body["found"] else []
    if body["found"]:body["country_name"]=country_name(result.country_code)
    return body

@app.post("/api/transactions/{transaction_id}/complete")
def complete(transaction_id:int,payload:CompletePayload|None=None):
    payload=payload or CompletePayload()
    if payload.cumulative_added_usd is not None and not payload.cumulative_added_usd.is_finite(): raise HTTPException(422,"누계 반영액이 올바르지 않습니다.")
    with get_session() as session:
        tx=session.get(TransactionORM,transaction_id)
        if not tx: raise HTTPException(404,"거래를 찾지 못했습니다.")
        # 무증빙으로 처리한 송금액은 같은 고객의 다음 조회에서 연간 누계에 더해진다(services/system_lookup/processed.py).
        tx.status=TransactionStatus.COMPLETED;tx.cumulative_usd=payload.cumulative_added_usd;tx.small_amount_exception=payload.small_amount_exception
    return {"ok":True}

# 인증 없이 열리는 처리 로그에서는 고객 데이터 화면(/api/customers)과 같이
# 식별번호·계좌번호를 가린다. 원문은 관리자 API(/api/admin/logs)에서만 보인다.
_MASKED_CORRECTION_FIELDS={"식별번호":mask_identification_no,"출금 계좌번호":mask_account_number}

def _masked_correction(value:dict,mask)->dict:
    ocr,confirmed=mask(value.get("ocr")),mask(value.get("confirmed"))
    # 가린 부분만 달라 두 값이 같아 보이면 수정 내역이 사라져 보이지 않게 표시한다.
    if ocr==confirmed:confirmed+=" (가려진 자리 수정)"
    return {"ocr":ocr,"confirmed":confirmed}

def _public_corrections(corrections:dict|None):
    if not corrections:return corrections
    return {k:(_masked_correction(v,_MASKED_CORRECTION_FIELDS[k]) if k in _MASKED_CORRECTION_FIELDS and isinstance(v,dict) else v) for k,v in corrections.items()}

@app.get("/api/logs")
def logs(q:str=""):
    term=q.strip().lower()
    with get_session() as session:
        rows=session.execute(select(TransactionORM).where(TransactionORM.status==TransactionStatus.COMPLETED).order_by(TransactionORM.updated_at.desc())).scalars().all();out=[]
        for t in rows:
            c=t.customer;docs=t.required_documents_checked or {};item={"id":t.id,"completed_at":format_kst(t.updated_at),"customer_name":c.name_ko or c.name_eng or "-","currency":t.remittance_currency or "-","amount":str(t.remittance_amount or ""),"recipient_name":t.recipient_name or "-","bank_name":t.beneficiary_bank_name or "-","swift_bic":t.swift_bic or "-","reason_code":t.confirmed_reason_code,"reason_code_manual":bool(t.reason_code_manual),"documents_summary":documents_summary(docs),"has_ocr_corrections":bool(t.ocr_corrections),"ocr_corrections":_public_corrections(t.ocr_corrections),"cumulative_usd":str(t.cumulative_usd) if t.cumulative_usd is not None else None}
            if not term or term in " ".join(str(v).lower() for v in item.values()):out.append(item)
        return out

@app.get("/api/customers")
def customers(q:str="",customer_type:str=""):
    with get_session() as session:
        stmt=select(RegisteredCustomerMaster)
        if customer_type:stmt=stmt.where(RegisteredCustomerMaster.customer_type==customer_type)
        # 이름·식별번호는 암호화돼 있어 SQL로 검색·정렬하지 못한다. 읽어서 복호화한 뒤 거른다.
        term=q.strip().lower();rows=sorted(session.execute(stmt).scalars().all(),key=lambda r:r.name_ko or "")
        if term:rows=[r for r in rows if any(term in (v or "").lower() for v in (r.name_ko,r.name_eng,r.identification_no))]
        # 누계는 고객 마스터 값에 당행에서 올해 처리 완료한 무증빙 송금을 더해 보여준다(② 조회와 같은 기준).
        processed=processed_by_identification();zero=ProcessedRemittances()
        return [{"id":r.id,"identification_no":mask_identification_no(r.identification_no),"name_ko":r.name_ko,"name_eng":r.name_eng,"account_number":mask_account_number(r.account_number),"customer_type":_display(r.customer_type),"residence_status":_display(r.residence_status),"credit_rating":r.credit_rating,"annual_remittance_limit_usd":str(r.annual_remittance_limit_usd),"annual_accumulated_usd":str(r.annual_accumulated_usd+processed.get((r.identification_no or "").strip(),zero).cumulative_usd),"processed_cumulative_usd":str(processed.get((r.identification_no or "").strip(),zero).cumulative_usd),"designated_bank_status":r.designated_bank_status,"designated_purpose":r.designated_purpose,"is_delinquent_borrower":r.is_delinquent_borrower} for r in rows]

@app.get("/api/reason-codes")
def reason_codes(q:str=""):
    with get_session() as session:
        rows=session.execute(select(ReasonCodeORM).where(ReasonCodeORM.is_active.is_(True)).order_by(ReasonCodeORM.code)).scalars().all();term=q.lower().strip();return [{"id":r.id,**jsonable_encoder(ReasonCode(code=r.code,name=r.name,category=r.category,description=r.description,keywords=r.keywords,required_documents=r.required_documents,regulation_tags=r.regulation_tags,customer_scope=r.customer_scope or "ALL",is_active=r.is_active))} for r in rows if not term or term in f"{r.code} {r.name} {r.category} {r.description} {' '.join(r.keywords)}".lower()]

@app.get("/api/purpose-codes")
def purpose_codes(q:str=""):
    term=q.lower().strip()
    with get_session() as session:
        rows=session.execute(select(PurposeCodeMaster).where(PurposeCodeMaster.is_active.is_(True)).order_by(PurposeCodeMaster.code)).scalars().all()
        return [{"id":r.id,"code":r.code,"major_name":r.major_name,"middle_name":r.middle_name,"minor_seq":r.minor_seq,"is_active":r.is_active} for r in rows if not term or term in f"{r.code} {r.major_name} {r.middle_name} {r.minor_seq}".lower()]

def _admin_log_row(t:TransactionORM):
    c=t.customer;docs=t.required_documents_checked or {}
    return {"id":t.id,"customer_name":c.name_ko or c.name_eng or "","currency":t.remittance_currency or "","amount":str(t.remittance_amount or ""),"recipient_name":t.recipient_name or "","bank_name":t.beneficiary_bank_name or "","swift_bic":t.swift_bic or "","reason_code":t.confirmed_reason_code,"required_documents_checked":docs,"ocr_corrections":t.ocr_corrections or {}}

@app.get("/api/admin/logs",dependencies=[Depends(require_admin)])
def admin_logs():
    with get_session() as session:
        rows=session.execute(select(TransactionORM).where(TransactionORM.status==TransactionStatus.COMPLETED).order_by(TransactionORM.updated_at.desc())).scalars().all()
        return [_admin_log_row(x) for x in rows]

@app.post("/api/admin/logs",dependencies=[Depends(require_admin)])
def admin_log_create(payload:AdminLogPayload):
    bic=normalize_swift_bic(payload.swift_bic)
    if not is_valid_swift_bic_format(bic): raise HTTPException(422,"SWIFT BIC 형식을 확인하세요.")
    with get_session() as session:
        customer=CustomerORM(customer_type="INDIVIDUAL",residence_status="RESIDENT",name_ko=payload.customer_name)
        session.add(customer);session.flush()
        row=TransactionORM(customer_id=customer.id,remittance_currency=payload.currency,remittance_amount=payload.amount,recipient_type="INDIVIDUAL",recipient_name=payload.recipient_name,beneficiary_bank_name=payload.bank_name,swift_bic=bic,confirmed_reason_code=payload.reason_code,required_documents_checked=payload.required_documents_checked,status=TransactionStatus.COMPLETED)
        session.add(row);session.flush();return {"id":row.id}

@app.put("/api/admin/logs/{item_id}",dependencies=[Depends(require_admin)])
def admin_log_update(item_id:int,payload:AdminLogPayload):
    bic=normalize_swift_bic(payload.swift_bic)
    if not is_valid_swift_bic_format(bic): raise HTTPException(422,"SWIFT BIC 형식을 확인하세요.")
    with get_session() as session:
        row=session.get(TransactionORM,item_id)
        if not row: raise HTTPException(404,"처리로그를 찾지 못했습니다.")
        row.customer.name_ko=payload.customer_name;row.remittance_currency=payload.currency;row.remittance_amount=payload.amount;row.recipient_name=payload.recipient_name;row.beneficiary_bank_name=payload.bank_name;row.swift_bic=bic;row.confirmed_reason_code=payload.reason_code;row.required_documents_checked=payload.required_documents_checked
    return {"ok":True}

def _admin_customer_row(r:RegisteredCustomerMaster):
    return {"id":r.id,"identification_no":r.identification_no,"name_ko":r.name_ko,"name_eng":r.name_eng,"account_number":r.account_number,"customer_type":_display(r.customer_type),"residence_status":_display(r.residence_status),"credit_rating":r.credit_rating,"annual_remittance_limit_usd":str(r.annual_remittance_limit_usd),"annual_accumulated_usd":str(r.annual_accumulated_usd),"designated_bank_status":r.designated_bank_status,"designated_purpose":r.designated_purpose,"is_delinquent_borrower":r.is_delinquent_borrower}

@app.get("/api/admin/customers",dependencies=[Depends(require_admin)])
def admin_customers():
    with get_session() as session:return [_admin_customer_row(x) for x in sorted(session.execute(select(RegisteredCustomerMaster)).scalars().all(),key=lambda r:r.name_ko or "")]

def _set_customer(row:RegisteredCustomerMaster,p:AdminCustomerPayload):
    for key,value in p.model_dump().items():setattr(row,key,value)
    row.is_bank_designated=p.designated_bank_status!="NONE"

@app.post("/api/admin/customers",dependencies=[Depends(require_admin)])
def admin_customer_create(payload:AdminCustomerPayload):
    with get_session() as session:
        if session.execute(select(RegisteredCustomerMaster).where(RegisteredCustomerMaster.identification_no_hash==blind_index(payload.identification_no))).scalar_one_or_none():raise HTTPException(409,"이미 등록된 식별번호입니다.")
        row=RegisteredCustomerMaster(registered_since=date.today());_set_customer(row,payload);session.add(row);session.flush();return {"id":row.id}

@app.put("/api/admin/customers/{item_id}",dependencies=[Depends(require_admin)])
def admin_customer_update(item_id:int,payload:AdminCustomerPayload):
    with get_session() as session:
        row=session.get(RegisteredCustomerMaster,item_id)
        if not row:raise HTTPException(404,"고객을 찾지 못했습니다.")
        duplicate=session.execute(select(RegisteredCustomerMaster).where(RegisteredCustomerMaster.identification_no_hash==blind_index(payload.identification_no),RegisteredCustomerMaster.id!=item_id)).scalar_one_or_none()
        if duplicate:raise HTTPException(409,"이미 등록된 식별번호입니다.")
        _set_customer(row,payload)
    return {"ok":True}

def _admin_reason_row(r:ReasonCodeORM):
    return {"id":r.id,"code":r.code,"name":r.name,"category":r.category,"description":r.description,"keywords":r.keywords or [],"required_documents":r.required_documents or [],"regulation_tags":r.regulation_tags or [],"customer_scope":r.customer_scope or "ALL","is_active":r.is_active}

@app.get("/api/admin/reason-codes",dependencies=[Depends(require_admin)])
def admin_reasons():
    with get_session() as session:return [_admin_reason_row(x) for x in session.execute(select(ReasonCodeORM).order_by(ReasonCodeORM.code)).scalars().all()]

def _set_reason(row:ReasonCodeORM,p:AdminReasonPayload):
    for key,value in p.model_dump().items():setattr(row,key,value)

@app.post("/api/admin/reason-codes",dependencies=[Depends(require_admin)])
def admin_reason_create(payload:AdminReasonPayload):
    with get_session() as session:
        if session.execute(select(ReasonCodeORM).where(ReasonCodeORM.code==payload.code)).scalar_one_or_none():raise HTTPException(409,"이미 등록된 사유코드입니다.")
        row=ReasonCodeORM();_set_reason(row,payload);session.add(row);session.flush();return {"id":row.id}

@app.put("/api/admin/reason-codes/{item_id}",dependencies=[Depends(require_admin)])
def admin_reason_update(item_id:int,payload:AdminReasonPayload):
    with get_session() as session:
        row=session.get(ReasonCodeORM,item_id)
        if not row:raise HTTPException(404,"사유코드를 찾지 못했습니다.")
        duplicate=session.execute(select(ReasonCodeORM).where(ReasonCodeORM.code==payload.code,ReasonCodeORM.id!=item_id)).scalar_one_or_none()
        if duplicate:raise HTTPException(409,"이미 등록된 사유코드입니다.")
        _set_reason(row,payload)
    return {"ok":True}

def _admin_purpose_row(r:PurposeCodeMaster):return {"id":r.id,"code":r.code,"major_name":r.major_name,"middle_name":r.middle_name,"minor_seq":r.minor_seq,"is_active":r.is_active}

@app.get("/api/admin/purpose-codes",dependencies=[Depends(require_admin)])
def admin_purposes():
    with get_session() as session:return [_admin_purpose_row(x) for x in session.execute(select(PurposeCodeMaster).order_by(PurposeCodeMaster.code)).scalars().all()]

def _set_purpose(row:PurposeCodeMaster,p:AdminPurposePayload):
    for key,value in p.model_dump().items():setattr(row,key,value)

@app.post("/api/admin/purpose-codes",dependencies=[Depends(require_admin)])
def admin_purpose_create(payload:AdminPurposePayload):
    with get_session() as session:
        if session.execute(select(PurposeCodeMaster).where(PurposeCodeMaster.code==payload.code)).scalar_one_or_none():raise HTTPException(409,"이미 등록된 지정목적코드입니다.")
        row=PurposeCodeMaster();_set_purpose(row,payload);session.add(row);session.flush();return {"id":row.id}

@app.put("/api/admin/purpose-codes/{item_id}",dependencies=[Depends(require_admin)])
def admin_purpose_update(item_id:int,payload:AdminPurposePayload):
    with get_session() as session:
        row=session.get(PurposeCodeMaster,item_id)
        if not row:raise HTTPException(404,"지정목적코드를 찾지 못했습니다.")
        duplicate=session.execute(select(PurposeCodeMaster).where(PurposeCodeMaster.code==payload.code,PurposeCodeMaster.id!=item_id)).scalar_one_or_none()
        if duplicate:raise HTTPException(409,"이미 등록된 지정목적코드입니다.")
        _set_purpose(row,payload)
    return {"ok":True}
