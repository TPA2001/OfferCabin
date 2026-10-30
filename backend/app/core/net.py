"""客户端真实 IP 提取（限流 / IP 白名单共用）

背景：X-Forwarded-For 可被客户端随意伪造。部署链路为
「客户端 → 宿主机 nginx → 127.0.0.1:8000（容器）」，
nginx 已用 `$remote_addr` 覆盖写入 X-Real-IP、用 `$proxy_add_x_forwarded_for`
在 XFF 末尾追加真实地址，因此：

- 优先采信 X-Real-IP（由可信代理覆盖，客户端无法伪造）；
- 回退取 X-Forwarded-For 的**最后一段**（代理追加的那段），
  而不是第一段——第一段正是客户端可伪造的部分；
- 两者都没有时用 TCP 对端地址。

注意：若应用端口被直连（绕过 nginx），客户端仍可伪造转发头；
彻底消除该风险需在网络层关闭 8000/8001/8100 的公网入口。
"""
from fastapi import Request


def client_ip(request: Request) -> str:
    """解析客户端 IP，供限流与 IP 白名单使用。"""
    real = (request.headers.get("x-real-ip") or "").strip()
    if real:
        return real

    forwarded = request.headers.get("x-forwarded-for") or ""
    parts = [p.strip() for p in forwarded.split(",") if p.strip()]
    if parts:
        return parts[-1]

    return request.client.host if request.client else "unknown"