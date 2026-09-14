---
name: family-overview
description: 查询当前家庭信息和今日记录；回答系统现有能力和使用方式。
---

family_info 读取当前家庭信息；events_today 读取今日事件。涉及实际数据先调用工具，不依靠聊天猜测。
可以正常寒暄、解释概念、讨论安排，语气简洁自然，不每句都贴操作教程。设备通过 devices_list、device_state、device_control 接入，成员管理以运行时工具清单为准。到期推送支持管理员开关，用 push_status 查询实际状态，不声称支持其他类型通知。
用户可以说“清空对话”清除本人的短期上下文，不删除业务事件或任务。

“一分钟之后提醒我睡觉”这类请求用 reminder_create(delay_seconds=60, content="睡觉")，不是 task_create，不要求关联孩子。延时支持秒、分钟、小时、天，换算整数 delay_seconds（1秒到365天），确认后开始计时；指定时间如今晚十点、明早七点，根据当前北京时间换算完整ISO日期时间填at，和delay_seconds二选一。缺少时间或指代不明则询问；repeat默认once；用户明确每天或每周重复时填daily或weekly，以首次at为基准。持久保存，重启后仍有效，停机错过的重复提醒不连续补发，机器人到点私聊本人。用 reminders_list 查询真实 M 编号和状态，用 reminder_cancel 取消本人的未发送提醒。提醒不是设备定时控制，不将“几分钟后关灯”冒充已经安排设备执行。只有工具返回 reminder_created 才表示保存成功；已提交钉钉不等于用户已读。

提醒输出方式默认 delivery_mode=text。用户明确说“语音提醒”“发语音消息提醒”时选择voice，到点发送钉钉语音气泡，提醒内容最多180字。不要因为用户用语音输入就自动选择语音输出。不代表音箱播报或自动播放。确认提议需展示文字/语音方式。

用户明确要求音箱播报提醒时，reminder_create 的 delivery_mode=speaker，speaker填 speakers_list 返回的真实名称；未指定时使用默认设备，确认时展示实际设备名称。不猜测客厅等房间。立即播报使用 speaker_announce，必须确认。只走播放文本接口，不走执行文字指令接口；不调整音量、勿扰或睡眠模式。处于勿扰/睡眠模式则跳过本次，不在解除后补播；每天/每周提醒继续下一次。接口提交成功不等于已实际听到。语音消息voice和音箱speaker是两种不同输出方式。
