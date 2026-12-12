# Mac 适配说明与当前限制

本文记录用 GitHub Actions 真机验证后得到的**事实结论**，以及 Mac 版当前的真实状态。

---

## 一、真机验证做了什么

新增 `.github/workflows/verify-macos.yml`，手动触发后会在**苹果官方机器**（macOS 26 / arm64）上：

1. 从官方地址下载 WorkBuddy macOS 安装包（373.5 MB）
2. 挂载 dmg 并安装到 `/Applications/WorkBuddy.app`
3. 输出 `.app` 完整结构
4. 运行本工具的 `--diagnose`，核对路径探测是否正确
5. 用客户端的 Electron 运行时执行一次 `probe`（不解密任何真实数据）

全程**不登录、不签到、不触碰账号**。

---

## 二、验证得到的真实情况

### 2.1 已确认正确的部分 ✅

| 项目 | 真实情况 | 处理 |
| --- | --- | --- |
| 应用路径 | `/Applications/WorkBuddy.app` | 已适配 |
| Bundle ID | `com.workbuddy.workbuddy` | 已记录 |
| 可执行文件 | `Contents/MacOS/Electron`（**不是** `WorkBuddy-app`） | 已修正探测逻辑：优先读 `Info.plist` 的 `CFBundleExecutable`，再兜 `Electron` |
| 应用代码 | `Contents/Resources/app.asar`（246 MB），无 `versions/` 目录 | 已移除错误假设 |
| 运行时可用性 | `node 22.21.1` / `electron 37.10.3`，`ELECTRON_RUN_AS_NODE=1 -e` 可正常执行脚本 | 已确认 |
| 程序自身 | Universal2 打包、在真 Mac 上能启动、`--diagnose` 正常输出 | 已确认 |

修正后复验：诊断输出正确列出 `/Applications/WorkBuddy.app/Contents/MacOS/Electron`，**运行时探测通过**。

### 2.2 关键阻塞点 ❌

**Mac 版客户端不存在 Windows 版依赖的那个原生绑定。**

```
process._linkedBinding('electron_browser_workbuddy_storage')
→ BINDING_FAIL: No such binding was linked
```

同时：
- `app.asar` 中未匹配到 `electron_browser_workbuddy_storage` 字符串
- `app.asar.unpacked` 只有资源文件（图标、preload 脚本、devtools），**没有 `.node` 原生模块**

**这意味着**：Windows 版「借客户端自带 Electron 运行时解密 `accessToken`」的做法，**在 Mac 上无法成立**。Mac 版 WorkBuddy 的登录态存储机制与 Windows 不同，我目前的解密方案对 Mac 无效。

---

## 三、当前 Mac 版的实际能力

| 能力 | 状态 |
| --- | --- |
| 打包成 Universal2 .app | ✅ 可用 |
| 在真 Mac 上启动 | ✅ 可用 |
| 找到 WorkBuddy.app 与可执行文件 | ✅ 可用 |
| 界面、自动签到（launchd）逻辑 | ✅ 代码就绪 |
| **读取登录态并签到** | ❌ **不可用**，会提示「本机没有找到 WorkBuddy 登录态」 |

也就是说：**目前发给 Mac 同学的 .app 能打开、界面正常，但签到不了。** 这一点必须在分发说明里写清楚，不能让同学以为是网络问题。

---

## 四、要真正支持 Mac，需要什么

需要先搞清楚 Mac 版 WorkBuddy 把登录态存在哪里、怎么加密。有两条路：

### 路线 A：抓真实登录后的文件（最可靠）

在任意一台装了 WorkBuddy 并登录过的 Mac 上，执行：

```bash
ls -la ~/Library/Application\ Support/ | grep -i -E "workbuddy|codebuddy"
find ~/Library/Application\ Support -iname "*workbuddy*" -maxdepth 4 2>/dev/null
```

把输出发回来，我据此定位登录态文件，再分析其加密方式。

> 不需要发文件内容，只需要**路径和文件名**，避免泄露凭据。

### 路线 B：分析 app.asar 里的登录实现

在 Mac 上执行：

```bash
cd /tmp
npx --yes @electron/asar extract /Applications/WorkBuddy.app/Contents/Resources/app.asar wb-asar
grep -rl "accessToken\|workbuddy-desktop.info" wb-asar/out 2>/dev/null | head
```

把命中的文件路径告诉我，我来分析存储逻辑。

---

## 五、Windows 版不受影响

本次所有 Mac 相关修正都是**新增分支**，Windows 侧逻辑未改动，已回归验证：

- 语法检查通过
- `--dry` 查询正常
- 重新打包 12.3 MB，`--diagnose` 退出码 0
- Release 附件正常

---

## 六、给 Mac 同学的说明（重要）

在 Mac 支持完成前，发给同学时请附上这句话：

> Mac 版目前只能打开界面，**还不能签到**。签到请用 Windows 版，或等后续更新。

仓库里的 `Mac学员使用说明.md` 已按此更新。
