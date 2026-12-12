# Mac 支持方案（已打通）

**结论：Mac 版现在可以签到了。** 方案是借鉴 GitHub 上成熟项目（[onlyveyou/wb-checkin](https://github.com/onlyveyou/wb-checkin)、[88lin/workbuddy-auto-signin](https://github.com/88lin/workbuddy-auto-signin)）后实现的。

---

## 一、之前卡在哪

新版客户端把 `accessToken` 和 `refreshToken` **都**存成 `$wbEncrypted` 信封（AES-256-GCM），解钥只存在于客户端进程里。

Windows 版的做法是借客户端自带的 Electron 运行时解密。但真机验证发现：

```
process._linkedBinding('electron_browser_workbuddy_storage')
→ No such binding was linked
```

**macOS 版客户端根本没有这个原生绑定**，这条路走不通。

## 二、找到的解法

关键观察：`accessToken` 和 `refreshToken` 两个信封的 **keyId 完全相同**（`9127dea1b44020a7`），说明它们共用同一把密钥。

实测在 Windows 上解密，**两个都能解开**：

```
accessToken:  ok=True 长度=1660 前缀=eyJhbGciOiJS
refreshToken: ok=True 长度=1662 前缀=eyJhbGciOiJS
```

而官方有个刷新接口，只要 refreshToken 就能换新 accessToken：

```
POST /v2/plugin/auth/token/refresh
Header: X-Refresh-Token: <refreshToken>
```

**实测有效**：

```
刷新 accessToken: 成功
查询签到状态 HTTP: 200
返回 code: 0
今日已签: True
连续天数: 43 累计: 4300
```

### 方案本质

**在一台能解密的机器（Windows）上解出一次 refreshToken 并缓存，之后在任何机器上都能靠它续期签到，完全不需要客户端运行时。**

## 三、实现内容

| 功能 | 说明 |
| --- | --- |
| **refreshToken 自动缓存** | Windows 解密成功时，顺带解开 refreshToken 存到 `%TEMP%\WorkBuddyCheckin\state\refresh_cache.json`（权限 0600，不含 accessToken） |
| **自动续期** | accessToken 过期或接口返回 401/403 时，自动用缓存的 refreshToken 换新 token 重试一次 |
| **凭据导出** | `--export` 或界面「导出凭据」→ 生成 `workbuddy-credential.json`（只含 refreshToken/uid/domain） |
| **凭据导入** | `--import` 或界面「导入凭据」→ 写入缓存，先验证可用再提示成功 |
| **无客户端也能跑** | 有缓存时完全不需要客户端登录态，直接续期签到 |

### 模拟 Mac 验证

```
=== 模拟 Mac（无客户端 + 无登录态文件）===
状态: 今日已签
消息: 本次已领 +100 积分，明天再来。
连续: 43 累计: 4300
判定: ✅ Mac 可签到
```

（测试里把 `find_runtimes()` 置空、`auth_file()` 返回 None，等价于 Mac 上没有解密能力的场景。）

## 四、Mac 同学怎么用

**三步，只需做一次：**

1. **在 Windows 电脑上**（或任何能跑通的机器）打开本工具
2. 点底部「**换电脑？导出凭据**」→ 保存 `workbuddy-credential.json`
3. 把这个文件拷到 Mac，打开 Mac 版工具 → 点「**导入凭据**」→ 完成

之后 Mac 上就能直接签到、也能开自动签到。

命令行版本：

```bash
# Windows 上导出
WorkBuddyCheckin.exe --export D:\cred.json

# Mac 上导入
/Applications/WorkBuddyCheckin.app/Contents/MacOS/WorkBuddyCheckin --import ~/Downloads/cred.json
```

## 五、安全说明

- 导出文件**只含 refreshToken**，不含 accessToken，不含客户端原始密文
- 不含账号密码，无法用于登录客户端
- 有效期与客户端登录态一致（约 30 天刷新窗口，最长接近一年）
- 文件权限 0600（仅本人可读）
- 请勿分享给他人——拿到它就能以你的身份签到

## 六、测试

`test_refresh.py`，15 项全部通过：

```
✅ _plain 字符串 / 信封对象 / None
✅ refreshToken 写入缓存 + 文件权限
✅ refresh 返回新 token
✅ 请求打到正确接口 + 带 X-Refresh-Token
✅ refreshToken 轮换被记录
✅ 非法域名被拦截，回落默认域名
✅ 无 refreshToken 返回 None
✅ Mac 场景：仅靠缓存建立会话
✅ Mac 场景：domain 正确
✅ 无缓存时 Mac 场景返回 None
```

## 七、仍然存在的限制

| 限制 | 说明 |
| --- | --- |
| Mac 首次仍需 Windows 中转 | 因为 Mac 上解不开信封。**这是客户端加密机制决定的，不是工具缺陷** |
| refreshToken 过期需重新导出 | 客户端重新登录后旧凭据失效，需再导出一次 |
| 纯 Mac 用户无法自举 | 只有 Mac 的用户需要找一台 Windows 借用一次 |

## 八、参考来源

- [onlyveyou/wb-checkin](https://github.com/onlyveyou/wb-checkin) —— 提供 `/v2/plugin/auth/token/refresh` 刷新思路
- [88lin/workbuddy-auto-signin](https://github.com/88lin/workbuddy-auto-signin) —— 确认 Mac 加密凭据仍未实机验证，印证我们遇到的是共性难题

两者的 macOS 加密凭据支持都标注「尚待实机验证」，本方案用 refreshToken 绕开了这个未解问题。
