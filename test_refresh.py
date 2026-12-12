"""模拟测试：验证 refresh_token 兜底方案。

场景：accessToken 是加密信封（解不开），但 refreshToken 是明文。
预期：走 /v2/plugin/auth/token/refresh 换到新 token，签到成功。

只做单元级验证（不打真实接口），不涉及任何账号。
"""
import json
import sys
from pathlib import Path

# Windows CI 默认 cp1252，打印中文与 ✅ 会抛 UnicodeEncodeError
for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

sys.path.insert(0, str(Path(__file__).parent))

import app

failures = []


def check(name, cond, detail=""):
    if cond:
        print(f"✅ {name}")
    else:
        print(f"❌ {name}  {detail}")
        failures.append(name)


# 1. _plain 只认字符串，信封对象返回空
check("_plain 字符串", app._plain("abc") == "abc")
check("_plain 信封对象返回空", app._plain({"$wbEncrypted": 1, "envelope": "xx"}) == "")
check("_plain None", app._plain(None) == "")

# 2. 缓存读写
app._REFRESH_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
app._remember_refresh_token({}, "RT-TEST-123")
cached = app._load_refresh_cache()
check("refreshToken 写入缓存", cached.get("refresh_token") == "RT-TEST-123", str(cached))
check("缓存文件权限存在", app._REFRESH_CACHE_FILE.is_file())

# 3. 域名白名单：非法域名应回落到默认
import unittest.mock as mock


def fake_urlopen(req, timeout=None):
    url = req.full_url if hasattr(req, "full_url") else str(req)
    headers = dict(getattr(req, "headers", {}) or {})
    # urllib 会把 header 名首字母大写，统一小写比较
    low = {k.lower(): v for k, v in headers.items()}
    captured = {
        "url": url,
        "refresh": low.get("x-refresh-token"),
        "domain": low.get("x-domain"),
    }
    fake_urlopen.captured = captured

    class Resp:
        status = 200

        def read(self):
            return json.dumps({
                "code": 0,
                "data": {"accessToken": "NEW-AT-999", "refreshToken": "RT-ROTATED"},
            }).encode()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    return Resp()


with mock.patch("urllib.request.urlopen", fake_urlopen):
    info = {"auth": {"domain": "www.workbuddy.cn"}, "account": {"uid": "u1"}}
    auth = {"domain": "www.workbuddy.cn"}
    result = app._refresh_token_from_info(info, auth)

check("refresh 返回新 token", result is not None and result[0] == "NEW-AT-999", str(result))
check("refresh 请求打到正确接口",
      "/v2/plugin/auth/token/refresh" in (fake_urlopen.captured or {}).get("url", ""),
      str(fake_urlopen.captured))
check("refresh 带上 X-Refresh-Token",
      (fake_urlopen.captured or {}).get("refresh") == "RT-TEST-123",
      str(fake_urlopen.captured))
check("refreshToken 轮换被记录", (result or ("", ""))[1] == "RT-ROTATED")

# 4. 非法域名不允许发请求到任意主机
with mock.patch("urllib.request.urlopen", fake_urlopen):
    info = {"auth": {"domain": "evil.example.com"}, "account": {"uid": "u1"}}
    auth = {"domain": "evil.example.com"}
    app._refresh_token_from_info(info, auth)
    used = (fake_urlopen.captured or {}).get("url", "")
check("非法域名被拦截，回落默认域名", "evil.example.com" not in used, used)
check("回落域名正确", "www.workbuddy.cn" in used, used)

# 5. 没有任何 refreshToken 时应返回 None
app._REFRESH_CACHE_FILE.unlink(missing_ok=True)
check("无 refreshToken 返回 None",
      app._refresh_token_from_info({"auth": {}, "account": {}}, {}) is None)

# 6. 跨平台：模拟 Mac（无客户端、无登录态），仅靠缓存建立会话
app._remember_refresh_token({"account": {"uid": "u-mac"}}, "RT-CACHE-ONLY")
original_runtimes = app.find_runtimes
original_auth = app.auth_file
original_is_mac = app.IS_MAC
try:
    app.find_runtimes = lambda: []
    app.auth_file = lambda: None
    app.IS_MAC = True
    with mock.patch("urllib.request.urlopen", fake_urlopen):
        session = app._session_from_cache()
    check("Mac 场景：仅靠缓存建立会话",
          session is not None and session.token == "NEW-AT-999",
          str(session))
    check("Mac 场景：domain 正确", session is not None and session.domain == "www.workbuddy.cn")
finally:
    app.find_runtimes = original_runtimes
    app.auth_file = original_auth
    app.IS_MAC = original_is_mac

# 7. 缓存为空时 Mac 场景应返回 None
app._REFRESH_CACHE_FILE.unlink(missing_ok=True)
check("无缓存时 Mac 场景返回 None", app._session_from_cache() is None)

print()
if failures:
    print(f"❌ {len(failures)} 项失败：{failures}")
    sys.exit(1)
print("✅ 全部通过")
