"""Conservative local extraction; preserve the report verbatim, never infer a fact."""
import re


def extract(report, children):
    if len(report) > 1000:
        return None, '这条描述较长，请拆成每条不超过 1000 字的单个事件。'
    # Questions, requests and hypothetical statements are not observed events.
    if re.search(r'[?？]|是否|怎么|如何|为什么|怎么办|要不要|能不能|如果|假如|可能|也许|应该|明天|后天|下周|提醒|帮我|请|打开|关闭|批准|确认|取消|完成|规则|待办', report):
        return None, '这句话包含提问、计划或操作意图，未保存事件。请描述已经观察到的情况；操作请发送“帮助”查看指令。'
    matched = [c for c in children if any(name and name in report for name in [c.name, *c.aliases])]
    if len(matched) != 1:
        return None, '请在一句话里写明一个孩子的名称和具体情况，例如“二宝今天中午没睡着”；涉及多个孩子请分开发送。'
    if re.search(r'不负责|懒|故意|讨厌|没用|自私|不听话', report):
        return None, '请改写为具体发生的行为或观察结果，不评价人的动机或性格。原句未保存。'
    sleep = bool(re.search(r'睡|入眠|醒', report))
    topics = []
    if sleep:
        topics.append('午睡' if re.search(r'中午|午睡|午觉|午休', report) else '睡眠')
    if re.search(r'吃|喝|饭|奶|辅食|饮水', report): topics.append('饮食')
    if re.search(r'便便|大便|小便|尿|排便', report): topics.append('排便')
    if re.search(r'体温|发烧|发热|咳嗽|呕吐|摔|磕|疼|痛|出血', report): topics.append('身体状况')
    if len(topics) != 1:
        return None, '暂未识别到单一明确主题，请分条描述，或发送“记录事件 孩子名称 | 主题 | 原始描述”。原句未保存。'
    return (matched[0], topics[0], report), None
