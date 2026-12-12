# WorkBuddy 签到助手 · macOS 使用说明

> ⚠️ **Mac 版正在适配中。**
> 程序能正常打开，也会**自动扫描**你电脑上的 WorkBuddy 数据目录。如果仍提示「本机没有找到 WorkBuddy 登录态」，
> 请按下面「把诊断结果发给我」操作，我据此完成适配。

一个只管 WorkBuddy 签到的小工具，**不用打开 WorkBuddy 客户端**就能领取每天积分。

## 安装

1. 下载 `WorkBuddyCheckin-macOS.zip`，双击解压。
2. 把解压出来的 `WorkBuddyCheckin.app` 拖到「应用程序」文件夹。
3. **首次打开**：在 app 上**右键 → 打开**，弹窗里再点「打开」。
   （个人打包、没有苹果开发者签名，直接双击会被系统拦下，这一步只需要做一次。）

## 使用前

请先打开一次 WorkBuddy 并完成登录，然后**退出 WorkBuddy**（避免文件被占用）。

## 使用

1. 打开后会自动查询今天的签到状态。
2. 显示「今天还没签到」就点「立即签到」；显示「今日已签到」就不用管了。
3. 想每天自动签到，把窗口底部「每天自动签到」的开关打开。

---

## 把诊断结果发给我（签到失败时）

程序会自动扫描，**不需要你手动找文件**。只要跑一条命令，把输出复制发我。

打开「终端」（Command + 空格 → 输入「终端」→ 回车），粘贴这一行：

```bash
/Applications/WorkBuddyCheckin.app/Contents/MacOS/WorkBuddyCheckin --diagnose
```

### 如果提示「No such file or directory」

说明 app 不在「应用程序」里。先找一下它在哪：

```bash
find /Applications ~/Applications ~/Desktop -maxdepth 2 -name "WorkBuddyCheckin.app" 2>/dev/null
```

把显示出来的路径后面接上 `/Contents/MacOS/WorkBuddyCheckin --diagnose`，再跑一次。

### 输出大概长这样

**只包含路径和文件名，不含密码或令牌**：

```
=== 登录态探测 ===
已知候选位置：
  [已找到] /Users/xxx/Library/Application Support/WorkBuddy/Data/Public/auth/workbuddy-desktop.info
模糊搜索结果：
  [命中] /Users/xxx/Library/Application Support/.../workbuddy-desktop.info  (11903 字节)

=== 客户端数据目录内容 ===
/Users/xxx/Library/Application Support/CodeBuddyExtension/
    Data/Public/auth/workbuddy-desktop.info  (11903 字节)
/Users/xxx/Library/Application Support/WorkBuddy/
    （空目录，或没有读取权限）
/Users/xxx/Library/Application Support/com.tencent.workbuddy.mac/
    ...

=== 客户端程序 ===
  /Applications/WorkBuddy.app/Contents/MacOS/Electron

=== 签到状态 ===
需要处理 · 本机没有找到 WorkBuddy 登录态
```

**把「登录态探测」「客户端数据目录内容」「客户端程序」三段完整复制发我即可。**

---

## 常见问题

- **提示「无法打开，因为无法验证开发者」**：在 app 上右键 → 打开 → 再点「打开」。只做一次。
- **显示「还没检测到登录」**：确认 WorkBuddy 已登录过，然后点「重新查询」。
- **显示「这次没签成」**：检查网络，或过几分钟点「重试」。
- **想彻底卸载**：关掉自动签到开关，把 app 拖到废纸篓即可，不留后台程序。

## 说明

本工具只读取你电脑上已登录的 WorkBuddy 登录态来签到，**不保存账号密码、不上传任何数据**。仅供自己在本人账号上使用。
