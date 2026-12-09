# Linux 打包仅针对 x86-64

用户选方案 B：不覆盖 ARM/aarch64 边缘设备，只做 Linux x86-64 PyInstaller onefile。这缩小了 CI 矩阵，降低打包复杂度。若未来有 ARM 需求，PyInstaller 对 aarch64 的支持已存在，追加成本不高。
