<p align="center"><img src="assets/SpaceCam-icon.png" alt="SpaceCam" width="96"></p>

# SpaceCam 7.0 · 空间相机

**用手机拍一圈，在电脑上换个角度看。**

拍完视频，想绕到物体背后再看一眼？SpaceCam 用视频或一组照片在 Windows 电脑上重建三维高斯场景。你可以拖动视角、靠近观察，也可以让相机沿拍摄路线自动漫游。Android 手机能通过局域网浏览和保存作品。

[wanci](https://github.com/shaobo0105-crypto) 创作 · [拍摄与操作](docs/使用指南.md) · [环境配置](docs/环境配置.md) · [故障排查](docs/故障排查.md)

![弯曲纸币的三维高斯重建画面，黑色背景经过后期裁切](docs/paper.jpg)

**实拍记录 · 一张弯曲的纸币**

约 31 秒的手机视频，选出的 200 帧全部定位成功。训练 9,600 步后，场景包含 327,671 个高斯点。这次程序没能可靠地分离纸币，保留了完整场景。上图的黑底来自后期裁切。[查看本次实验数据](docs/实测.md)

## 第一次重建

1. **拍一圈。** 选一只印有图案的纸盒，放在光线均匀的桌面上。保持纸盒静止，慢慢绕行，拍清底边，再抬高手机补拍顶部。
2. **导入视频。** 在电脑首页点「导入素材」。CUDA 自检通过后，选择「高清」，勾选「画质优先」，点击「开始构建」。
3. **换个角度检查。** 打开「浏览场景」，从侧面观察轮廓。把「降噪与浮影」调到 0，再与默认的 55% 对比。这个滑块只影响预览，原始模型会保留。

## 7.0 如何处理错位和浮影

| 你可能遇到的情况 | 程序如何处理 |
| --- | --- |
| 不同角度的轮廓对不上 | 尝试用多个视角重新校准机位。校准后误差变大时，沿用原机位。 |
| 细节模糊 | 条件允许时，先以最高 720p 训练空间结构，再提高分辨率细化。 |
| 主体周围有背景碎片 | 边界可靠时，电脑默认打开主体副本，点「完整场景」即可切回。边界不清时只保留全景。 |

透明、反光或特别细的物体仍容易出现残影和缺口。遇到错位时，可以先在「扫描报告」中查看实际采用的机位。

## 在 Windows 上从源码启动

这是源码预览版，仓库暂未附带安装包。测试电脑使用 Windows 11、RTX 4060 Laptop 8 GB 和 16 GB 内存。建议预留至少 15 GiB 磁盘空间。

准备 PowerShell 7、Python 3.11 和 py 启动器、uv、Node.js 与 npm、Git。完整重建还需 NVIDIA 驱动、FFmpeg 和 FFprobe。环境与版本见[环境配置](docs/环境配置.md)。

在仓库根目录执行

```powershell
pwsh -NoProfile -File scripts/check-environment.ps1
pwsh -NoProfile -File scripts/install.ps1
pwsh -NoProfile -File scripts/start.ps1 -Bind 127.0.0.1
```

打开 [本机页面](http://127.0.0.1:8765)。首次安装需下载数 GB 依赖。如果只想体验导入界面，安装命令可加 `-WebOnly`，此时不含重建引擎。

上面的命令只允许本机访问。默认的桌面启动方式可能在局域网开放只读相册。能访问该端口的设备可读取已完成的作品。仅在可信网络使用手机相册。

## 开发与测试

```powershell
.venv\Scripts\python.exe -m unittest scripts.test_priority scripts.test_quality scripts.test_v6 scripts.test_v7
.venv-engine\Scripts\python.exe -m unittest scripts.test_structure scripts.test_subject
node --test frontend/src/budget.test.js frontend/src/walk.test.js
```

[参与项目](CONTRIBUTING.md) · [依赖与构建说明](docs/依赖与构建.md)

## 许可证

© 2026 wanci。SpaceCam 源代码和配套文档采用 [MIT 许可证](LICENSE)。第三方依赖遵循各自的许可证。仓库不含安装包、个人作品或训练缓存。
