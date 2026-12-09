# 标定结果持久化采用 YAML（FileStorage）+ JSON 双导出

标定输出（内参、畸变、外参、单应矩阵、重投影误差）用 **OpenCV FileStorage YAML** 作为主格式（`cv2.FileStorage` 可直接读回，OpenCV 生态无缝），同时导出一份 **JSON** 供其他语言/程序消费。用户上轮已确认。

## 实现

- YAML 由 `cv2.FileStorage(..., FILE_STORAGE_WRITE | FILE_STORAGE_FORMAT_YAML)` 写出，矩阵以 `!!opencv-matrix` 存储；不再用 PyYAML `safe_dump` 生成 YAML（该格式 `FileStorage` 读取会报 indentation 错误）。
- 校正映射表（`rectify_maps` / `left_rectify_maps` / `right_rectify_maps`）不写入结果文件：它们可由内参与畸变系数重算，且单次结果会膨胀到约 100 MB。结果中记录 `rectify_maps_persisted: false`。
- 会话目录额外写 `samples.yaml`（PyYAML），记录样本图像路径、质量评分、采集后端与每视图重投影误差，供追溯。
