"""Test script for loading photos, detecting price tags with YOLO, and extracting pricing info.

Uses the Hugging Face `openfoodfacts/price-tag-detection` Ultralytics YOLO model to locate
price tags in local photos, directories of photos, or image URLs, saves annotated images and
cropped tag images, and optionally extracts structured pricing fields via Gemini or Ollama.

Examples:
    # Run on a single photo (auto-uses Gemini if GEMINI_API_KEY is set, else detection-only)
    .venv/bin/python scripts/extract_price_tags.py path/to/shelf.jpg

    # Run on a folder of photos with explicit Gemini extraction
    .venv/bin/python scripts/extract_price_tags.py photos/ --extractor gemini

    # Detection-only mode on the default sample URL
    .venv/bin/python scripts/extract_price_tags.py --extractor none
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import httpx
from pydantic import BaseModel, Field

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import settings

DEFAULT_REPO_ID = "openfoodfacts/price-tag-detection"
DEFAULT_SAMPLE_URL = "http://images.cocodataset.org/val2017/000000039769.jpg"
DEFAULT_OUTPUT_DIR = Path("data/price_tag_test")
SUPPORTED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}

PRICE_EXTRACTION_PROMPT = """Inspect this supermarket price tag image and extract all visible pricing information.
Return ONLY valid JSON with these keys (use null for any field not clearly visible):
{
  "product_name": "<product name as printed on the tag, or null>",
  "brand": "<brand name if visible, or null>",
  "price": <numeric current/sale price as a float, or null>,
  "currency": "<ISO currency code like CZK, EUR, USD, GBP, or symbol if unclear, or null>",
  "unit_price": <numeric price per unit e.g. per kg or per l as a float, or null>,
  "unit": "<unit for unit_price like kg, l, 100g, pcs, or null>",
  "package_size": "<package weight/volume/count like 500 g, 1 l, 6 ks, or null>",
  "original_price": <numeric crossed-out/original price before discount as a float, or null>,
  "is_discount": <true if tag indicates a sale/promo/discount, else false>,
  "raw_text": "<verbatim transcription of text on the tag>",
  "notes": "<brief note if partially occluded, blurry, or ambiguous, else null>"
}"""


class BoundingBox(BaseModel):
    """Detected bounding box in pixel coordinates."""

    x1: float
    y1: float
    x2: float
    y2: float
    confidence: float
    class_id: int = 0
    class_name: str = "price-tag"


class ExtractedPriceInfo(BaseModel):
    """Structured pricing fields extracted from a price tag crop."""

    product_name: Optional[str] = None
    brand: Optional[str] = None
    price: Optional[float] = None
    currency: Optional[str] = None
    unit_price: Optional[float] = None
    unit: Optional[str] = None
    package_size: Optional[str] = None
    original_price: Optional[float] = None
    is_discount: bool = False
    raw_text: Optional[str] = None
    notes: Optional[str] = None


class DetectedPriceTag(BaseModel):
    """A single detected price tag with optional crop path and extracted pricing info."""

    tag_index: int
    bbox: BoundingBox
    crop_path: Optional[str] = None
    price_info: Optional[ExtractedPriceInfo] = None
    extraction_error: Optional[str] = None


class ImageExtractionResult(BaseModel):
    """Detection and extraction results for a single input image."""

    source: str
    annotated_path: Optional[str] = None
    tags: List[DetectedPriceTag] = Field(default_factory=list)


PriceExtractorFn = Callable[[bytes, str], ExtractedPriceInfo]


def is_url(value: str) -> bool:
    """Return True if the source string looks like an HTTP(S) URL."""
    lower = value.strip().lower()
    return lower.startswith("http://") or lower.startswith("https://")


def resolve_sources(sources: Sequence[str]) -> List[str]:
    """Expand files, directories, and URLs into a flat ordered list of image sources."""
    if not sources:
        return [DEFAULT_SAMPLE_URL]

    resolved: List[str] = []
    for raw in sources:
        if is_url(raw):
            resolved.append(raw)
            continue

        path = Path(raw).expanduser()
        if not path.exists():
            raise FileNotFoundError(f"Image source not found: {raw}")

        if path.is_dir():
            dir_images = sorted(
                p
                for p in path.rglob("*")
                if p.is_file() and p.suffix.lower() in SUPPORTED_IMAGE_EXTENSIONS
            )
            if not dir_images:
                raise ValueError(f"No supported image files found in directory: {raw}")
            resolved.extend(str(p.resolve()) for p in dir_images)
        elif path.is_file():
            if path.suffix.lower() not in SUPPORTED_IMAGE_EXTENSIONS:
                raise ValueError(
                    f"Unsupported image extension '{path.suffix}' for file: {raw}"
                )
            resolved.append(str(path.resolve()))
        else:
            raise ValueError(f"Unsupported source path: {raw}")

    return resolved


def select_weights_filename(repo_files: Sequence[str]) -> str:
    """Choose the best `.pt` weights file from a Hugging Face repo file listing."""
    pt_files = [f for f in repo_files if f.endswith(".pt")]
    if not pt_files:
        raise FileNotFoundError(
            "No .pt weights file found in Hugging Face repository listing."
        )

    preferred = ("weights/best.pt", "best.pt", "weights/last.pt", "last.pt")
    for candidate in preferred:
        if candidate in pt_files:
            return candidate
    return sorted(pt_files)[0]


def download_model_weights(
    repo_id: str = DEFAULT_REPO_ID,
    weights_filename: Optional[str] = None,
) -> str:
    """Download YOLO `.pt` weights from Hugging Face Hub, auto-discovering the filename if omitted."""
    from huggingface_hub import hf_hub_download, list_repo_files

    filename = weights_filename
    if not filename:
        repo_files = list(list_repo_files(repo_id))
        filename = select_weights_filename(repo_files)

    local_path: str = hf_hub_download(repo_id=repo_id, filename=filename)
    return local_path


def parse_price_json(raw_text: str) -> ExtractedPriceInfo:
    """Parse structured `ExtractedPriceInfo` from an LLM response (stripping markdown fences)."""
    cleaned = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, flags=re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1).strip()
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            cleaned = cleaned[start : end + 1]

    data = json.loads(cleaned)
    if not isinstance(data, dict):
        raise ValueError("Expected JSON object from vision extractor")
    return ExtractedPriceInfo.model_validate(data)


def crop_bbox_with_padding(
    image: Any,
    bbox: BoundingBox,
    padding: float = 0.05,
) -> Any:
    """Crop a PIL Image around `bbox` with clamped fractional padding."""
    width, height = image.size
    box_w = max(1.0, bbox.x2 - bbox.x1)
    box_h = max(1.0, bbox.y2 - bbox.y1)
    pad_x = box_w * max(0.0, padding)
    pad_y = box_h * max(0.0, padding)

    left = max(0, int(round(bbox.x1 - pad_x)))
    top = max(0, int(round(bbox.y1 - pad_y)))
    right = min(width, int(round(bbox.x2 + pad_x)))
    bottom = min(height, int(round(bbox.y2 + pad_y)))

    if right <= left:
        right = min(width, left + 1)
    if bottom <= top:
        bottom = min(height, top + 1)

    return image.crop((left, top, right, bottom))


def load_source_image_pil(source: str) -> Any:
    """Load a local path or HTTP(S) URL into a RGB PIL Image."""
    from PIL import Image

    if is_url(source):
        resp = httpx.get(source, timeout=30.0, follow_redirects=True)
        resp.raise_for_status()
        return Image.open(io.BytesIO(resp.content)).convert("RGB")
    return Image.open(source).convert("RGB")


def pil_to_jpeg_bytes(image: Any, quality: int = 92) -> bytes:
    """Encode a PIL Image as JPEG bytes."""
    buf = io.BytesIO()
    image.convert("RGB").save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


def build_gemini_extractor(
    api_key: str,
    model: str,
) -> PriceExtractorFn:
    """Create a synchronous price extractor backed by Google Gemini vision."""
    from google import genai
    from google.genai import types as genai_types

    client = genai.Client(api_key=api_key)

    def _extract(image_bytes: bytes, mime_type: str) -> ExtractedPriceInfo:
        response = client.models.generate_content(
            model=model,
            contents=[
                genai_types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
                PRICE_EXTRACTION_PROMPT,
            ],
            config=genai_types.GenerateContentConfig(
                temperature=0.0,
                max_output_tokens=512,
                response_mime_type="application/json",
            ),
        )
        return parse_price_json(response.text or "")

    return _extract


def build_ollama_extractor(
    base_url: str,
    model: str,
    timeout: float = 60.0,
) -> PriceExtractorFn:
    """Create a synchronous price extractor backed by a local Ollama multimodal model."""
    url = f"{base_url.rstrip('/')}/api/chat"

    def _extract(image_bytes: bytes, mime_type: str) -> ExtractedPriceInfo:
        _ = mime_type
        encoded = base64.b64encode(image_bytes).decode("ascii")
        payload = {
            "model": model,
            "stream": False,
            "messages": [
                {
                    "role": "user",
                    "content": PRICE_EXTRACTION_PROMPT,
                    "images": [encoded],
                }
            ],
            "options": {"temperature": 0.0},
        }
        resp = httpx.post(url, json=payload, timeout=timeout)
        resp.raise_for_status()
        body = resp.json()
        content = str((body.get("message") or {}).get("content") or "")
        return parse_price_json(content)

    return _extract


def resolve_extractor(
    extractor_mode: str,
    vision_model: Optional[str] = None,
) -> Tuple[str, Optional[PriceExtractorFn]]:
    """Instantiate the requested price extractor (`auto`, `gemini`, `ollama`, or `none`)."""
    mode = extractor_mode.strip().lower()
    api_key = (
        settings.gemini_api_key
        or os.getenv("GEMINI_API_KEY")
        or os.getenv("GOOGLE_API_KEY")
    )

    if mode == "auto":
        if api_key:
            mode = "gemini"
        else:
            return "none", None

    if mode == "none":
        return "none", None

    if mode == "gemini":
        if not api_key:
            raise RuntimeError(
                "Gemini extractor requested, but GEMINI_API_KEY / GOOGLE_API_KEY is not set."
            )
        model_name = vision_model or settings.gemini_model
        return f"gemini:{model_name}", build_gemini_extractor(api_key, model_name)

    if mode == "ollama":
        model_name = vision_model or settings.ollama_model
        return (
            f"ollama:{model_name}",
            build_ollama_extractor(
                base_url=settings.ollama_base_url,
                model=model_name,
                timeout=max(60.0, settings.ollama_timeout_seconds),
            ),
        )

    raise ValueError(f"Unsupported extractor mode: {extractor_mode}")


def _extract_boxes_from_yolo_result(result: Any) -> List[BoundingBox]:
    """Convert an Ultralytics `Results` object into a list of `BoundingBox` instances."""
    boxes = getattr(result, "boxes", None)
    if boxes is None or len(boxes) == 0:
        return []

    names = getattr(result, "names", None) or {}
    xyxy_list = boxes.xyxy.tolist()
    conf_list = boxes.conf.tolist()
    cls_list = boxes.cls.tolist()

    parsed: List[BoundingBox] = []
    for coords, conf, cls_id in zip(xyxy_list, conf_list, cls_list):
        cid = int(cls_id)
        cname = str(names.get(cid, "price-tag")) if isinstance(names, dict) else str(cid)
        parsed.append(
            BoundingBox(
                x1=float(coords[0]),
                y1=float(coords[1]),
                x2=float(coords[2]),
                y2=float(coords[3]),
                confidence=float(conf),
                class_id=cid,
                class_name=cname,
            )
        )
    return parsed


def _safe_stem(source: str, index: int) -> str:
    """Build a filesystem-safe filename stem for a photo path or URL."""
    raw_name = source.rstrip("/").split("/")[-1].split("?")[0]
    stem = Path(raw_name).stem if raw_name else f"image_{index}"
    sanitized = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("_")
    return sanitized or f"image_{index}"


def process_sources(
    sources: Sequence[str],
    model: Any,
    output_dir: Path,
    *,
    conf: float = 0.25,
    imgsz: int = 960,
    save_annotated: bool = True,
    save_crops: bool = True,
    crop_padding: float = 0.05,
    extractor: Optional[PriceExtractorFn] = None,
    fallback_full_image: bool = False,
) -> List[ImageExtractionResult]:
    """Run YOLO detection across all sources and optionally extract prices from detected tags."""
    output_dir.mkdir(parents=True, exist_ok=True)
    crops_dir = output_dir / "crops"
    annotated_dir = output_dir / "annotated"
    if save_crops:
        crops_dir.mkdir(parents=True, exist_ok=True)
    if save_annotated:
        annotated_dir.mkdir(parents=True, exist_ok=True)

    all_results: List[ImageExtractionResult] = []

    for idx, source in enumerate(sources):
        stem = _safe_stem(source, idx)
        predictions = model.predict(
            source=source,
            conf=conf,
            imgsz=imgsz,
            save=save_annotated,
            project=str(annotated_dir),
            name=f"{idx:03d}_{stem}",
            exist_ok=True,
            verbose=False,
        )
        pred = predictions[0] if predictions else None
        bboxes = _extract_boxes_from_yolo_result(pred) if pred is not None else []

        annotated_path: Optional[str] = None
        if save_annotated and pred is not None:
            save_dir = getattr(pred, "save_dir", None)
            if save_dir:
                saved_files = sorted(
                    p
                    for p in Path(save_dir).glob("*")
                    if p.is_file() and p.suffix.lower() in SUPPORTED_IMAGE_EXTENSIONS
                )
                if saved_files:
                    annotated_path = str(saved_files[0])

        pil_image: Optional[Any] = None
        if bboxes or (fallback_full_image and extractor is not None):
            pil_image = load_source_image_pil(source)

        detected_tags: List[DetectedPriceTag] = []
        for tag_idx, bbox in enumerate(bboxes):
            crop_path_str: Optional[str] = None
            price_info: Optional[ExtractedPriceInfo] = None
            extraction_error: Optional[str] = None

            if pil_image is not None:
                crop_img = crop_bbox_with_padding(pil_image, bbox, padding=crop_padding)
                if save_crops:
                    crop_file = crops_dir / f"{idx:03d}_{stem}_tag{tag_idx:02d}.jpg"
                    crop_img.save(crop_file, format="JPEG", quality=92)
                    crop_path_str = str(crop_file)

                if extractor is not None:
                    try:
                        img_bytes = pil_to_jpeg_bytes(crop_img)
                        price_info = extractor(img_bytes, "image/jpeg")
                    except Exception as exc:
                        extraction_error = str(exc)

            detected_tags.append(
                DetectedPriceTag(
                    tag_index=tag_idx,
                    bbox=bbox,
                    crop_path=crop_path_str,
                    price_info=price_info,
                    extraction_error=extraction_error,
                )
            )

        if not detected_tags and fallback_full_image and extractor is not None and pil_image is not None:
            width, height = pil_image.size
            full_bbox = BoundingBox(
                x1=0.0,
                y1=0.0,
                x2=float(width),
                y2=float(height),
                confidence=0.0,
                class_id=-1,
                class_name="full-image-fallback",
            )
            price_info = None
            extraction_error = None
            try:
                price_info = extractor(pil_to_jpeg_bytes(pil_image), "image/jpeg")
            except Exception as exc:
                extraction_error = str(exc)
            detected_tags.append(
                DetectedPriceTag(
                    tag_index=0,
                    bbox=full_bbox,
                    crop_path=None,
                    price_info=price_info,
                    extraction_error=extraction_error,
                )
            )

        all_results.append(
            ImageExtractionResult(
                source=source,
                annotated_path=annotated_path,
                tags=detected_tags,
            )
        )

    return all_results


def print_summary(results: Sequence[ImageExtractionResult]) -> None:
    """Print a concise human-readable summary of detected tags and extracted prices."""
    total_tags = sum(len(r.tags) for r in results)
    print(f"\nProcessed {len(results)} image(s), detected {total_tags} price tag(s).")
    for res in results:
        print(f"\nSource: {res.source}")
        if res.annotated_path:
            print(f"  Annotated: {res.annotated_path}")
        if not res.tags:
            print("  No price tags detected.")
            continue
        for tag in res.tags:
            b = tag.bbox
            header = (
                f"  Tag #{tag.tag_index} [{b.class_name} conf={b.confidence:.2f}] "
                f"box=({b.x1:.0f},{b.y1:.0f},{b.x2:.0f},{b.y2:.0f})"
            )
            print(header)
            if tag.crop_path:
                print(f"    Crop: {tag.crop_path}")
            if tag.price_info:
                p = tag.price_info
                price_str = f"{p.price} {p.currency or ''}".strip() if p.price is not None else "n/a"
                unit_str = (
                    f"{p.unit_price}/{p.unit}"
                    if p.unit_price is not None and p.unit
                    else "n/a"
                )
                print(
                    f"    Product: {p.product_name or 'n/a'} | Price: {price_str} | "
                    f"Unit: {unit_str} | Size: {p.package_size or 'n/a'} | Discount: {p.is_discount}"
                )
                if p.raw_text:
                    print(f"    Raw text: {p.raw_text}")
            elif tag.extraction_error:
                print(f"    Extraction error: {tag.extraction_error}")


def build_arg_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for the price tag detection & extraction test script."""
    parser = argparse.ArgumentParser(
        description="Detect price tags in photos with openfoodfacts/price-tag-detection and extract pricing info."
    )
    parser.add_argument(
        "sources",
        nargs="*",
        help="Image file(s), directory of photos, or HTTP(S) image URL(s). Defaults to sample COCO URL.",
    )
    parser.add_argument(
        "--repo-id",
        default=DEFAULT_REPO_ID,
        help=f"Hugging Face model repo ID (default: {DEFAULT_REPO_ID})",
    )
    parser.add_argument(
        "--weights",
        default=None,
        help="Exact .pt filename in the HF repo (default: auto-discover best.pt / *.pt)",
    )
    parser.add_argument(
        "--conf",
        type=float,
        default=0.25,
        help="YOLO detection confidence threshold (default: 0.25)",
    )
    parser.add_argument(
        "--imgsz",
        type=int,
        default=960,
        help="YOLO inference image size (default: 960)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help=f"Directory for annotated images, crops, and JSON output (default: {DEFAULT_OUTPUT_DIR})",
    )
    parser.add_argument(
        "--no-save-annotated",
        action="store_true",
        help="Disable saving YOLO annotated images",
    )
    parser.add_argument(
        "--no-save-crops",
        action="store_true",
        help="Disable saving cropped price tag images",
    )
    parser.add_argument(
        "--crop-padding",
        type=float,
        default=0.05,
        help="Fractional bounding-box padding when cropping price tags (default: 0.05)",
    )
    parser.add_argument(
        "--extractor",
        choices=["auto", "gemini", "ollama", "none"],
        default="auto",
        help="Price text extractor for detected tag crops (default: auto -> gemini if key set, else none)",
    )
    parser.add_argument(
        "--vision-model",
        default=None,
        help="Override vision model name for Gemini or Ollama",
    )
    parser.add_argument(
        "--fallback-full-image",
        action="store_true",
        help="If YOLO detects 0 tags, run the vision extractor on the full image anyway",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=None,
        help="Path to write JSON results (default: <output-dir>/results.json)",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI entrypoint."""
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    try:
        from ultralytics import YOLO
    except ImportError:
        print(
            "ERROR: 'ultralytics' is not installed in this environment.\n"
            "Install vision test dependencies with:\n"
            "  .venv/bin/pip install ultralytics huggingface_hub pillow",
            file=sys.stderr,
        )
        return 1

    sources = resolve_sources(args.sources)
    if not args.sources:
        print(f"No sources provided; using default sample URL: {DEFAULT_SAMPLE_URL}")

    extractor_label, extractor_fn = resolve_extractor(args.extractor, args.vision_model)
    print(f"Extractor: {extractor_label}")
    if extractor_fn is None and args.extractor == "auto":
        print("  (Set GEMINI_API_KEY in .env or pass --extractor ollama to parse prices from crops.)")

    print(f"Downloading weights from Hugging Face repo '{args.repo_id}'...")
    weights_path = download_model_weights(repo_id=args.repo_id, weights_filename=args.weights)
    print(f"Loaded weights: {weights_path}")

    model = YOLO(weights_path)
    results = process_sources(
        sources=sources,
        model=model,
        output_dir=args.output_dir,
        conf=args.conf,
        imgsz=args.imgsz,
        save_annotated=not args.no_save_annotated,
        save_crops=not args.no_save_crops,
        crop_padding=args.crop_padding,
        extractor=extractor_fn,
        fallback_full_image=args.fallback_full_image,
    )

    print_summary(results)

    json_out = args.json_out or (args.output_dir / "results.json")
    json_out.parent.mkdir(parents=True, exist_ok=True)
    json_out.write_text(
        json.dumps([r.model_dump() for r in results], indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(f"\nSaved JSON report to: {json_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
