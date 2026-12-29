"""
[preprocessor.py]
OpenCV(cv2)와 NumPy를 활용한 이미지 디코딩, 가로 블록 타일링(Tiling),
앵커 기반 관심 영역(ROI) 슬라이싱 및 원본 메모리 즉시 해제,
CLAHE + 블러 보정을 수행하는 컴퓨터 비전 전처리 모듈입니다.
"""

import base64
import gc
from typing import List, Optional, Tuple
import cv2
import numpy as np

from app.config import settings


def decode_image(image_source: bytes | str) -> Optional[np.ndarray]:
    """
    Base64 문자열 또는 Raw Bytes 데이터를 OpenCV BGR NumPy 배열로 디코딩합니다.
    메모리 복사를 최소화하기 위해 np.frombuffer를 사용합니다.
    (OpenCV IMREAD_COLOR는 스마트폰 JPEG EXIF 회전 태그를 자동 반영합니다.)
    """
    try:
        if isinstance(image_source, str):
            # "data:image/jpeg;base64,..." 헤더가 포함된 경우 분리
            if "," in image_source:
                image_source = image_source.split(",", 1)[1]
            raw_bytes = base64.b64decode(image_source)
        elif isinstance(image_source, (bytes, bytearray)):
            raw_bytes = bytes(image_source)
        else:
            return None

        np_arr = np.frombuffer(raw_bytes, dtype=np.uint8)
        image = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
        return image
    except Exception:
        return None


def normalize_photo_resolution(
    image: np.ndarray,
    max_width: int = 2000,
) -> np.ndarray:
    """
    스마트폰 카메라 고해상도 실물 사진(예: 3024×4032)의 과도한 가로 폭을
    OCR 가독성을 해치지 않는 선(기본 2000px)으로 안전 축소해 속도와 메모리를 개선합니다.
    세로로 긴 온라인 쇼핑몰 캡처(예: 1280×4000)는 가로 폭이 작으므로 원본을 그대로 유지합니다.
    """
    h, w = image.shape[:2]
    if w <= max_width + 200:
        return image
    scale = max_width / float(w)
    new_w = max(1, int(round(w * scale)))
    new_h = max(1, int(round(h * scale)))
    return cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_AREA)


def rotate_image_90(image: np.ndarray, degrees: int) -> np.ndarray:
    """이미지를 90/180/270도 시계 방향으로 회전합니다."""
    deg = degrees % 360
    if deg == 90:
        return cv2.rotate(image, cv2.ROTATE_90_CLOCKWISE)
    if deg == 180:
        return cv2.rotate(image, cv2.ROTATE_180)
    if deg == 270:
        return cv2.rotate(image, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return image


def enhance_photo_illumination(image: np.ndarray) -> np.ndarray:
    """
    오프라인 실물 촬영 사진의 어두운 조명·그림자·빛반사로 저대비가 된 경우를 보정합니다.
    LAB 색공간의 L(밝기) 채널에만 CLAHE를 적용해 글자 경계를 살리고 노이즈 증폭을 억제합니다.
    """
    if image.ndim == 2:
        bgr = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    else:
        bgr = image
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
    l_ch, a_ch, b_ch = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8))
    l_eq = clahe.apply(l_ch)
    merged = cv2.merge((l_eq, a_ch, b_ch))
    enhanced = cv2.cvtColor(merged, cv2.COLOR_LAB2BGR)
    blurred = cv2.GaussianBlur(enhanced, (3, 3), 0)
    return cv2.addWeighted(enhanced, 1.35, blurred, -0.35, 0)


def split_into_horizontal_tiles(
    image: np.ndarray,
    tile_height: int = settings.TILE_MAX_HEIGHT,
    overlap: int = settings.TILE_OVERLAP,
) -> List[Tuple[int, np.ndarray]]:
    """
    [1단계: 가로 블록 단위 분할 (Tiling)]
    쇼핑몰 상세페이지처럼 세로로 긴 이미지가 입력되었을 때,
    OCR 인식률 저하와 OOM(Out-Of-Memory)을 방지하기 위해 가로 블록(Tile) 단위로 분할합니다.

    Returns:
        List[Tuple[y_offset, tile_ndarray]]: 원본 기준 Y 시작 좌표와 타일 이미지 튜플 리스트
    """
    height, _ = image.shape[:2]

    # 이미지 높이가 타일 기준치 이하이면 분할 없이 원본 뷰 반환
    if height <= tile_height:
        return [(0, image)]

    tiles: List[Tuple[int, np.ndarray]] = []
    stride = max(tile_height - overlap, 200)

    for y_start in range(0, height, stride):
        y_end = min(y_start + tile_height, height)
        tile = image[y_start:y_end, :]
        tiles.append((y_start, tile))
        if y_end >= height:
            break

    return tiles


def trim_horizontal_whitespace(
    image: np.ndarray,
    white_thresh: int = 246,
    min_keep_width: int = 320,
    pad: int = 16,
) -> np.ndarray:
    """
    웹 스크린샷/ROI 양옆의 순수 흰색 여백을 제거해 OCR 확대 배율 손실을 막습니다.
    """
    h, w = image.shape[:2]
    if w <= min_keep_width:
        return image
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    # 각 열에서 비-흰색 픽셀 비율이 1.5% 이상인 유효 콘텐츠 열 탐색
    col_nonwhite = (gray < white_thresh).mean(axis=0)
    active_cols = np.where(col_nonwhite > 0.015)[0]
    if len(active_cols) == 0:
        return image
    x1 = max(0, int(active_cols[0]) - pad)
    x2 = min(w, int(active_cols[-1]) + pad + 1)
    if (x2 - x1) < min_keep_width or (x2 - x1) >= int(w * 0.94):
        return image
    return image[:, x1:x2].copy()


def is_dark_or_colored_label(roi_image: np.ndarray) -> bool:
    """
    파란/검정/빨간 포장지처럼 어둡거나 채도가 높은 배경 위 흰 글씨 라벨인지 판별합니다.
    """
    if roi_image.ndim != 3:
        return float(np.median(roi_image)) < 125.0
    b, g, r = cv2.split(roi_image)
    meds = [float(np.median(b)), float(np.median(g)), float(np.median(r))]
    gray_med = float(np.median(cv2.cvtColor(roi_image, cv2.COLOR_BGR2GRAY)))
    # 전체가 어둡거나, 특정 색상 배경(예: 파란 배경 R<<B)이라 최소 채널이 매우 어두운 경우
    return gray_med < 130.0 or (min(meds) < 75.0 and (max(meds) - min(meds)) > 45.0)


def enhance_dark_label_for_ocr(roi_image: np.ndarray) -> np.ndarray:
    """
    어두운/유색 배경 위 흰 글씨 라벨(예: 파란 스키피 라벨, 검정/빨간 포장지)을
    배경 대비가 최대인 채널만 뽑아 반전(흰 배경 + 검은 글씨)하고 CLAHE+샤프닝 처리합니다.
    """
    if roi_image.ndim == 3:
        b, g, r = cv2.split(roi_image)
        # 배경 중앙값이 가장 어두운 채널이 흰 글씨와 대비가 가장 큼 (예: 파란 배경 -> R 채널)
        darkest_ch = min((b, g, r), key=lambda ch: float(np.median(ch)))
    else:
        darkest_ch = roi_image
    inverted = 255 - darkest_ch
    clahe = cv2.createCLAHE(
        clipLimit=max(settings.CLAHE_CLIP_LIMIT, 2.2),
        tileGridSize=settings.CLAHE_TILE_GRID_SIZE,
    )
    eq = clahe.apply(inverted)
    blurred = cv2.GaussianBlur(eq, (3, 3), 0)
    sharpened = cv2.addWeighted(eq, 1.5, blurred, -0.5, 0)
    return cv2.cvtColor(sharpened, cv2.COLOR_GRAY2BGR)


def crop_roi_and_release_memory(
    full_image: np.ndarray,
    anchor_y: int,
    crop_height: int = settings.ROI_CROP_HEIGHT,
    top_padding: int = settings.ROI_TOP_PADDING,
    x_range: Optional[Tuple[int, int]] = None,
) -> np.ndarray:
    """
    [2단계: 앵커 Y 좌표 기준 하단 ROI 크롭 및 원본 메모리 즉시 해제]
    1차 스캔에서 '원재료명', '성분명' 등 앵커 키워드가 발견되면,
    해당 바운딩 박스의 Y 좌표를 기준으로 아래쪽 영역(y ~ y + 520px)만 Array Slicing으로 잘라내고,
    양옆 불필요한 흰 여백을 정리해 OCR 확대 배율을 높인 뒤 원본 배열 메모리를 즉시 회수합니다.
    """
    img_h, img_w = full_image.shape[:2]

    # 크롭할 Y 범위 산출 (앵커 문구 자체도 포함되도록 상단 약간의 여유 마진 부여)
    y_start = max(0, int(anchor_y) - top_padding)
    y_end = min(img_h, int(anchor_y) + crop_height)

    if x_range is not None:
        x_start = max(0, int(x_range[0]))
        x_end = min(img_w, int(x_range[1]))
        if x_end - x_start < 120:
            x_start, x_end = 0, img_w
    else:
        x_start, x_end = 0, img_w

    # 주의: NumPy 슬라이싱은 원본 버퍼의 View를 참조하므로 .copy()로 독립 블록 복제 후 원본 해제
    roi_cropped = full_image[y_start:y_end, x_start:x_end].copy()

    # 원본 대용량 프레임 메모리 즉시 해제 유도 (OOM 방지)
    del full_image
    gc.collect()

    return trim_horizontal_whitespace(roi_cropped)


def enhance_roi_for_ocr(
    roi_image: np.ndarray,
    use_adaptive_binarization: bool = False,
) -> np.ndarray:
    """
    [3단계: 스크롤 블러 및 저대비 보정을 위한 OpenCV 정밀 전처리]
    1. Grayscale 변환 (3채널 -> 1채널로 연산량 1/3 축소)
    2. CLAHE (Contrast Limited Adaptive Histogram Equalization, clipLimit=2.0, tileGridSize=(8,8))로
       배경과 글자 간의 국소 대비(Local Contrast) 극대화
    3. 가우시안 블러 + 언샤프 마스크(Unsharp Masking) 또는 적응형 이진화로 스크롤 모션 블러 보정
    """
    # 1. Grayscale 변환
    if len(roi_image.shape) == 3:
        gray = cv2.cvtColor(roi_image, cv2.COLOR_BGR2GRAY)
    else:
        gray = roi_image.copy()

    # 2. CLAHE 적용 (clipLimit=2.0, tileGridSize=(8,8))
    clahe = cv2.createCLAHE(
        clipLimit=settings.CLAHE_CLIP_LIMIT,
        tileGridSize=settings.CLAHE_TILE_GRID_SIZE,
    )
    clahe_img = clahe.apply(gray)

    # 3. 스크롤 블러 및 노이즈 보정
    # 미세 노이즈를 가우시안 블러로 억제한 뒤, 가중합(addWeighted)으로 문자 경계선(Edge)을 선명화
    blurred = cv2.GaussianBlur(clahe_img, (3, 3), 0)
    sharpened = cv2.addWeighted(clahe_img, 1.5, blurred, -0.5, 0)

    if use_adaptive_binarization:
        # 배경 그라데이션이 심한 경우를 위한 적응형 가우시안 이진화 옵션
        processed = cv2.adaptiveThreshold(
            sharpened,
            255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY,
            blockSize=15,
            C=8,
        )
    else:
        processed = sharpened

    # PaddleOCR 입력 호환성을 위해 3채널 BGR 형태로 변환하여 반환
    return cv2.cvtColor(processed, cv2.COLOR_GRAY2BGR)

