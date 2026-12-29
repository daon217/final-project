"""
[pipeline.py]
오프라인 단건 업로드(`POST /api/v1/vision/analyze`)와
온라인 자동 캡처 스트리밍(`/init` -> `/frame` -> `/status`)이 공통으로 사용하는
비전 분석 파이프라인 핵심 모듈입니다.
"""

from __future__ import annotations

import gc
import hashlib
import logging
import re
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np

from app.config import settings
from app.schemas import VisionAnalysisResultResponse
from app.vision.ocr_engine import OCRSingletonEngine, classify_product_category, get_ocr_engine
from app.vision.preprocessor import (
    crop_roi_and_release_memory,
    decode_image,
    enhance_dark_label_for_ocr,
    enhance_photo_illumination,
    enhance_roi_for_ocr,
    is_dark_or_colored_label,
    normalize_photo_resolution,
    rotate_image_90,
    split_into_horizontal_tiles,
)

logger = logging.getLogger(__name__)

_READABLE_CHAR_RE = re.compile(r"[가-힣A-Za-z0-9]")


def _readable_char_score(ocr_items: List[Any]) -> int:
    """OCR 결과에서 정상 한글/영문 단어(잡음 제외)와 가격/성분 신호 기반 가독 점수를 계산합니다."""
    score = 0
    for _box, text, conf in ocr_items:
        if conf < 0.45 or not text:
            continue
        kor_words = re.findall(r"[가-힣]{2,}", text)
        en_words = re.findall(r"\b[A-Za-z]{3,}\b", text)
        # 기호/한자/낱자모 잡음이 섞인 오인식 줄 감점
        noise_chars = len(re.findall(r"[\u4e00-\u9fff\u3131-\u3163|」「『』~^`']", text))
        score += sum(len(w) * 4 for w in kor_words) + sum(len(w) * 2 for w in en_words) - noise_chars * 4
        if re.search(
            r"원재료|전성분|제품명|식품유형|영양정보|\d+,\d{3}\s*원|ingredients?|allergens?|nutrition\s*facts|\$\s*\d+",
            text,
            re.IGNORECASE,
        ):
            score += 40
    return max(0, score)


def _extract_meta_safe(
    ocr_engine: OCRSingletonEngine,
    items: List[Any],
    img_width: int,
    img_height: int,
) -> Tuple[Optional[str], str, List[str], Optional[Union[int, float]], Optional[str]]:
    if hasattr(ocr_engine, "extract_product_metadata_with_currency"):
        return ocr_engine.extract_product_metadata_with_currency(
            items, img_width=img_width, img_height=img_height
        )
    t, c, b, p = ocr_engine.extract_product_metadata(items, img_width=img_width, img_height=img_height)
    return t, c, b, p, ("KRW" if p is not None else None)


def serialize_ocr_items(
    ocr_items: List[Any],
    y_offset: int = 0,
    limit: int = 300,
) -> List[Dict[str, Any]]:
    serialized: List[Dict[str, Any]] = []
    for box, text, score in ocr_items[:limit]:
        xs = [float(pt[0]) for pt in box]
        ys = [float(pt[1]) + y_offset for pt in box]
        serialized.append(
            {
                "text": text,
                "score": round(float(score), 4),
                "bbox": [
                    round(min(xs), 1),
                    round(min(ys), 1),
                    round(max(xs), 1),
                    round(max(ys), 1),
                ],
            }
        )
    return serialized


def _extract_ingredients_from_image(
    ocr_engine: OCRSingletonEngine,
    full_image: np.ndarray,
    precomputed_first_tile: Optional[List[Any]] = None,
) -> Tuple[List[int], List[str], str, int, List[Any], List[str]]:
    """
    단일 이미지에서 타일링 -> 앵커 탐색 -> 빠른 추출 또는 ROI CLAHE/이진화 2차 추출을 수행합니다.
    Returns:
        (anchor_ys, ingredients, extraction_method, tile_count, tile0_items, all_texts)
    """
    tiles = split_into_horizontal_tiles(full_image)
    tile_count = len(tiles)
    anchor_ys, fast_ingredients = ocr_engine.find_all_anchors_and_initial_ingredients(
        tiles, precomputed_first_tile=precomputed_first_tile
    )

    tls = getattr(ocr_engine, "_tls", None)
    scan_info = getattr(tls, "last_scan_info", None) if tls is not None else None
    tile0_items = (scan_info or {}).get("tile0_items") or (precomputed_first_tile or [])
    all_texts = (scan_info or {}).get("all_texts") or []
    del tiles

    extraction_method = "none"
    extracted: List[str] = []

    if anchor_ys:
        if len(fast_ingredients) >= 2:
            extracted = fast_ingredients
            extraction_method = "fast_tile_scan"
        else:
            for cand_y in anchor_ys[:3]:
                roi_image = crop_roi_and_release_memory(
                    full_image=full_image.copy(),
                    anchor_y=cand_y,
                    crop_height=settings.ROI_CROP_HEIGHT,
                )
                try:
                    enhanced_roi = enhance_roi_for_ocr(roi_image, use_adaptive_binarization=False)
                    extracted = ocr_engine.extract_and_clean_ingredients(enhanced_roi)
                    del enhanced_roi
                    if extracted:
                        extraction_method = "roi_clahe"
                    else:
                        # 어두운/유색 배경 위 흰 글씨 라벨(파란·검정·빨간 포장지)이면 채널 반전 전처리 우선 시도
                        if is_dark_or_colored_label(roi_image):
                            dark_roi = enhance_dark_label_for_ocr(roi_image)
                            extracted = ocr_engine.extract_and_clean_ingredients(dark_roi)
                            del dark_roi
                            if extracted:
                                extraction_method = "roi_dark_label_inverted"
                        if not extracted:
                            bin_roi = enhance_roi_for_ocr(roi_image, use_adaptive_binarization=True)
                            extracted = ocr_engine.extract_and_clean_ingredients(bin_roi)
                            del bin_roi
                            if extracted:
                                extraction_method = "roi_adaptive_binarization"
                finally:
                    del roi_image
                    gc.collect()
                if extracted:
                    break

    return anchor_ys, extracted, extraction_method, tile_count, tile0_items, all_texts


def _prepare_offline_image_and_first_tile(
    ocr_engine: OCRSingletonEngine,
    raw_image: np.ndarray,
) -> Tuple[np.ndarray, List[Any], int, bool]:
    """
    오프라인 실물 촬영 사진에 대해:
    1) 과도한 카메라 고해상도(폭 > 2200px)만 안전 축소
    2) 기본 정방향 OCR 점수가 매우 낮을 때만(가독 점수 < 12) 90/270/180도 자동 회전 탐색
    3) 여전히 저대비·어두운 사진으로 판단될 때만 LAB-CLAHE 조명 보정 재시도
    정상 정방향 이미지는 추가 연산 0ms로 바로 통과합니다.
    """
    work_img = normalize_photo_resolution(raw_image)
    tiles = split_into_horizontal_tiles(work_img)
    tile0_items = ocr_engine.run_ocr(tiles[0][1]) if tiles else []
    best_img = work_img
    best_items = tile0_items
    best_score = _readable_char_score(tile0_items)
    best_rotation = 0
    illumination_enhanced = False

    # 정방향에서 정상 한글 단어가 충분히 안 잡힌 경우에만 회전(90/270/180도) 세 방향을 모두 비교해 최적 방향 채택
    if best_score < 28:
        for deg in (90, 270, 180):
            cand_img = rotate_image_90(work_img, deg)
            cand_tiles = split_into_horizontal_tiles(cand_img)
            cand_items = ocr_engine.run_ocr(cand_tiles[0][1]) if cand_tiles else []
            cand_score = _readable_char_score(cand_items)
            if cand_score > best_score:
                best_score = cand_score
                best_img = cand_img
                best_items = cand_items
                best_rotation = deg

    # 회전 보정 후에도 어두운 조명·그림자 등으로 글자가 거의 안 읽히면 조명 보정(LAB CLAHE) 적용
    if best_score < 20:
        enh_img = enhance_photo_illumination(best_img)
        enh_tiles = split_into_horizontal_tiles(enh_img)
        enh_items = ocr_engine.run_ocr(enh_tiles[0][1]) if enh_tiles else []
        enh_score = _readable_char_score(enh_items)
        if enh_score > best_score:
            best_img = enh_img
            best_items = enh_items
            illumination_enhanced = True

    return best_img, best_items, best_rotation, illumination_enhanced


def _merge_category(current: str, candidate: str, has_ingredients: bool) -> str:
    """여러 장의 오프라인 사진(예: 앞면 + 뒷면) 결과를 통합할 때 우선순위에 따라 카테고리를 병합합니다."""
    if has_ingredients:
        return "food"
    if candidate == "food" or current == "food":
        return "food"
    if candidate == "general_product":
        return "general_product"
    return current or "unknown"


def _score_frame_metadata_quality(
    title: Optional[str],
    price: Optional[Union[int, float]],
    breadcrumbs: List[str],
    tile0_items: List[Any],
) -> int:
    """
    오프라인 다중 이미지(순서가 섞여 들어올 수 있음)에서 어느 사진이 진짜 메인 상품명·가격 화면인지
    신뢰도 점수로 비교합니다 (한·영 통합).
    """
    if not title:
        return -100
    if re.search(r"컨텐츠\s*참조|콘텐츠\s*참조|상세\s*(?:설명|페이지)?\s*참조|별도\s*표기", title):
        return -80
    score = 10
    if breadcrumbs:
        score += 45
    if price is not None:
        score += 20
    if 8 <= len(title) <= 100:
        score += 10

    joined = " ".join(str(t) for _, t, sc in tile0_items if sc >= 0.45 and t)
    has_hero_signal = bool(
        breadcrumbs
        or re.search(
            r"\d[\d,]*\s*개\s*상품평|명이상\s*구매|구매했|원산지\s*[:：]|브랜드샵|쿠팡추천|\bratings?\b|customer\s*reviews?|add\s*to\s*cart",
            joined,
            re.IGNORECASE,
        )
    )
    if has_hero_signal:
        score += 45
    if re.search(r"제\s*품\s*명|품\s*목\s*명|product\s*name|item\s*name", joined, re.IGNORECASE):
        # 쿠팡 '필수 표기 정보' 표('제품명 | 컨텐츠 참조')는 실제 실물 라벨이 아니므로 가산 제외
        if not re.search(r"필수\s*표기\s*정보|컨텐츠\s*참조|콘텐츠\s*참조", joined):
            score += 30
    # 타 상품 추천 캐러셀('함께 비교하면 좋을 상품', '오늘의 판매자 특가', '특가진행중') 화면은
    # 하단 고정 탭('상품평 (92,629)') 유무와 무관하게 항상 강하게 감점
    if re.search(
        r"함께\s*비교하면|오늘의\s*판매자|특가\s*진행중|추천\s*이런건\s*어때요|frequently\s*bought\s*together|customers\s*also\s*viewed",
        joined,
        re.IGNORECASE,
    ):
        score -= 90
    elif not has_hero_signal and re.search(
        r"모든\s*옵션\s*보기|절약\s*금액|\d+개\s*사면.*절약",
        joined,
        re.IGNORECASE,
    ):
        score -= 40
    return score


# ==============================================================================
# 1. 오프라인 버전: 단건 동기 분석 파이프라인 (직접 촬영 / 파일 업로드 1~N장)
# ==============================================================================
def analyze_offline_images(
    uploaded_frames: List[Dict[str, Any]],
    session_id: Optional[str] = None,
    product_name_input: Optional[str] = None,
    price_input: Optional[Union[int, float]] = None,
    currency_input: Optional[str] = None,
) -> Dict[str, Any]:
    """
    오프라인 모드(사용자가 직접 온/오프라인에서 찍거나 업로드한 사진 1~N장)를
    Redis/Celery 없이 동기적으로 분석하고, 앞/뒷면 순서와 무관하게
    상품명·가격·통화·카테고리·성분표를 하나로 병합해 반환합니다.
    """
    total_t0 = time.perf_counter()
    resolved_session_id = (session_id or "").strip() or f"sess_offline_{uuid.uuid4().hex[:8]}"
    ocr_engine = get_ocr_engine()
    engine_name = (
        "Windows Native OCR (ko)"
        if getattr(ocr_engine, "_use_windows_native_ocr", False)
        else (
            "PaddleOCR (korean + en)"
            if getattr(ocr_engine, "_en_ocr_model", None) is not None
            else "PaddleOCR (korean)"
        )
    )

    has_input_name = bool(product_name_input and product_name_input.strip())
    source_of_meta = "html_crawler" if has_input_name else "vision_fallback"
    product_name: Optional[str] = product_name_input.strip() if has_input_name else None
    detected_price: Optional[Union[int, float]] = price_input
    detected_currency: Optional[str] = (currency_input or "").upper() or None
    best_meta_score: int = 1000 if has_input_name else -999
    product_category: str = classify_product_category(product_name) if product_name else "unknown"
    ingredients: List[str] = []
    ingredients_from_bottom_edge: bool = False
    breadcrumbs: List[str] = []
    frame_traces: List[Dict[str, Any]] = []

    if not uploaded_frames:
        raise ValueError("최소 1개의 이미지가 필요합니다.")

    for idx, frame_info in enumerate(uploaded_frames[: settings.MAX_FRAME_LIMIT]):
        f_t0 = time.perf_counter()
        raw_bytes = frame_info["bytes"]
        decoded = decode_image(raw_bytes)
        if decoded is None:
            raise ValueError(f"이미지를 디코딩할 수 없습니다: {frame_info['filename']}")

        try:
            work_img, tile0_items, rot_deg, illum_used = _prepare_offline_image_and_first_tile(
                ocr_engine, decoded
            )
            img_h, img_w = work_img.shape[:2]
            tiles0 = split_into_horizontal_tiles(work_img)
            t0_h, t0_w = (tiles0[0][1].shape[:2] if tiles0 else (img_h, img_w))
            del tiles0

            # 메타데이터(상품명·카테고리·브레드크럼·가격·통화) 추출
            f_title, f_cat, f_bcs, f_price, f_currency = _extract_meta_safe(
                ocr_engine, tile0_items, img_width=t0_w, img_height=t0_h
            )

            # 아직 성분이 충분하지 않거나(하단 잘림 가능성) 비어 있으면 이 사진에서도 성분표 추출 시도
            anchor_ys: List[int] = []
            f_ingredients: List[str] = []
            extraction_method = "metadata_only"
            tile_count = 1

            # 명확한 일반 상품(화장품·가전·의류·도서 등 비식품)은 성분표 추출을 건너뛰어
            # 화장품 전성분이 food로 오분류되거나 불필요한 연산이 도는 것을 방지
            all_texts: List[str] = []
            if f_cat != "general_product" or product_category == "food":
                # 이미 계산된 tile0_items를 재사용해 모든 프레임에서 더 완전한 성분표(알레르기 바 포함 등)를 확인
                # (이미 5개 이상 성분이 확보됐고 하단 잘림이 아니면 2차 조명/반전 전체 OCR 재시도만 생략해 속도 유지)
                (
                    anchor_ys,
                    f_ingredients,
                    extraction_method,
                    tile_count,
                    tile0_items_scan,
                    all_texts,
                ) = _extract_ingredients_from_image(
                    ocr_engine, work_img, precomputed_first_tile=tile0_items
                )
                if tile0_items_scan:
                    tile0_items = tile0_items_scan

                if len(ingredients) < 5 or ingredients_from_bottom_edge:
                    # 오프라인 사진에서 성분이 비어 있으면 (1) 어두운/유색 배경 흰 글씨 반전, (2) 조명 보정 재시도
                    if not f_ingredients and (anchor_ys or f_cat in ("food", "unknown")):
                        if is_dark_or_colored_label(work_img):
                            dark_img = enhance_dark_label_for_ocr(work_img)
                            try:
                                d_anchors, d_ings, d_method, d_tcount, _, d_texts = _extract_ingredients_from_image(
                                    ocr_engine, dark_img
                                )
                                if d_ings:
                                    anchor_ys = d_anchors
                                    f_ingredients = d_ings
                                    extraction_method = f"dark_label_inverted:{d_method}"
                                    tile_count = d_tcount
                                    all_texts = d_texts or all_texts
                                    illum_used = True
                            finally:
                                del dark_img

                        if not f_ingredients and not illum_used:
                            # 이미 밝고 깨끗한 웹 스크린샷(흰 배경 비중 높고 가독 점수 충분, 미해결 앵커 없음)에서는
                            # 불필요한 LAB-CLAHE 2차 전체 OCR을 생략하여 CPU 지연 시간을 절반으로 단축합니다.
                            white_ratio = float(np.mean(work_img > 235)) if work_img.size else 0.0
                            is_bright_clean_web = (
                                not anchor_ys
                                and white_ratio >= 0.45
                                and _readable_char_score(tile0_items) >= 100
                            )
                            if not is_bright_clean_web:
                                enh_img = enhance_photo_illumination(work_img)
                                try:
                                    e_anchors, e_ings, e_method, e_tcount, _, e_texts = _extract_ingredients_from_image(
                                        ocr_engine, enh_img
                                    )
                                    if e_ings:
                                        anchor_ys = e_anchors
                                        f_ingredients = e_ings
                                        extraction_method = f"illumination_enhanced:{e_method}"
                                        tile_count = e_tcount
                                        all_texts = e_texts or all_texts
                                        illum_used = True
                                finally:
                                    del enh_img

                    # 전체 프레임 텍스트로 카테고리 정밀 재판정
                    if all_texts:
                        refined_cat = classify_product_category(
                            f_title or product_name,
                            breadcrumbs=f_bcs or breadcrumbs,
                            page_texts=all_texts,
                        )
                        if refined_cat != "unknown":
                            f_cat = refined_cat

            # 앞면/뒷면/다중 스크린샷 정보 병합 (업로드 순서가 섞여도 신뢰도 최고 화면의 상품명·가격·통화 채택)
            frame_meta_score = _score_frame_metadata_quality(f_title, f_price, f_bcs, tile0_items)
            if f_title and (not product_name or frame_meta_score > best_meta_score):
                product_name = f_title
                best_meta_score = frame_meta_score
                if f_price is not None and price_input is None:
                    detected_price = f_price
                    detected_currency = f_currency
            elif detected_price is None and f_price is not None:
                detected_price = f_price
                detected_currency = f_currency
            if f_bcs and not breadcrumbs:
                breadcrumbs = list(f_bcs)
            # 더 완전한 성분표(예: 화면 하단에 잘린 7개 -> 알레르기 바까지 포함된 9개)가 나오면 교체
            f_anchor_bottom = bool(anchor_ys) and (max(anchor_ys) >= int(img_h * 0.70))
            if f_ingredients and (
                len(f_ingredients) > len(ingredients)
                or (ingredients_from_bottom_edge and not f_anchor_bottom and len(f_ingredients) >= len(ingredients))
            ):
                ingredients = f_ingredients
                ingredients_from_bottom_edge = f_anchor_bottom

            product_category = _merge_category(
                product_category, f_cat, has_ingredients=bool(ingredients)
            )

            frame_traces.append(
                {
                    "frame_index": idx,
                    "filename": frame_info["filename"],
                    "width": int(img_w),
                    "height": int(img_h),
                    "tile_count": tile_count,
                    "rotation_deg": rot_deg,
                    "illumination_enhanced": illum_used,
                    "anchor_ys": anchor_ys,
                    "extraction_method": extraction_method,
                    "ingredients_found": f_ingredients,
                    "skipped": False,
                    "elapsed_ms": round((time.perf_counter() - f_t0) * 1000, 1),
                    "raw_ocr_lines": serialize_ocr_items(tile0_items, y_offset=0),
                }
            )
        finally:
            del decoded
            gc.collect()

        # 오프라인 업로드에서 상품명·가격·충분한 성분표(5개 이상, 하단 잘림 없음)를 모두 확보했으면 남은 사진은 스킵
        if (
            len(ingredients) >= 5
            and not ingredients_from_bottom_edge
            and product_name
            and detected_price is not None
        ):
            for rem_idx in range(idx + 1, len(uploaded_frames)):
                frame_traces.append(
                    {
                        "frame_index": rem_idx,
                        "filename": uploaded_frames[rem_idx]["filename"],
                        "skipped": True,
                        "skip_reason": "all_fields_complete",
                        "extraction_method": "skipped",
                        "anchor_ys": [],
                        "ingredients_found": [],
                        "elapsed_ms": 0.0,
                        "raw_ocr_lines": [],
                    }
                )
            break

    # 최종 상태 판정
    if ingredients:
        status_val = "success"
        exit_reason = "offline_ingredients_extracted"
        message = "오프라인 이미지에서 성분표 추출이 완료되었습니다."
    elif product_category == "general_product":
        status_val = "success"
        exit_reason = "offline_general_product"
        message = "일반 상품(성분표 불필요)으로 분류되어 분석을 완료했습니다."
    else:
        status_val = "analysis_unavailable"
        exit_reason = "offline_ingredients_not_found"
        message = "업로드한 이미지에서 성분표를 찾지 못했습니다. 원재료명(성분표)이 보이는 사진을 추가해 주세요."

    result = VisionAnalysisResultResponse(
        session_id=resolved_session_id,
        status=status_val,
        product_name=product_name or None,
        price=detected_price,
        currency=detected_currency,
        product_category=product_category or None,
        ingredients=ingredients,
    )

    return {
        "result": result.model_dump(),
        "debug": {
            "mode": "offline",
            "engine": engine_name,
            "elapsed_ms": round((time.perf_counter() - total_t0) * 1000, 1),
            "source_of_meta": source_of_meta,
            "price": detected_price,
            "currency": detected_currency,
            "exit_reason": exit_reason,
            "message": message,
            "breadcrumbs": breadcrumbs,
            "frames": frame_traces,
        },
    }


# ==============================================================================
# 2. 온라인 버전: 3-Phase 스크롤 자동 캡처 파이프라인 시뮬레이터
# ==============================================================================
def analyze_online_stream_frames(
    uploaded_frames: List[Dict[str, Any]],
    session_id: Optional[str] = None,
    product_name_input: Optional[str] = None,
    price_input: Optional[Union[int, float]] = None,
    treat_last_as_eof: bool = True,
    currency_input: Optional[str] = None,
) -> Dict[str, Any]:
    """
    온라인 모드(앱 내 브라우저 쇼핑몰 자동 캡처)의 3-Phase 파이프라인을 실행합니다.
    - 일반 상품(`general_product`): 1장(첫 화면)에서 즉시 조기 종료하고 나머지 프레임 스킵
    - 식품(food)/미분류: 성분표가 나올 때까지 프레임 순차 분석 후 발견 즉시 조기 종료
    """
    total_t0 = time.perf_counter()
    resolved_session_id = (session_id or "").strip() or f"sess_online_{uuid.uuid4().hex[:8]}"
    ocr_engine = get_ocr_engine()
    engine_name = (
        "Windows Native OCR (ko)"
        if getattr(ocr_engine, "_use_windows_native_ocr", False)
        else (
            "PaddleOCR (korean + en)"
            if getattr(ocr_engine, "_en_ocr_model", None) is not None
            else "PaddleOCR (korean)"
        )
    )

    has_product_name = bool(product_name_input and product_name_input.strip())
    source_of_meta = "html_crawler" if has_product_name else "vision_fallback"
    product_name: Optional[str] = product_name_input.strip() if has_product_name else None
    detected_price: Optional[Union[int, float]] = price_input
    detected_currency: Optional[str] = (currency_input or "").upper() or None
    product_category: str = classify_product_category(product_name) if product_name else "unknown"
    status_val: str = "processing"
    ingredients: List[str] = []
    breadcrumbs: List[str] = []
    exit_reason: str = "processing"
    message: str = "성분표 탐색 중입니다."
    frame_traces: List[Dict[str, Any]] = []

    def _append_skipped_frames(start_idx: int, reason: str) -> None:
        for s_idx in range(start_idx, len(uploaded_frames)):
            frame_traces.append(
                {
                    "frame_index": s_idx,
                    "filename": uploaded_frames[s_idx]["filename"],
                    "skipped": True,
                    "skip_reason": reason,
                    "extraction_method": "skipped",
                    "anchor_ys": [],
                    "ingredients_found": [],
                    "elapsed_ms": 0.0,
                    "raw_ocr_lines": [],
                }
            )

    # [Phase 1] 입력 상품명이 명확한 일반 상품이면 즉시 종료
    if product_category == "general_product":
        _append_skipped_frames(0, "phase1_input_general_product_early_exit")
        result = VisionAnalysisResultResponse(
            session_id=resolved_session_id,
            status="success",
            product_name=product_name,
            price=detected_price,
            currency=detected_currency,
            product_category=product_category,
            ingredients=[],
        )
        return {
            "result": result.model_dump(),
            "debug": {
                "mode": "online",
                "engine": engine_name,
                "elapsed_ms": round((time.perf_counter() - total_t0) * 1000, 1),
                "source_of_meta": source_of_meta,
                "price": detected_price,
                "currency": detected_currency,
                "exit_reason": "phase1_input_general_product_early_exit",
                "message": "일반 상품(성분표 불필요)으로 판단되어 상품명 확인 후 분석을 즉시 종료했습니다.",
                "breadcrumbs": breadcrumbs,
                "frames": frame_traces,
            },
        }

    # [Phase 1 Fallback] 0번 프레임에서 상품명·가격·카테고리 추출 및 통합 스캔 캐시
    init_frame_hash: str = ""
    init_cached_ingredients: List[str] = []
    init_frame_trace: Optional[Dict[str, Any]] = None

    if not has_product_name and uploaded_frames:
        f0 = uploaded_frames[0]
        f0_t0 = time.perf_counter()
        raw_bytes = f0["bytes"]
        init_frame_hash = hashlib.sha256(raw_bytes).hexdigest()
        img0 = decode_image(raw_bytes)
        if img0 is None:
            raise ValueError(f"이미지를 디코딩할 수 없습니다: {f0['filename']}")

        try:
            h0, w0 = img0.shape[:2]
            tiles0 = split_into_horizontal_tiles(img0)
            tile0_items: List[Any] = []
            if tiles0:
                tile0_img = tiles0[0][1]
                tile0_items = ocr_engine.run_ocr(tile0_img)
                th, tw = tile0_img.shape[:2]
                detected_title, detected_category, detected_breadcrumbs, extracted_price, extracted_currency = (
                    _extract_meta_safe(ocr_engine, tile0_items, img_width=tw, img_height=th)
                )
                if detected_title:
                    product_name = detected_title
                if detected_price is None and extracted_price is not None:
                    detected_price = extracted_price
                    detected_currency = extracted_currency
                product_category = detected_category
                breadcrumbs = list(detected_breadcrumbs)

            # 일반 상품이면 첫 1장만 보고 즉시 조기 종료!
            if product_category == "general_product":
                frame_traces.append(
                    {
                        "frame_index": 0,
                        "filename": f0["filename"],
                        "width": int(w0),
                        "height": int(h0),
                        "tile_count": len(tiles0),
                        "anchor_ys": [],
                        "extraction_method": "phase1_general_product_early_exit",
                        "ingredients_found": [],
                        "skipped": False,
                        "elapsed_ms": round((time.perf_counter() - f0_t0) * 1000, 1),
                        "raw_ocr_lines": serialize_ocr_items(tile0_items, y_offset=0),
                    }
                )
                _append_skipped_frames(1, "phase1_general_product_early_exit")
                result = VisionAnalysisResultResponse(
                    session_id=resolved_session_id,
                    status="success",
                    product_name=product_name,
                    price=detected_price,
                    currency=detected_currency,
                    product_category=product_category,
                    ingredients=[],
                )
                return {
                    "result": result.model_dump(),
                    "debug": {
                        "mode": "online",
                        "engine": engine_name,
                        "elapsed_ms": round((time.perf_counter() - total_t0) * 1000, 1),
                        "source_of_meta": source_of_meta,
                        "price": detected_price,
                        "currency": detected_currency,
                        "exit_reason": "phase1_vision_general_product_early_exit",
                        "message": "일반 상품(성분표 불필요)으로 판단되어 1장 분석 후 즉시 종료했습니다.",
                        "breadcrumbs": breadcrumbs,
                        "frames": frame_traces,
                    },
                }

            del tiles0
            anchor_ys0, cached_ing0, method0, tile_count0, _, _ = _extract_ingredients_from_image(
                ocr_engine, img0, precomputed_first_tile=tile0_items
            )
            init_cached_ingredients = cached_ing0
            init_frame_trace = {
                "frame_index": 0,
                "filename": f0["filename"],
                "width": int(w0),
                "height": int(h0),
                "tile_count": tile_count0,
                "anchor_ys": anchor_ys0,
                "extraction_method": f"phase1_cached:{method0}",
                "ingredients_found": cached_ing0,
                "skipped": False,
                "elapsed_ms": round((time.perf_counter() - f0_t0) * 1000, 1),
                "raw_ocr_lines": serialize_ocr_items(tile0_items, y_offset=0),
            }
        finally:
            del img0
            gc.collect()

    # [Phase 2 & 3] 프레임 순차 스캔 (성분표 발견 즉시 조기 종료)
    total_frames = len(uploaded_frames)
    for idx, frame_info in enumerate(uploaded_frames):
        frame_count = idx + 1
        if frame_count > settings.MAX_FRAME_LIMIT:
            status_val = "analysis_unavailable"
            exit_reason = "hard_timeout_exceeded"
            message = "성분표를 찾지 못해 알레르기 분석이 불가합니다."
            _append_skipped_frames(idx, "hard_timeout_exceeded")
            break

        is_last_frame = treat_last_as_eof and (idx == total_frames - 1)
        f_t0 = time.perf_counter()
        raw_bytes = frame_info["bytes"]
        frame_hash = hashlib.sha256(raw_bytes).hexdigest()

        extracted_ingredients: List[str] = []

        if idx == 0 and init_frame_hash and frame_hash == init_frame_hash and init_frame_trace is not None:
            extracted_ingredients = list(init_cached_ingredients)
            frame_traces.append(init_frame_trace)
        else:
            full_image = decode_image(raw_bytes)
            if full_image is None:
                raise ValueError(f"이미지를 디코딩할 수 없습니다: {frame_info['filename']}")
            try:
                img_h, img_w = full_image.shape[:2]
                anchor_ys, extracted_ingredients, extraction_method, tile_count, tile0_dbg, _ = (
                    _extract_ingredients_from_image(ocr_engine, full_image)
                )
            finally:
                del full_image
                gc.collect()

            frame_traces.append(
                {
                    "frame_index": idx,
                    "filename": frame_info["filename"],
                    "width": int(img_w),
                    "height": int(img_h),
                    "tile_count": tile_count,
                    "anchor_ys": anchor_ys,
                    "extraction_method": extraction_method,
                    "ingredients_found": extracted_ingredients,
                    "skipped": False,
                    "elapsed_ms": round((time.perf_counter() - f_t0) * 1000, 1),
                    "raw_ocr_lines": serialize_ocr_items(tile0_dbg, y_offset=0),
                }
            )

        # 시나리오 A: 성분 발견 -> 조기 종료 (단, 화면 맨 아래 78% 이하에 걸쳐 잘린 소수 성분(<5개)이고 다음 프레임이 남아 있으면 1장 더 확인)
        if len(extracted_ingredients) > 0:
            if len(extracted_ingredients) > len(ingredients):
                ingredients = extracted_ingredients
            last_trace = frame_traces[-1] if frame_traces else {}
            f_h = int(last_trace.get("height") or 0)
            f_anchors = last_trace.get("anchor_ys") or []
            is_bottom_cutoff = (
                (not is_last_frame)
                and len(ingredients) < 5
                and f_h > 0
                and bool(f_anchors)
                and min(f_anchors) >= int(f_h * 0.72)
            )
            if not is_bottom_cutoff:
                status_val = "success"
                exit_reason = "ingredients_found_early_exit"
                message = f"프레임 #{idx}에서 성분표 추출 완료 (조기 종료)."
                _append_skipped_frames(idx + 1, "ingredients_found_early_exit")
                break

        # Phase 2 동적 메타데이터/카테고리 보완
        if product_category in ("", "unknown") or detected_price is None:
            tls = getattr(ocr_engine, "_tls", None)
            scan_info = getattr(tls, "last_scan_info", None) if tls is not None else None
            if scan_info:
                if tls is not None:
                    tls.last_scan_info = None
                tw, th = scan_info.get("tile0_size", (0, 0))
                t0_items = scan_info.get("tile0_items") or []
                new_title = None
                new_price: Optional[Union[int, float]] = None
                new_currency: Optional[str] = None
                dyn_breadcrumbs: List[str] = []
                if (not product_name or detected_price is None) and t0_items and tw > 0 and th > 0:
                    new_title, _, dyn_breadcrumbs, new_price, new_currency = _extract_meta_safe(
                        ocr_engine, t0_items, img_width=tw, img_height=th
                    )
                if not product_name and new_title:
                    product_name = new_title
                if detected_price is None and new_price is not None:
                    detected_price = new_price
                    detected_currency = new_currency
                if dyn_breadcrumbs and not breadcrumbs:
                    breadcrumbs = list(dyn_breadcrumbs)
                if product_category in ("", "unknown"):
                    dyn_cat = classify_product_category(
                        product_name or new_title,
                        breadcrumbs=dyn_breadcrumbs,
                        page_texts=scan_info.get("all_texts") or [],
                    )
                    if dyn_cat != "unknown":
                        product_category = dyn_cat
                    if dyn_cat == "general_product":
                        status_val = "success"
                        ingredients = []
                        exit_reason = "dynamic_general_product_early_exit"
                        message = "스크롤 화면에서 일반 상품으로 확인되어 즉시 종료했습니다."
                        _append_skipped_frames(idx + 1, "dynamic_general_product_early_exit")
                        break

        # 시나리오 B: EOF (이전 프레임에서 하단 잘림으로 보류해둔 성분이 있으면 그것으로 성공 마감)
        if is_last_frame:
            if ingredients:
                status_val = "success"
                exit_reason = "ingredients_found_at_eof"
                message = "성분표 추출이 완료되었습니다."
            else:
                status_val = "analysis_unavailable"
                ingredients = []
                exit_reason = "eof_reached"
                message = "성분표를 찾지 못해 알레르기 분석이 불가합니다."
            break

        # 시나리오 C: Hard Timeout
        if frame_count >= settings.MAX_FRAME_LIMIT:
            status_val = "analysis_unavailable"
            ingredients = []
            exit_reason = "max_frames_timeout"
            message = "성분표를 찾지 못해 알레르기 분석이 불가합니다."
            break

    result = VisionAnalysisResultResponse(
        session_id=resolved_session_id,
        status=status_val,
        product_name=product_name or None,
        price=detected_price,
        currency=detected_currency,
        product_category=product_category or None,
        ingredients=ingredients,
    )

    return {
        "result": result.model_dump(),
        "debug": {
            "mode": "online",
            "engine": engine_name,
            "elapsed_ms": round((time.perf_counter() - total_t0) * 1000, 1),
            "source_of_meta": source_of_meta,
            "price": detected_price,
            "currency": detected_currency,
            "exit_reason": exit_reason,
            "message": message,
            "breadcrumbs": breadcrumbs,
            "frames": frame_traces,
        },
    }
