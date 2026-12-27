# 舆情监测看板 · Visual Coding 题包（数据看板 · 专家）

一道完整的「舆情监测·数据看板·专家」Visual Coding 题：原始需求、输入素材、参考成品、验收 rubric 四部分齐全，附验证脚本与证据。

## 目录
```
01_原始需求.md            v1/v2/v3 三轮需求演进，R1..R12
02_输入素材/
  舆情数据.js             合成舆情明细 100 条
  字段说明.md
  gen_assets.py           数据生成器（固定种子 20261227，可复现）
03_参考成品/
  index.html              零依赖看板（唯一入口）
  README.md               运行方法 + R1..R12 逐条对照表
04_验收rubric.md          视觉/功能/定量/需求完整度，14 条是/否
verify.py                 一键校验：manifest、四部分、rubric、SOURCES、浏览器实跑
manifest.json             全部交付文件的 SHA-256
VERIFICATION.md           实跑结果（由 verify.py 生成）
uniqueness_check.md       选题查重说明
SOURCES.md                来源与授权
```

## 运行
```bash
python -m http.server 8080
# 打开 http://127.0.0.1:8080/03_参考成品/
```
构建：无需构建（单文件零依赖，见 `03_参考成品/README.md` §构建说明）。
题目来源与授权：见 `SOURCES.md`（原创合成；非真实委托脱敏）。

## 验证
```bash
python verify.py            # 静态校验（manifest / 四部分 / rubric / SOURCES）
python verify.py --run      # 浏览器实跑 14 条 rubric（需要本机 Chrome 或 Edge）
```
