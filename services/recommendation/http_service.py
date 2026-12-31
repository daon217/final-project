"""Authenticated, bounded HTTP adapter for the team's recommendation pipeline."""
import logging
import os
import secrets
from contextlib import asynccontextmanager
from urllib.parse import urlsplit, urlunsplit
try:
    import psycopg
    PG_ERRORS = (psycopg.Error,)
except ImportError:  # pragma: no cover - per-project unit CI runs without psycopg
    psycopg = None
    PG_ERRORS = ()
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal
from .adapters.postgres import PgCatalog, PgVectorIndex
from . import embedding_config as config
from .contracts import UserProfile, ContractError
from .pipeline import Recommender
from .rankers import make_ranker
from .allergens import ALLERGENS,normalize_code,page_warnings

log = logging.getLogger(__name__)


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid')
    query: str = Field(min_length=1, max_length=1000)
    selected_domain: Literal['product','food']
    ingredients: list[str] = Field(default_factory=list,max_length=100)
    allergens_declared: list[str] = Field(default_factory=list,max_length=32)
    profile: dict = Field(default_factory=lambda: {'user_id':'worker'})
    ai_fallback: bool = False


def allergy_exclusions(excluded):
    """같은 품목 후보 중 알레르기로 빠진 개수. 화면이 '비슷한 상품 없음'과 '알레르기로 다 빠짐'을 구분하게 한다."""
    allergen=sum(1 for v in excluded if v.detected or any(r.startswith('피하는 성분') for r in v.reasons))
    unknown=sum(1 for v in excluded if not v.detected and any(r.startswith('성분 정보 없음') for r in v.reasons))
    return {'allergen':allergen,'unknown_ingredients':unknown}


def authorize(authorization):
    token=os.getenv('WORKSPACE_TOKEN','')
    if len(token)<32 or not secrets.compare_digest(authorization.encode(), ('Bearer '+token).encode()):
        raise HTTPException(401,'SERVICE_AUTH_REQUIRED')


class CatalogContext(BaseModel):
    model_config = ConfigDict(extra='forbid')
    page_url: str = Field(min_length=1, max_length=4096)
    selected_domain: Literal['product', 'food'] | None = None


@asynccontextmanager
async def lifespan(app):
    # Load weights once, before accepting traffic. Never substitute hash on model errors.
    config.embedder()
    yield


app=FastAPI(title='꿀픽 추천 연결', lifespan=lifespan)

@app.get('/health')
def health():
    try:
        with config.connect() as conn:
            for kind in ('product', 'food'):
                config.validate(conn, kind)
        config.embedder()
    except PG_ERRORS + (ValueError, KeyError, OSError) as error:
        raise HTTPException(503, 'EMBEDDING_DEPENDENCY_UNAVAILABLE') from error
    return {'status':'ok','service':'recommendation','implementation':'team-pipeline',
            'business_ready':os.getenv('RECO_EMBEDDER','st') != 'hash',
            'store':'pg','embedder':os.getenv('RECO_EMBEDDER','st'),
            'ranker':os.getenv('RECO_RANKER','code')}

@app.post('/internal/dev/probe')
def probe(body:dict,authorization:str=Header(default='')):
    authorize(authorization)
    return body|health()


def _normalized_url_candidates(raw_url: str) -> tuple[list[str], str, str]:
    """Return index-friendly normalized URL candidates (http/https, lowercase host, no #fragment)
    plus (host, path_and_query) for case-insensitive host fallback."""
    stripped = raw_url.strip()
    u = urlsplit(stripped)
    base_no_frag = urlunsplit((u.scheme, u.netloc, u.path, u.query, ''))
    host = (u.hostname or '').lower()
    if not host:
        return [stripped, base_no_frag], '', ''
    try:
        port = u.port
    except ValueError:
        port = None
    netloc_default = f'{host}:{port}' if port and port not in (80, 443) else host
    path_variants = [u.path] if u.path else ['', '/']
    if u.path and u.path != '/' and u.path.endswith('/'):
        path_variants = [u.path, u.path.rstrip('/')]
    candidates = []
    for candidate in (
        stripped,
        base_no_frag,
        *[
            urlunsplit((scheme, netloc, p, u.query, ''))
            for scheme in ('https', 'http')
            for netloc in ({netloc_default, f'{host}:{port}'} if port else {netloc_default})
            for p in path_variants
        ],
    ):
        if candidate and candidate not in candidates:
            candidates.append(candidate)
    suffix = f'{u.path}?{u.query}' if u.query else u.path
    return candidates, host, suffix


def _suffix_variants(suffix: str) -> list[str]:
    """Path/query forms treated as the same page: empty path == '/', optional trailing slash."""
    path, sep, query = suffix.partition('?')
    paths = {path or '/', '' if path in ('', '/') else path}
    if path not in ('', '/'):
        paths.add(path.rstrip('/') if path.endswith('/') else path)
    return sorted({p + sep + query for p in paths})


@app.post('/internal/catalog-context')
def catalog_context(body:CatalogContext,authorization:str=Header(default='')):
    authorize(authorization)
    candidates, host, suffix = _normalized_url_candidates(body.page_url)
    try:
        with config.connect() as conn:
            row=conn.execute('''SELECT i.name,o.kind,f.ingredients,f.ingredients_raw,f.allergens_declared,o.offer_id::text
                FROM app.offers o
                JOIN app.catalog_items i USING(item_id)
                LEFT JOIN app.foods f USING(item_id)
                WHERE o.current_url = ANY(%s) AND (%s::text IS NULL OR o.kind=%s)
                ORDER BY (o.current_url=%s) DESC,(o.availability='available') DESC,o.offer_id LIMIT 1''',
                (candidates,body.selected_domain,body.selected_domain,body.page_url)).fetchone()
            if not row and host:
                # Host-case fallback. The host expression matches the offers_url_host index (0010)
                # and the exact path/query comparison runs in SQL, so a busy host cannot push the
                # matching offer past an arbitrary row limit.
                row=conn.execute('''SELECT i.name,o.kind,f.ingredients,f.ingredients_raw,f.allergens_declared,o.offer_id::text
                    FROM app.offers o
                    JOIN app.catalog_items i USING(item_id)
                    LEFT JOIN app.foods f USING(item_id)
                    WHERE lower(substring(o.current_url from '^[a-zA-Z]+://([^/:?#]+)')) = %s
                      AND coalesce(substring(o.current_url from '^[a-zA-Z]+://[^/?#]+([^#]*)'), '') = ANY(%s)
                      AND (%s::text IS NULL OR o.kind=%s)
                    ORDER BY (o.availability='available') DESC,o.offer_id LIMIT 1''',
                    (host,_suffix_variants(suffix),body.selected_domain,body.selected_domain)).fetchone()
        if not row:
            return {'match':None}
        from .allergens import split_ingredients
        ing=[str(x) for x in (row[2] or []) if str(x).strip()] or split_ingredients(row[3])
        match={'name':row[0],'kind':row[1],'offer_id':row[5]}
        if ing:
            match['ingredients']=ing
        declared=[str(x) for x in (row[4] or []) if str(x).strip()]
        if declared:
            # Structured seller-declared codes travel separately; they are never mixed into OCR text (#59).
            match['allergens_declared']=declared[:32]
        return {'match':match}
    except PG_ERRORS + (KeyError, OSError) as error:
        raise HTTPException(503,'CATALOG_UNAVAILABLE') from error

@app.post('/internal/process')
def process(body:Input,authorization:str=Header(default='')):
    authorize(authorization)
    try:
        raw=dict(body.profile)
        requested=raw.get('allergens',[])
        if not isinstance(requested, (list, tuple)):
            raise ValueError('allergens must be a list')
        normalized=[normalize_code(a) or a for a in requested]
        unsupported=[a for a in normalized if a not in ALLERGENS]
        # 일반 상품으로 분류돼도 알레르기 목록을 비우지 않는다: 식품이 잘못 분류되면 경고가 사라졌다.
        raw['allergens']=[a for a in normalized if a in ALLERGENS]
        if unsupported:  # 응답에 담을 필드가 없어(03_형식.md 의 unsupported) 개수만 남긴다. 코드 값은 건강 정보라 적지 않는다.
            log.warning('미지원 알레르기 코드 %d개는 판정하지 못함', len(unsupported))
        food=body.selected_domain=='food'
        if not food:raw['avoid_ingredients']=[]
        profile=UserProfile.from_dict(raw)
        # 이 응답은 아직 evidence 로 'contains'만 보낸다(다른 값은 응답 변경 승인 뒤). 혼입 문구를 빼면 안전해 보여 같은 경고로 보낸다.
        found=page_warnings(body.query,body.ingredients,body.allergens_declared,raw['allergens'],food=food)
        warnings=[{'type':'allergy','allergen':a,'evidence':'contains',
            'message':f"판매처 알레르기 표시에 {ALLERGENS[a][0]}이(가) 포함되어 있습니다. 상품 표시를 직접 확인해 주세요."}
            for a in found if found[a]=='declared']
        warnings+=[{'type':'allergy','allergen':a,'evidence':'contains',
            'message':f"상품명 또는 성분 표시에서 {ALLERGENS[a][0]} 관련 표현이 감지되었습니다. 상품 표시를 직접 확인해 주세요."}
            for a in found if found[a]=='text']
        # Internal code 'soy' is the clients' 'soybean'; answer in the code the client sent so its label lookup works.
        for w in warnings:
            if w['allergen']=='soy':w['allergen']='soybean'
    except (ValueError,TypeError,KeyError,ContractError) as error:
        raise HTTPException(422,'INVALID_RECOMMENDATION_INPUT') from error
    try:
        with config.connect() as conn:
            try:
                model_id=config.validate(conn,body.selected_domain)
            except ValueError as error:
                raise HTTPException(503,'EMBEDDING_CONTRACT_UNAVAILABLE') from error
            catalog=PgCatalog(conn,body.selected_domain)
            embedder=config.embedder()
            # 비우면 infra/workspace/.env.example에 적힌 기본값. 0을 직접 넣어야 끈다.
            min_score=float(os.getenv('RECO_MIN_SCORE') or '0.5')
            margin=float(os.getenv('RECO_SCORE_MARGIN') or '0.25')
            ranker_kind=os.getenv('RECO_RANKER','code')
            engine=Recommender(catalog,PgVectorIndex(conn,model_id),
                              embedder,make_ranker(ranker_kind))
            result=engine.recommend(profile,body.query,top_k=8,min_score=min_score,score_margin=margin,
                                    domain=body.selected_domain)  # 프리미엄 5개 + 중고·품절로 빠지는 여유
            # DB에 관련 상품이 전혀 없어 추천 결과가 0건이고, 사용자가 '추천 상품 없을 시 AI 추천(ai_fallback)'을 켠 경우에만
            # 실시간 쇼핑몰 검색으로 상품을 찾아 적재한 뒤 같은 코드 랭커로 다시 추천한다.
            # 알레르기·기피 성분이 있는 사용자의 식품은 건너뛴다: 실시간 검색 상품은 성분을 모르므로 어차피 모두 제외된다.
            allergic_food=body.selected_domain=='food' and bool(profile.allergens or profile.avoid_ingredients)
            if not result.picks and body.ai_fallback and not allergic_food:
                from .live_fallback import discover_and_ingest
                ingested=discover_and_ingest(body.selected_domain,body.query,profile.include_used,
                                             catalog,PgVectorIndex(conn,model_id),embedder)
                if ingested:
                    fb_engine=Recommender(catalog,PgVectorIndex(conn,model_id),
                                          embedder,make_ranker(ranker_kind))
                    result=fb_engine.recommend(profile,body.query,top_k=8,min_score=min_score,score_margin=margin,
                                               domain=body.selected_domain)
            ids=catalog.offer_ids([p.product_id for p in result.picks])
        return {'offer_ids':[ids[p.product_id] for p in result.picks if p.product_id in ids],
                'reasons':{ids[p.product_id]:p.reason for p in result.picks if p.product_id in ids},
                'ranker':result.ranker,'selected_domain':body.selected_domain,'warnings':warnings,
                'exclusions':allergy_exclusions(result.excluded)}
    except HTTPException:
        raise
    except PG_ERRORS + (KeyError, OSError) as error:
        raise HTTPException(503,'RECOMMENDATION_DEPENDENCY_UNAVAILABLE') from error
    except (ValueError,ContractError) as error:
        raise HTTPException(422,'INVALID_RECOMMENDATION_INPUT') from error
