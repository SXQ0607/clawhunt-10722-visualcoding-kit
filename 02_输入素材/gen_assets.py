# -*- coding: utf-8 -*-
"""生成 02_输入素材/舆情数据.js（固定种子，可复现）。运行：python gen_assets.py"""
import datetime, io, json, os, random

SEED = 20261227
random.seed(SEED)
SOURCES = ["微博", "新闻客户端", "短视频", "论坛"]
TOPICS = ["续航", "智驾", "充电", "价格", "售后"]
POS_W = ["好评", "省心", "真香", "推荐", "超出预期", "首批车主口碑"]
NEG_W = ["投诉", "异响", "延迟", "无法充电", "降价争议", "售后推诿", "冬季掉电"]
NEU_W = ["发布", "升级", "到店", "试驾", "公布", "交付", "OTA 推送"]
START = datetime.date(2026, 12, 20)


def pick(r):
    if r < 0.24:
        return "负面"
    if r < 0.68:
        return "中性"
    return "正面"


def make_row(d, senti, heat):
    """按指定情绪与热度造一条记录。"""
    src = random.choice(SOURCES)
    tp = random.choice(TOPICS)
    if senti == "负面":
        w_ = random.choice(NEG_W)
    elif senti == "正面":
        w_ = random.choice(POS_W)
    else:
        w_ = random.choice(NEU_W)
    return {
        "id": None,  # 稍后统一编号（按日期+热度排序，保证编号稳定）
        "date": d.isoformat(),
        "source": src,
        "topic": tp,
        "sentiment": senti,
        "title": "%s｜%s%s%s" % (tp, src, w_, "，引发%s讨论" % tp),
        "summary": "合成示例：用户关于「%s」的%s反馈，关键词「%s」，热度 %d。" % (tp, senti, w_, heat),
        "heat": heat,
        "keywords": [tp, w_],
    }


# 不是靠种子碰运气，而是按结构保证：
#   每天 2 条高热负面（热度 72-100）、1 条中低热负面、其余随机 → 初始态必有 14 条预警（可演示「只取前 6」），
#   且「今日」筛选下也有 2 条预警、把情绪切成「正面」后预警为空（可演示空态）。
items = []
for day in range(7):
    d = START + datetime.timedelta(days=day)
    for _ in range(2):
        items.append(make_row(d, "负面", random.randint(72, 100)))
    items.append(make_row(d, "负面", random.randint(20, 69)))
    for _ in range(random.randint(9, 14)):
        r = random.random()
        if r < 0.08:
            senti, heat = "负面", random.randint(20, 69)
        elif r < 0.60:
            senti, heat = "中性", random.randint(5, 80)
        else:
            senti, heat = "正面", random.randint(8, 92)
        items.append(make_row(d, senti, heat))
    # 当天内部按热度降序排，再统一编号，让「明细表按热度降序」读起来自然
    items.sort(key=lambda x: (x["date"], -x["heat"]), reverse=False)
for i, x in enumerate(items, 1):
    x["id"] = "OP%04d" % i


here = os.path.dirname(os.path.abspath(__file__))
io.open(os.path.join(here, "舆情数据.js"), "w", encoding="utf-8", newline="\n").write(
    "window.PUBLIC_OPINION_DATA = " + json.dumps(items, ensure_ascii=False, indent=1) + ";\n")
print("rows", len(items))
