# 家庭协作后端 v0.1

部署：FastAPI + SQLAlchemy + Alembic + PostgreSQL 17，独立 worker 每 30 秒更新临时规则到期和任务超期状态。钉钉 Stream 网关通过内部网络调用 API。

## 在钉钉使用

群内 @ 机器人发送 `帮助`，再依次发送：

1. `家庭信息`：查看孩子名称与成员。
2. `记录事件 二宝 | 午睡 | 今天中午没睡着`：获得待确认的 E 编号。
3. `确认事件 E编号`：替换成实际返回编号，仅报告人可确认。
4. `生成待办 E编号 | 晚上确认作息 | 24`：获得 T 编号，24 表示小时。
5. `今日待办`，然后 `完成任务 T编号`。

长期规则先提交 `规则草案 P1 | 二宝 | 午睡 | 家庭商定的要求`，两位不同决策成员分别发送 `批准规则 R编号` 后生效。当前仅初始化一个管理员，因此长期规则和 P0 暂留待审批，下一步应登记另一位家长并加入钉钉白名单。不要用同一人的第二账号替代另一位家长。

已生效的 P0/P1 规则与事件的孩子、主题精确匹配时，确认事件自动生成任务；未匹配不自动生成。P2 仅记录。临时 P1 到期失效，不能覆盖 P0。

## 运维

工作目录 `G:\projects\home_improvement`：

```powershell
docker compose -f deploy/backend/compose.yaml up -d api worker
docker compose -f deploy/backend/compose.yaml --profile test run --rm test
docker run --rm --network none family-os-dingtalk-gateway:latest python -m unittest -q test_core test_business
Invoke-RestMethod http://127.0.0.1:18080/health
```

18080 仅为本机 API，不是网页界面。数据库不发布主机端口。凭据在 `secrets/`，请随数据单独保管，勿提交 Git。测试固定使用独立 `family_os_test` 数据库并清空其中测试表，禁止改为生产库。

初始备份 `backups/core-v1.dump` 已恢复至独立 `family_os_restore_v1` 验证。此备份不是定时备份，后续真实业务数据需另行备份。

回滚入口：`verification/core-v1/ROLLBACK.sh --test` 只测试副本；`--apply` 恢复旧网关连接测试模式并停止 API/worker，保留 PostgreSQL 数据卷。脚本会恢复本次部署前的网关配置，因此后续修改配置后应先另存再回滚。

本版没有主动提醒、日报、网页管理、成员自助加入或 Home Assistant 设备控制。现有米家配置未修改。机器人发出的回复可能被所在群成员看到，请在专用家庭群使用。

## 大模型记事（已上线）

使用 OpenCode 配置的网关，模型 `deepseek-v4-flash`。直接发送“二宝今天中午没睡着”，机器人保留原话并返回待确认 E 编号；由本人发送 `确认事件 E编号` 后确认，取消用 `取消事件 E编号`。模型仅分类，不直接确认、审批或控制设备。

自然语言原文和匹配的孩子称呼、别名及内部孩子编号会发送至已获准的外部网关；不发送钉钉账号 ID 或历史记录。明确指令不调用模型。密钥位于忽略提交的 `secrets/llm_config`，不要输出其内容。模型异常时提示重发或使用明确指令，不保存事件。

验证报告：`verification/llm-v1/VERIFICATION.txt`；回滚入口：`verification/llm-v1/ROLLBACK.sh`。

## 对话 + Skills v1（已获授权并上线）

新增 4 份运行时 SKILL.md 和 15 个类型化工具：

- `family-events`：记录、确认、取消、更正未确认事件。
- `family-tasks`：查询、新建待办、事件跟进、完成任务。
- `family-rules`：查询、提出、修订、批准规则及临时 P1。
- `family-overview`：家庭信息和今日记录。

实现位置：`backend/skills/*/SKILL.md`、`backend/app/skills.py`、`backend/app/assistant.py`。文档会在运行时加载到模型指令；JSON Schema 注册工具，后端实际执行，不是只写提示词。

上下文按家庭和成员隔离，最多 6 轮；闲置 30 分钟后不再使用，待执行确认 15 分钟过期。`清空对话`清除本人短期上下文，不删除业务记录。对话存储在 PostgreSQL，可跨容器重启。用户点击或发送确认仅代表当前账号的操作，不能替另一位成员批准。

自然语句示例：`你好，你能帮我什么`、`记一下刚才的情况`、`今天有哪些待办`、`给二宝建个24小时内准备用品的待办`。写操作先给预览，用户说`确认`才执行。事件记录先暂存待确认，更正后仍需确认。一次最多一个操作，不静默批量执行。

扩展模式将最近对话与本次工具查询结果发给已配置网关，用户已明确授权。当前主 compose 启用 `ASSISTANT_ENABLED=1`。`verification/skills-v1/paused.yaml` 仅为保留的暂停开关，不是当前部署配置。

测试：后端及网关回归测试均通过，具体数量和结果见 `verification/skills-v1/VERIFICATION.txt`；四个 Skills 通过 quick_validate。真实模型的聊天、记事、确认和待办示例链路在独立演练家庭通过，测试事务全部回滚。每轮可先做最多两次查询，再提出一次写操作；查询不等于已经创建或完成任务。

网关不是 OpenCode 程序依赖：系统直接读取自己保存的接口配置。当前只是复用 OpenCode 中的兼容 API 地址和密钥；更换 `secrets/llm_config` 中的 `base_url`、`model`、`api_key` 后可改接兼容接口，需要重新验证工具调用协议。OpenCode 原配置后续变更不会自动同步到这里。

回滚：`verification/skills-v1/ROLLBACK.sh --test` 使用副本和独立测试库；`--apply` 恢复旧的单条模型解析服务，保留新增对话表及所有数据。回滚镜像添加了 002 迁移识别文件，避免旧镜像因不认识新迁移版本而启动失败。后续有其他修改时请先保存最新配置再使用。
# 成员自助申请与管理员私聊审批

已绑定钉钉群中的新成员 @机器人发送 `申请加入 妈妈`，系统从回调取得账号 ID。重复申请只返回原申请状态，不重复排队通知。未批准账号仅可提交申请或查询自己的 `申请状态`。

管理员会收到机器人单聊通知，内含 J 编号。可以直接在单聊回复：

```text
入群申请
批准加入 J1 | 家长
批准加入 J1 | 照护者
拒绝加入 J1
```

编号以实际通知为准。家长有规则投票资格，照护者没有；均不会成为管理员。群内也可 @机器人执行这些审批指令。单聊当前仅开放审批指令，不自动绑定为家庭业务会话。群内自然语言审批使用 join_list / join_approve / join_reject Skills，写操作先预览确认。

批准后网关实时查询数据库成员权限，无需改 settings.json；群白名单保留。管理员私聊通知使用已配置管理员账号白名单，独立于待办提醒开关。工作队列每 30 秒检查一次；明确连接失败或限流最多尝试 3 次，结果不确定则标记 unknown，不盲目重发。`入群申请` 显示通知状态；API 接受不等于用户实际收到。

拒绝后再次申请仍返回原拒绝状态；停用账号不自动重新激活。称呼由申请者自填，管理员应结合群内申请编号核对身份后批准。
