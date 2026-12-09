from __future__ import annotations

import json
import struct


def encode_preview_message(header: dict, jpeg: bytes) -> bytes:
    """一帧预览 = 一个二进制 WebSocket 消息：``[u32 LE JSON 长度][JSON][JPEG]``。"""
    header_bytes = json.dumps(header, ensure_ascii=False).encode("utf-8")
    return struct.pack("<I", len(header_bytes)) + header_bytes + jpeg


def decode_preview_message(message: bytes) -> tuple[dict, bytes]:
    (length,) = struct.unpack_from("<I", message, 0)
    header = json.loads(message[4 : 4 + length].decode("utf-8"))
    return header, message[4 + length :]
