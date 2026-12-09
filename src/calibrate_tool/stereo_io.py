from __future__ import annotations

import re
from pathlib import Path

IMAGE_SUFFIXES = ("bmp", "png", "tiff", "tif", "jpg", "jpeg")
_NUMBERED = re.compile(r"(\d+)\.(?:" + "|".join(IMAGE_SUFFIXES) + r")$", re.IGNORECASE)


def _numbered(root: Path, prefix: str) -> list[tuple[int, Path]]:
    records: list[tuple[int, Path]] = []
    for path in root.glob(f"{prefix}_*"):
        match = _NUMBERED.search(path.name)
        if match:
            records.append((int(match.group(1)), path))
    records.sort()
    return records


def paired_stereo_files(root: Path | str) -> tuple[list[Path], list[Path]]:
    """按 ``left_0001.bmp`` / ``right_0001.bmp`` 的编号一一配对双目图像。

    只按文件名排序会掩盖漏拍或编号错位，因此这里强制校验编号集合一致。
    """
    folder = Path(root)
    if not folder.is_dir():
        raise RuntimeError(f"双目目录不存在：{folder}")
    left = _numbered(folder, "left")
    right = _numbered(folder, "right")
    if not left or not right:
        raise RuntimeError(
            f"双目目录为空或缺少 left_/right_ 前缀图像：left={len(left)}, right={len(right)}"
        )
    left_numbers = [number for number, _path in left]
    right_numbers = [number for number, _path in right]
    for side, numbers in (("left", left_numbers), ("right", right_numbers)):
        if len(set(numbers)) != len(numbers):
            raise RuntimeError(f"{side}_ 图像编号重复：{numbers}")
    if left_numbers != right_numbers:
        raise RuntimeError(
            "左右图像编号不一致："
            f"left={left_numbers} right={right_numbers}"
        )
    return [path for _number, path in left], [path for _number, path in right]
