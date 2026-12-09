#!/usr/bin/env bash
set -euo pipefail

project_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$project_root"

export UV_CACHE_DIR="${UV_CACHE_DIR:-$PWD/.uv-cache}"
export UV_PYTHON_INSTALL_DIR="${UV_PYTHON_INSTALL_DIR:-$PWD/.uv-python}"

if [ ! -d cti ]; then
  echo "警告：项目根目录缺少 cti/，打包产物将不包含 GenTL producer。" >&2
fi
# Linux 需要厂商提供的 Linux 版 CTI（ELF 动态库），Windows 版 CTI 不能复用。
uv sync --group dev
uv run pyinstaller --clean --noconfirm CalibrateTool.spec
echo "output: $PWD/dist/CalibrateTool"
echo "bundled CTI: $PWD/dist/CalibrateTool/_internal/cti"
