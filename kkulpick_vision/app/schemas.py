"""
[schemas.py]
FastAPI 요청/응답 검증 및 최종 반환 JSON 규격을 정의하는 Pydantic DTO 모듈입니다.
Base64 문자열과 Multipart UploadFile 양쪽 모두 유연하게 수용할 수 있도록 설계되었습니다.
"""

from typing import List, Literal, Optional, Union
from pydantic import BaseModel, Field

PriceValue = Union[int, float]


# ==============================================================================
# 1. 공통 Enum/Literal 타입 정의
# ==============================================================================
SessionStatusType = Literal["processing", "success", "analysis_unavailable"]


# ==============================================================================
# 2. 요청(Request) DTO
# ==============================================================================
class VisionInitRequest(BaseModel):
    """
    [Phase 1] POST /api/v1/vision/init JSON 요청 바디 스키마
    (Multipart/form-data 요청도 main.py에서 동일 필드로 지원합니다)
    """
    session_id: str = Field(..., description="프론트엔드 스트리밍 세션 고유 식별자")
    product_name: Optional[str] = Field(None, description="HTML 크롤러가 수집한 상품명 (미수신 시 Vision Fallback 동작)")
    price: Optional[PriceValue] = Field(None, description="상품 가격 (KRW 정수 또는 USD 등 소수점 허용)")
    currency: Optional[str] = Field(None, description="통화 코드 (KRW | USD | EUR | GBP | JPY)")
    first_frame_image: Optional[str] = Field(
        None,
        description="0초 차 최상단 화면 Base64 인코딩 이미지 (Fallback 스캔용)"
    )


class VisionFrameRequest(BaseModel):
    """
    [Phase 2] POST /api/v1/vision/frame JSON 요청 바디 스키마
    스크롤 중 1초 간격으로 캡처된 프레임을 비동기 수신합니다.
    """
    session_id: str = Field(..., description="세션 고유 식별자")
    frame_index: int = Field(..., ge=0, description="프레임 순번 (0부터 시작)")
    is_last_frame: bool = Field(False, description="사용자 스크롤 종료/이탈(EOF) 여부")
    image: Optional[str] = Field(None, description="캡처된 프레임 Base64 문자열")


# ==============================================================================
# 3. 비동기 접수 응답(202 Accepted) DTO
# ==============================================================================
class AsyncDispatchResponse(BaseModel):
    """비동기 큐 적재 직후 프론트엔드에 즉시 반환하는 Non-blocking 응답"""
    session_id: str
    status: str = "processing"
    queued_task_id: Optional[str] = None
    message: str


# ==============================================================================
# 4. 최종 결과 반환 JSON 규격 (Phase 3 상태 조회 및 최종 산출물)
# ==============================================================================
class VisionAnalysisResultResponse(BaseModel):
    """
    [Phase 3] 최종 반환 JSON 규격 (한·영 공통 핵심 필드 반환)
    - 성공 시: status="success", ingredients=[...]
    - 일반 상품 조기 종료 시: status="success", product_category="general_product", ingredients=[]
    - 분석 불가 시(EOF / 25프레임 Timeout): status="analysis_unavailable", ingredients=[]
    """
    session_id: str = Field(..., description="세션 고유 식별자")
    status: SessionStatusType = Field(..., description="세션 처리 상태 (processing | success | analysis_unavailable)")
    product_name: Optional[str] = Field(None, description="상품명 (크롤링 또는 Vision OCR 추출)")
    price: Optional[PriceValue] = Field(None, description="상품 대표 판매가 (KRW 정수 또는 USD 등 소수점 허용)")
    currency: Optional[str] = Field(None, description="통화 코드 (KRW | USD | EUR | GBP | JPY)")
    product_category: Optional[str] = Field(
        None,
        description="상품 성격 분류 (food | general_product | unknown)"
    )
    ingredients: List[str] = Field(default_factory=list, description="정제된 중복 없는 성분 리스트 (한글 또는 영문 원문)")

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "session_id": "sess_kkulpick_001",
                    "status": "success",
                    "product_name": "신라면 120g",
                    "price": 4500,
                    "currency": "KRW",
                    "product_category": "food",
                    "ingredients": ["소맥분", "팜유", "감자전분", "L-글루탐산나트륨"]
                },
                {
                    "session_id": "sess_kkulpick_002",
                    "status": "success",
                    "product_name": "Skippy Super Chunk Peanut Butter 16.3 oz",
                    "price": 12.99,
                    "currency": "USD",
                    "product_category": "food",
                    "ingredients": ["roasted peanuts", "sugar", "hydrogenated vegetable oil", "salt"]
                }
            ]
        }
    }

