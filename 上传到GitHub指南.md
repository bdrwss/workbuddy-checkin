# 怎么上传到 GitHub 并自动打包出 Mac 版

这个文件夹已经是一个完整的 git 仓库（已有 2 次提交），你只需要把它推到自己的 GitHub 仓库，GitHub 就会在苹果官方机器上自动打包 Mac 版和 Windows 版。

---

## 一、在 GitHub 建一个空仓库

1. 打开 https://github.com/new
2. 仓库名填 `workbuddy-checkin`（随便，建议英文）
3. **不要**勾选 Add a README / .gitignore / license（保持空仓库）
4. 点 Create repository

创建后页面会显示仓库地址，形如：
`https://github.com/你的用户名/workbuddy-checkin.git`

---

## 二、把本地仓库推上去

在 `wb-checkin` 文件夹里打开 PowerShell（或 Git Bash），执行：

```powershell
cd C:\Users\ASUS\Documents\MOREN\qiandao\wb-checkin

git remote add origin https://github.com/你的用户名/workbuddy-checkin.git
git push -u origin main
```

> 第一次 push 会要求登录。GitHub 现在**不支持密码**，要用 Personal Access Token：
> GitHub → 右上头像 → Settings → Developer settings → Personal access tokens → Tokens (classic) → Generate new token，勾选 `repo` 权限，生成后复制那串 token，**粘贴到密码位置**。

---

## 三、让它开始打包

推上去后，GitHub 会自动触发一次打包（因为 push 到 main）。看进度：

1. 打开你的仓库 → 顶部 **Actions** 标签
2. 左侧选 **Build WorkBuddy Checkin**
3. 会看到两个任务在跑：
   - `macOS 版（Universal，Intel + Apple Silicon）` ← 苹果机器上打，约 3~5 分钟
   - `Windows 版（单文件 EXE）` ← 约 2~3 分钟

两个都变绿勾后就打包好了。

### 下载产物

点进任意一次运行 → 页面底部 **Artifacts** 区域 → 下载：

- `WorkBuddy-Checkin-macOS` → 解压得到 `WorkBuddy签到助手-macOS.zip`
- `WorkBuddy-Checkin-Windows` → 解压得到 `WorkBuddy签到助手-Windows.zip`

> Artifacts 里的 zip 是打包好的压缩包；再解压一次才是 .app / .exe。

---

## 四、以后更新版本

改完代码后：

```powershell
git add -A
git commit -m "说明改了什么"
git push
```

会自动重新打包。

### 想直接发下载链接给同学（推荐）

打一个 tag，GitHub 会自动创建 Release，同学直接点链接下载，不用登录 GitHub：

```powershell
git tag v1.0.0
git push --tags
```

然后仓库右侧 **Releases** 就会出现 `v1.0.0`，里面挂着两个平台的 zip。

---

## 五、同学拿到 Mac 版怎么用

1. 下载 `WorkBuddy签到助手-macOS.zip`，双击解压
2. 把 `WorkBuddy签到助手.app` 拖进「应用程序」
3. **首次打开**：在 .app 上**右键 → 打开** → 弹窗里再点「打开」
   （个人打包没有苹果签名，直接双击会被拦，这一步只需做一次）
4. 先打开一次 WorkBuddy 登录，再打开本工具

完整说明见仓库里的 `Mac学员使用说明.md`。

---

## 六、常见问题

**Q：为什么 Mac 版要右键打开，不能直接双击？**
A：因为没买苹果开发者证书（一年 99 美元）做签名公证。右键 → 打开是苹果官方允许的临时放行方式，做一次就好。

**Q：Mac 版能同时支持 Intel 和 M 芯片吗？**
A：能。CI 里用了 `--target-arch universal2`，一个 .app 两种芯片都能跑。

**Q：打包失败怎么办？**
A：点进 Actions 里失败的那个任务，展开红色的步骤看报错。最常见的两个：
- `pyinstaller` 找不到 → 检查 `安装打包依赖` 那步
- 中文文件名问题 → 本仓库已在 CI 里处理，若仍有问题把报错发我

**Q：Mac 上签到失败，怎么排查？**
A：让同学在「终端」执行：

```bash
/Applications/WorkBuddy签到助手.app/Contents/MacOS/WorkBuddy签到助手 --diagnose
```

把输出发给我。它会打印系统版本、登录态候选路径、客户端程序位置——**不联网、不签到、不含密码**。

---

## 七、当前状态说明

- ✅ Windows 版：本机已实测通过（打包、查询、签到、静默模式、诊断）
- ⚠️ macOS 版：代码已按 macOS 规范适配（苹方字体、`~/Library/Application Support` 登录态路径、`/Applications/*.app` 运行时查找、launchd 定时任务），但**我无法在 Windows 上实测**。CI 里有自检步骤会确认 .app 能启动；真正的签到需要在 Mac 上跑一次才算验证完成。如果 Mac 上读不到登录态，用 `--diagnose` 把输出发我，我按实际路径修。
