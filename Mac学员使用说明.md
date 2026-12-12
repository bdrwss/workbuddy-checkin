# WorkBuddy 签到助手 · macOS 使用说明

> ⚠️ **Mac 版正在适配中。**
> 程序可以正常打开，但读取登录态可能失败，会提示「本机没有找到 WorkBuddy 登录态」。
> 如果你遇到这个提示，请按下面「帮我收集信息」一节操作，把结果发回来，我据此完成适配。

一个只管 WorkBuddy 签到的小工具，**不用打开 WorkBuddy 客户端**就能领取每天积分。

## 安装

1. 下载 `WorkBuddyCheckin-macOS.zip`，双击解压。
2. 把解压出来的 `WorkBuddyCheckin.app` 拖到「应用程序」文件夹。
3. **首次打开**：在 app 上**右键 → 打开**，弹窗里再点「打开」。
   （因为个人打包、没有苹果开发者签名，直接双击会被系统拦下，这一步只需要做一次。）

## 使用前

请先打开一次 WorkBuddy 并完成登录。

## 使用

1. 打开后会自动查询今天的签到状态。
2. 显示「今天还没签到」就点「立即签到」；显示「今日已签到」就不用管了。
3. 想每天自动签到，把窗口底部「每天自动签到」的开关打开。

---

## 帮我收集信息（只在签到失败时需要）

程序会自动扫描你电脑上所有可能的位置，不需要你手动找。两条命令任选一条：

**方式 A：直接跑诊断命令**

打开「终端」（Command + 空格，输入 终端），粘贴这一行回车：

```bash
/Applications/WorkBuddyCheckin.app/Contents/MacOS/WorkBuddyCheckin --diagnose
```

**方式 B：如果上一条提示找不到文件**，先找到 app 的实际位置，再跑：

```bash
find /Applications ~/Applications -maxdepth 2 -name "WorkBuddyCheckin.app" 2>/dev/null
```

然后把输出里显示的那个路径替换进下面这条（注意 `Contents/MacOS/WorkBuddyCheckin` 要接在后面）：

```bash
"<上一步显示的路径>/Contents/MacOS/WorkBuddyCheckin" --diagnose
```

### 把这段输出发给我

输出大概长这样，**只包含路径和文件名，不含密码或令牌**：

```
=== 登录态探测 ===
已知候选位置：
  [未找到] /Users/xxx/Library/Application Support/WorkBuddy/...
模糊搜索结果：
  [命中] /Users/xxx/Library/Application Support/.../workbuddy-desktop.info  (12345 字节)
  （或：没有找到任何疑似登录态文件）
```

把「登录态探测」和「客户端程序」两段完整复制发我即可。

---

## 常见问题

- **提示「无法打开，因为无法验证开发者」**：在 app 上右键 → 打开 → 再点「打开」。只做一次。
- **显示「还没检测到登录」**：先打开一次 WorkBuddy 完成登录，再点「重新查询」。
- **显示「这次没签成」**：检查网络，或过几分钟点「重试」。
- **想彻底卸载**：关掉自动签到开关，把 app 拖到废纸篓即可，不留后台程序。

## 说明

本工具只读取你电脑上已登录的 WorkBuddy 登录态来签到，**不保存账号密码、不上传任何数据**。仅供自己在本人账号上使用。
