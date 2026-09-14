# 家庭协作助手（Family OS）

钉钉群聊与机器人单聊共用的家庭协作后端，包含自然语言对话、家庭记事、待办、规则审批、成员加入、提醒和管理员设备控制入口。

## 目录

- `backend/app`：FastAPI、工作流、角色权限及 Home Assistant 设备接口。
- `backend/tests`：独立 PostgreSQL 测试库上的回归测试。
- `backend/skills`：运行时业务工具说明。
- `deploy/backend`：数据库、API、worker 的 Compose 配置。
- `deploy/dingtalk`：Stream 网关、测试和单聊使用说明。
- `deploy/home-assistant/compose.yaml`：Home Assistant 容器配置。
- `deploy/voice-probe`：独立的小爱文字接收试验，不作为设备控制鉴权入口。

## 使用

### 家庭生活首页「在一起」

启动后打开 http://127.0.0.1:18080/ ，无需密码即可查看天气、课表和真实待办。首页为只读页面，保留原有温馨主题与自动同步。点击“管理后台”进入 http://127.0.0.1:18080/admin ，验证独立管理员密码后才显示新增、编辑与标记完成操作；退出管理后回到免密码首页。与钉钉共用真实待办数据，不使用钉钉服务密钥登录。

- 奶油暖绿风格，早晨、午后、傍晚、夜间自动切换问候与配色；雨雪天气叠加轻柔氛围，支持手机和减少动态效果偏好。
- 在“生活设置”中查找并选择城市，显示当前温度、体感、全天高低温、降雨概率及穿衣雨具参考。城市时区决定首页日期、课表和截止时间；未设置时使用北京时间。
- 每周课表由管理员录入，支持孩子、星期、时间、课程和准备事项；没有课表或天气获取失败时明确显示空状态，不生成虚构安排。
- 查看今天到期及逾期待办、未来待办、已完成事项；按负责人筛选，新增和标记完成。当前列表最多显示最近截止的1000项，超过时提示统计范围。
- 登录密码存于 `deploy/backend/secrets/dashboard_password`（至少16字符，推荐随机生成），首次部署需创建该文件。当前安装已生成独立随机密码。浏览器仅保留8小时 HttpOnly 会话，不保存密码；更换密码并重建 API 容器可使旧会话失效。
- 日常首页可查看本实例各家庭的安排；该密码仅授予管理后台的管理权限，仅交给本机家庭管理员。写入审计采用 `dashboard_*` 操作类型，`actor_id=NULL` 表示网页管理员，不冒充钉钉成员。保留原有本机端口绑定；不要把此入口直接暴露到公网。
- 天气与城市检索使用 [Open-Meteo](https://open-meteo.com/en/docs)，仅发送查询城市或经纬度，不发送家庭姓名、课表和待办。天气缓存10分钟，失败时自动重试。页面每分钟自动同步一次，不强行刷新正在编辑的内容。

更新部署：`docker compose -f deploy/backend/compose.yaml up -d --build api`。新增迁移005仅增加首页设置表，不改原有待办结构。

群内 @机器人，或直接单聊机器人发送“你好”“帮助”“家庭信息”“今日待办”。自然语言写操作按回复提示确认。单聊和群聊保留相同的成员角色权限；多个家庭时使用“家庭 F编号 | 指令”。同一成员在同一家庭的群聊、单聊共享短期上下文。

管理员设备指令：“设备列表”“打开客厅灯”“关闭客厅灯”“设备状态客厅灯”。支持手机语音输入转文字，不直接识别音频附件。灯具和风扇控制需要另行配置 Home Assistant 地址、实体名称和令牌；仅部署代码不会自动完成设备接入。

## 首次部署

需要 Docker Compose。仓库不包含运行凭据、实际家庭账号配置、数据库备份、个人家庭文档或本机验证记录。

1. 将 `deploy/backend/bootstrap.example.json` 复制为 `bootstrap.json`，填写家庭群 ID 和管理员账号 ID。
2. 将 `deploy/dingtalk/settings.example.json` 复制为 `settings.json`，填写同一群和管理员 ID。
3. 将 `deploy/dingtalk/credentials.example.json` 复制为 `credentials.json`，填写钉钉机器人应用凭据。
4. 创建 `deploy/backend/secrets/`，分别写入随机的 `db_admin_password`、`db_password`、`service_key`（服务密钥至少 32 字符），并依据 `llm_config.example.json` 创建 `secrets/llm_config`。
5. 启动后端，再启动网关：

```sh
docker compose -f deploy/backend/compose.yaml up -d --build
docker compose -f deploy/dingtalk/compose.yaml up -d --build
```

API 仅绑定本机 `127.0.0.1:18080`；钉钉通过 Stream 建立连接，不需要向公网开放 API 或 Home Assistant。

设备接入见 `deploy/backend/ADMIN_VOICE.md`；单聊行为见 `deploy/dingtalk/PRIVATE_CHAT.md`。`deploy/backend/README.md` 保留早期版本记录，当前行为以本文件、单聊说明及源码为准。

## 测试

```sh
docker compose -f deploy/backend/compose.yaml --profile test run --rm test
docker run --rm --network none family-os-dingtalk-gateway:latest python -m unittest -q test_core test_business
```

后端测试会重置独立的 `family_os_test` 测试库，必须保留该名称及测试保护检查。当前单聊版本验证：后端 115 项、网关 31 项测试通过。

## 本地数据

真实账号、访问令牌、运行数据和备份仅保存在本机被忽略的路径中。Home Assistant 数据位于独立 Docker 数据卷；小米集成的本地第三方源码不纳入此仓库，需在 Home Assistant 中另行安装和配置。
