"""Offline unit tests for scripts/extract_price_tags.py."""

from __future__ import annotations

from pathlib import Path
from typing import Any, List, Tuple

import pytest

from scripts.extract_price_tags import (
    DEFAULT_SAMPLE_URL,
    BoundingBox,
    ExtractedPriceInfo,
    crop_bbox_with_padding,
    parse_price_json,
    process_sources,
    resolve_sources,
    select_weights_filename,
)


class _FakeTensor:
    def __init__(self, data: List[Any]) -> None:
        self._data = data

    def tolist(self) -> List[Any]:
        return self._data


class _FakeBoxes:
    def __init__(
        self,
        xyxy: List[List[float]],
        conf: List[float],
        cls: List[float],
    ) -> None:
        self.xyxy = _FakeTensor(xyxy)
        self.conf = _FakeTensor(conf)
        self.cls = _FakeTensor(cls)

    def __len__(self) -> int:
        return len(self.conf._data)


class _FakeResult:
    def __init__(
        self,
        boxes: _FakeBoxes,
        names: dict[int, str],
        save_dir: Path | None = None,
    ) -> None:
        self.boxes = boxes
        self.names = names
        self.save_dir = str(save_dir) if save_dir else None


class _FakeModel:
    def __init__(self, results_by_call: List[_FakeResult]) -> None:
        self._results = list(results_by_call)
        self.calls: List[dict[str, Any]] = []

    def predict(self, **kwargs: Any) -> List[_FakeResult]:
        self.calls.append(kwargs)
        return [self._results.pop(0)]


class _FakeImage:
    """Minimal PIL-like image stub so unit tests run even without Pillow installed."""

    def __init__(self, width: int = 200, height: int = 100) -> None:
        self.size: Tuple[int, int] = (width, height)
        self.crops: List[Tuple[int, int, int, int]] = []

    def crop(self, box: Tuple[int, int, int, int]) -> "_FakeImage":
        self.crops.append(box)
        left, top, right, bottom = box
        return _FakeImage(max(1, right - left), max(1, bottom - top))

    def convert(self, mode: str) -> "_FakeImage":
        _ = mode
        return self

    def save(self, fp: Any, format: str = "JPEG", quality: int = 92) -> None:
        _ = (format, quality)
        if isinstance(fp, (str, Path)):
            Path(fp).write_bytes(b"\xff\xd8\xff\xd9")
        else:
            fp.write(b"\xff\xd8\xff\xd9")


def test_resolve_sources_default_and_directory(tmp_path: Path) -> None:
    assert resolve_sources([]) == [DEFAULT_SAMPLE_URL]

    img_a = tmp_path / "a.jpg"
    img_b = tmp_path / "nested" / "b.PNG"
    ignored = tmp_path / "notes.txt"
    img_b.parent.mkdir(parents=True)
    img_a.write_bytes(b"fake")
    img_b.write_bytes(b"fake")
    ignored.write_text("ignore me", encoding="utf-8")

    resolved = resolve_sources([str(tmp_path), "https://example.com/shelf.jpg"])
    assert resolved == [
        str(img_a.resolve()),
        str(img_b.resolve()),
        "https://example.com/shelf.jpg",
    ]


def test_select_weights_filename_prefers_best_pt() -> None:
    files = ["README.md", "weights/model.onnx", "weights/last.pt", "weights/best.pt"]
    assert select_weights_filename(files) == "weights/best.pt"
    assert select_weights_filename(["custom_yolo11.pt", "README.md"]) == "custom_yolo11.pt"

    with pytest.raises(FileNotFoundError):
        select_weights_filename(["README.md", "weights/model.onnx"])


def test_parse_price_json_handles_fences() -> None:
    raw = """```json
    {
      "product_name": "Madeta Jihočeské máslo",
      "brand": "Madeta",
      "price": 59.9,
      "currency": "CZK",
      "unit_price": 239.6,
      "unit": "kg",
      "package_size": "250 g",
      "original_price": 69.9,
      "is_discount": true,
      "raw_text": "MADETA MASLO 250g 59,90 Kc"
    }
    ```"""
    parsed = parse_price_json(raw)
    assert parsed.product_name == "Madeta Jihočeské máslo"
    assert parsed.price == 59.9
    assert parsed.currency == "CZK"
    assert parsed.unit_price == 239.6
    assert parsed.is_discount is True


def test_crop_bbox_with_padding_clamps_to_image_bounds() -> None:
    img = _FakeImage(width=100, height=80)
    bbox = BoundingBox(x1=2.0, y1=1.0, x2=98.0, y2=79.0, confidence=0.9)
    cropped = crop_bbox_with_padding(img, bbox, padding=0.1)
    assert img.crops == [(0, 0, 100, 80)]
    assert cropped.size == (100, 80)


def test_process_sources_runs_detection_crop_and_extraction(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    photo = tmp_path / "shelf.jpg"
    photo.write_bytes(b"\xff\xd8\xff\xd9")

    annotated_dir = tmp_path / "out" / "annotated" / "000_shelf"
    annotated_dir.mkdir(parents=True)
    annotated_img = annotated_dir / "shelf.jpg"
    annotated_img.write_bytes(b"\xff\xd8\xff\xd9")

    fake_result = _FakeResult(
        boxes=_FakeBoxes(xyxy=[[10.0, 20.0, 110.0, 70.0]], conf=[0.91], cls=[0.0]),
        names={0: "price-tag"},
        save_dir=annotated_dir,
    )
    fake_model = _FakeModel([fake_result])

    monkeypatch.setattr(
        "scripts.extract_price_tags.load_source_image_pil",
        lambda _src: _FakeImage(200, 100),
    )

    extracted_calls: List[Tuple[int, str]] = []

    def _fake_extractor(img_bytes: bytes, mime_type: str) -> ExtractedPriceInfo:
        extracted_calls.append((len(img_bytes), mime_type))
        return ExtractedPriceInfo(
            product_name="Full Fat Milk",
            price=24.9,
            currency="CZK",
            package_size="1 l",
        )

    results = process_sources(
        sources=[str(photo)],
        model=fake_model,
        output_dir=tmp_path / "out",
        extractor=_fake_extractor,
    )

    assert len(results) == 1
    res = results[0]
    assert res.annotated_path == str(annotated_img)
    assert len(res.tags) == 1
    tag = res.tags[0]
    assert tag.bbox.confidence == pytest.approx(0.91)
    assert tag.crop_path is not None and Path(tag.crop_path).exists()
    assert tag.price_info is not None
    assert tag.price_info.product_name == "Full Fat Milk"
    assert tag.price_info.price == 24.9
    assert extracted_calls == [(4, "image/jpeg")]
