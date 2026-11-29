"""Bounded image payloads for the assistant's multimodal messages."""

import base64
import binascii
from pathlib import Path

from ..errors import UserError

FORMATS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
MAX_IMAGES = 4
MAX_IMAGE_BYTES = 4_000_000
MAX_TOTAL_BYTES = 8_000_000


def image_block(data: bytes, filename: str) -> dict:
    if len(data) > MAX_IMAGE_BYTES:
        raise UserError("Изображение должно быть не больше 4 МБ.")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "image/png"
    elif data.startswith(b"\xff\xd8\xff"):
        mime = "image/jpeg"
    elif data.startswith((b"GIF87a", b"GIF89a")):
        mime = "image/gif"
    elif data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        mime = "image/webp"
    else:
        raise UserError("Поддерживаются изображения PNG, JPEG, WebP и GIF.")
    return {
        "type": "image",
        "source": {"type": "base64", "media_type": mime, "data": base64.b64encode(data).decode()},
        "filename": filename,
    }


def attachments(items) -> list[dict]:
    if not isinstance(items, list) or len(items) > MAX_IMAGES:
        raise UserError("Прикрепите не больше четырёх изображений.")
    total = 0
    images = []
    for item in items:
        name = item.get("name") if isinstance(item, dict) else None
        encoded = item.get("data") if isinstance(item, dict) else None
        if not isinstance(name, str) or not isinstance(encoded, str) or not name:
            raise UserError("Не удалось прочитать прикреплённое изображение.")
        if len(encoded) > 4 * ((MAX_IMAGE_BYTES + 2) // 3):
            raise UserError("Изображение должно быть не больше 4 МБ.")
        try:
            data = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error):
            raise UserError("Не удалось прочитать прикреплённое изображение.") from None
        total += len(data)
        if total > MAX_TOTAL_BYTES:
            raise UserError("Суммарный размер изображений должен быть не больше 8 МБ.")
        filename = Path(name.replace("\\", "/")).name[:240] or "Изображение"
        images.append(image_block(data, filename))
    return images


def provider_block(block: dict) -> dict:
    if block.get("type") == "image":
        return {"type": "image", "source": block["source"]}
    if block.get("type") == "tool_result" and isinstance(block.get("content"), list):
        return {**block, "content": [provider_block(part) for part in block["content"]]}
    return block


def image_payload_size(blocks: list[dict]) -> int:
    size = 0
    for block in blocks:
        if block.get("type") == "image":
            size += len(block["source"]["data"])
        elif block.get("type") == "tool_result" and isinstance(block.get("content"), list):
            size += image_payload_size(block["content"])
    return size
