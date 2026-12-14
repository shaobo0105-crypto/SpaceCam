<p align="center"><img src="assets/SpaceCam-icon.png" alt="SpaceCam" width="96"></p>

# SpaceCam 7.0 · 空间相机

**用手机拍一圈，在电脑上换个角度看。**

SpaceCam 将视频或多张照片重建成可以旋转、靠近和漫游的三维高斯场景。重建在 Windows 电脑上运行，Android 端可通过局域网浏览或保存作品。

由 [wanci](https://github.com/shaobo0105-crypto) 创作 · [使用指南](docs/使用指南.md) · [实测结果](docs/实测.md) · [故障排查](docs/故障排查.md)

![纸币环绕重建的单帧画面](docs/paper.jpg)

*从一段约 31 秒的手机视频重建。图中黑色背景来自后期裁切，应用保留了完整场景。*

## 第一次拍什么

从一个有纹理、表面不反光的静物开始。把它放在平整的桌面上，保持主体居中，缓慢绕一圈，再稍微抬高手机补拍顶部。导入片段，选择「高清」和「画质优先」。这两项需要可用的 CUDA 训练环境才能完整体验。

- 在扫描报告中查看机位匹配结果。如果校准降低了几何质量，程序保留原始机位。
- 资源允许时，先以 720p 训练空间结构，再继续高清细化。
- 检测到可靠的主体边界时，优先展示主体副本，随时可切回完整场景。边界不确定时只保留全景。

透明材质、反光和太细的边缘仍容易出现浮影。机位定位成功率只代表画面配准情况，具体效果见[纸币实拍记录](docs/实测.md)。

## 在 Windows 上从源码启动

准备 PowerShell 7、Python 3.11 和 py 启动器、uv、Node.js 与 npm、Git。完整重建还需 NVIDIA 驱动、FFmpeg 和 FFprobe。环境与版本见[环境配置](docs/环境配置.md)。

在仓库根目录执行

```powershell
pwsh -NoProfile -File scripts/check-environment.ps1
pwsh -NoProfile -File scripts/install.ps1
pwsh -NoProfile -File scripts/start.ps1 -Bind 127.0.0.1
```

打开 [本机页面](http://127.0.0.1:8765)。首次安装需下载数 GB 依赖。如果只想体验导入界面，安装命令可加 `-WebOnly`，此时不含重建引擎。

默认的桌面启动方式可能在局域网开放只读相册。能访问该端口的设备可读取已完成的作品。仅在可信网络使用手机相册。

## 开发与测试

```powershell
.venv\Scripts\python.exe -m unittest scripts.test_priority scripts.test_quality scripts.test_v6 scripts.test_v7
.venv-engine\Scripts\python.exe -m unittest scripts.test_structure scripts.test_subject
node --test frontend/src/budget.test.js frontend/src/walk.test.js
```

[参与项目](CONTRIBUTING.md) · [依赖与构建说明](docs/依赖与构建.md)

源码预览版，项目许可证待作者确定。仓库不包含安装包、个人作品或训练缓存。
