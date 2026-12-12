# WorkBuddy 签到助手

一个只负责 **WorkBuddy（国内版）** 每日签到的轻量小工具。**不用打开客户端**，双击即可领取当天积分。

支持 **Windows** 与 **macOS**，由 GitHub Actions 自动打包，不需要任何人在本地安装打包环境。

---

## 下载

到 [Releases](../../releases) 页面下载对应系统的压缩包：

| 系统 | 文件 | 用法 |
| --- | --- | --- |
| Windows 10/11 | `WorkBuddy签到助手-Windows.zip` | 解压后双击 exe，免安装 |
| macOS（Intel + Apple Silicon） | `WorkBuddy签到助手-macOS.zip` | 解压后把 .app 拖进「应用程序」 |

**使用前请先打开一次 WorkBuddy 并完成登录**，之后本工具就能一直用这份登录态签到。

- Windows 详细说明：[学员使用说明.md](学员使用说明.md)
- macOS 详细说明：[Mac学员使用说明.md](Mac学员使用说明.md)

---

## 功能

- 打开自动查询今日状态，一个按钮领取；已签过自动跳过，不会重复领
- 可选每天 09:10 自动签到（Windows 计划任务 / macOS LaunchAgent），静默、无常驻进程
- 界面简洁，六种状态反馈明确，错误都给一句人话建议
- 不保存账号密码、不上传数据、不打开客户端界面

## 自动打包（GitHub Actions）

仓库已配置 `.github/workflows/build.yml`，两种触发方式：

- **手动**：Actions 页面 → 选 `Build WorkBuddy Checkin` → Run workflow → 跑完在 Artifacts 里下载
- **打 tag**：`git tag v1.0.0 && git push --tags` → 自动创建 Release 并挂上两个平台的压缩包

| Job | 运行环境 | 产物 |
| --- | --- | --- |
| `build-macos` | macos-latest（Apple 官方机器） | Universal2 .app（Intel + M 芯片都能跑） |
| `build-windows` | windows-latest | 单文件 exe |

## 本地打包（可选）

```bash
# 先装依赖（只打包时需要，用户不需要）
pip install pyinstaller

# Windows
python build.py

# macOS
python gen_mac_icon.py
pyinstaller --noconfirm --clean --windowed --name "WorkBuddy签到助手" \
  --target-arch universal2 --icon app.icns \
  --add-data "wb_helper.js:." --add-data "switch_on.png:." \
  --add-data "switch_off.png:." --add-data "icon_ok.png:." \
  --add-data "icon_warn.png:." \
  --osx-bundle-identifier "cn.workbuddy.checkin" app.py
```

## 项目结构

```text
.
├─ app.py                   主程序：签到逻辑 + 跨平台界面（单文件）
├─ wb_helper.js             凭据解密器（借 WorkBuddy 自带 Electron 运行时）
├─ build.py                 Windows 打包脚本
├─ gen_ico.py / gen_mac_icon.py   生成 Windows / macOS 图标
├─ gen_assets.py            生成抗锯齿的开关与状态图标
├─ app.ico / app.icns       平台图标
├─ switch_*.png icon_*.png  界面图片资源
├─ .github/workflows/build.yml    双平台自动打包
├─ design/                  界面设计稿（6 个状态）
├─ 学员使用说明.md          Windows 学员说明
└─ Mac学员使用说明.md       macOS 学员说明
```

## 自检与排错

```bash
# 只查状态，不领取
python app.py --dry

# 打印环境诊断（系统、登录态位置、客户端位置），不联网、不签到
python app.py --diagnose
```

## 工作原理

客户端把登录态加密保存在本机（Windows 为 `%LOCALAPPDATA%`，macOS 为 `~/Library/Application Support` 下的 `CodeBuddyExtension`）。其中 `accessToken` 是 AES-256-GCM 信封格式，解钥只存在于客户端进程的原生存储里，纯 Python 拿不到，所以本工具借客户端自带的 Electron 运行时（`ELECTRON_RUN_AS_NODE=1`，不弹窗口、1 秒内退出）解密，再直接调用官方签到接口：

- 查状态：`POST /v2/billing/meter/checkin-activity-status`
- 领取：`POST /v2/billing/meter/daily-checkin`

**先查后领**，接口说今天已签就直接返回，不提交领取请求。

## 免责声明

仅供本人在自己账号上自用，请遵守 WorkBuddy 用户协议。签到接口按客户端行为推导，客户端大版本更新后可能需要跟进调整；本工具不收集、不上传任何数据。
