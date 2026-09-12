# 钉钉 Stream 连接测试服务

本服务是 Family OS 的接入准备，不是完整的育儿 Agent。

## 凭证

在本地编辑 `credentials.json` 的 `client_id` 和 `client_secret`。
该文件被 Git 和 Docker 构建上下文排除，通过 Compose 文件型 secret 只读挂载。
这不是磁盘加密，保管好本机文件。不要将凭证放进命令行、截图或聊天。

## 启动（在项目根目录）

```powershell
docker compose -f deploy/dingtalk/compose.yaml up -d
docker compose -f deploy/dingtalk/compose.yaml logs --tail 30 gateway
```

`STREAM_CONNECTING` 仅表示正在连接，不代表鉴权成功。以机器人实际回复为准。

## 联调

在已发布且有权限使用机器人的测试群中发送：

- `@家庭协作助手 测试连接`：回复固定连接成功提示。
- `@家庭协作助手 接入信息`：只在原会话回复当前会话 ID 和发送者 ID。

将 ID 填入 `settings.json` 的 `allowed_conversation_ids` 和 `allowed_sender_ids` 数组，然后重启 gateway。
空白名单仅用于首次测试：任何能访问此机器人的成员都可以调用这两条测试命令。
接入家庭数据之前必须完成群和成员白名单配置。

未识别命令、非文本、设备控制请求均忽略；没有 HA 凭证，也没有设备服务调用。
当前不具备语音转写、任务持久化、AI 推理或主动日报能力。

## 去重与恢复

SQLite 只保存消息 ID 哈希与时间，不保存消息正文或 sessionWebhook。
正常重复投递不会重复回复，发送失败可以重试。
发送成功但进程在去重落盘前退出时仍可能重复回复；这不是跨系统 exactly-once 保证。
回执保留七天。连接服务只运行一个副本。

## 测试与回滚

```powershell
docker run --rm --network none family-os-dingtalk-gateway python -m unittest -v test_core
```

停止服务：`docker compose -f deploy/dingtalk/compose.yaml stop gateway`。
不删除 `gateway_data` 数据卷，不改变 Home Assistant。

官方 SDK：https://github.com/open-dingtalk/dingtalk-stream-sdk-python
