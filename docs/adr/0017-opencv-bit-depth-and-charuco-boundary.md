# BMP 保存 OpenCV 实际返回帧；ChArUco 不要求完整边界

第一版只使用 `cv2.VideoCapture`，不能保证 Windows/Linux 所有 backend 返回工业相机原生 `Mono12/16` 位深；OpenCV 常见返回是 `uint8 BGR`。因此 BMP 保存定义为“对 OpenCV 返回帧无损”，元数据记录实际 `width/height/channels/dtype/backend`，不伪装成相机原生位深。常规标定精度主要受分辨率、镜头、光照、标定板质量和位姿多样性影响，8-bit 通常足够；原生位深采集留给 GenICam/Aravis/厂商 SDK 采集层。同时，ChArUco 按设计支持局部遮挡，不要求整板边界完整，只要求足够的可见 marker、角点数量和空间分布。

## Status

Supersedes ADR-0010 中“按相机原生位深”的第一版承诺。
