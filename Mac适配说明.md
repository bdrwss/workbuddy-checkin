# Mac 适配说明与当前限制

本文记录用 GitHub Actions 真机验证后得到的**事实结论**，以及 Mac 版当前的真实状态。

---

## 零、最新进展：已改为全盘自动扫描

**不需要同学手动跑任何命令了。** 程序会自己遍历以下目录找登录态：

- macOS：`~/Library/Application Support`、`~/Library/Preferences`、`~/Library/Caches`、`~/.config`
- Windows：`%LOCALAPPDATA%`、`%APPDATA%`、`~/.workbuddy`

匹配规则（不写死文件名，客户端换名字也能自适应）：

- 路径里带 `workbuddy` / `codebuddy`
- 文件名以 `workbuddy-desktop.info` / `desktop.info` / `auth.json` / `session.enc` 结尾

**性能处理**：扫描一次约 1.7 秒，结果缓存 30 秒；**已知路径命中时完全跳过扫描（0 毫秒）**，不影响日常签到速度。

诊断输出已改成分三段，直接列出命中的文件与大小：

```
=== 登录态探测 ===
已知候选位置：
  [已找到] /Users/xxx/Library/Application Support/.../workbuddy-desktop.info
模糊搜索结果：
  [命中] /Users/xxx/Library/Application Support/.../workbuddy-desktop.info  (11903 字节)

=== 客户端程序 ===
  /Applications/WorkBuddy.app/Contents/MacOS/Electron

=== 签到状态 ===
今日已签 · 本次已领 +100 积分，明天再来。
```

CI 中已加「造一个模拟登录态文件，确认能被扫到」的测试，确保扫描逻辑在 macOS 上真实有效。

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

程序现在会自动扫描并报告找到的文件。所以只需要**让同学在 Mac 上跑一次诊断**，把输出发回来即可：

```bash
/Applications/WorkBuddyCheckin.app/Contents/MacOS/WorkBuddyCheckin --diagnose
```

把「登录态探测」和「客户端程序」两段发回来。**只含路径，不含密码或令牌。**

拿到真实路径后，需要判断两件事：

1. **文件格式是否与 Windows 一致**（是不是 `$wbEncrypted` 信封 + AES-256-GCM）
2. **如果不是，Mac 版用什么方式解密**

⚠️ 注意：前面的真机验证已确认 **Mac 客户端没有 Windows 版依赖的 `electron_browser_workbuddy_storage` 原生绑定**。所以即使找到文件，解密方案也很可能需要重写，不能保证一次成功。

### 备选路线：分析 app.asar 里的登录实现

如果自动扫描扫不到（说明存储方式完全不同），在 Mac 上执行：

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
