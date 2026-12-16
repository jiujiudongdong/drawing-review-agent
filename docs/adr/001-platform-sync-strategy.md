# ADR-001 · 平台层为什么选直接复制而非 submodule

**日期**：2026-12-14
**状态**：采纳

## 背景

本项目（drawing-review-agent）与 dispatch-agent 共享 agentkit/ 平台层代码。需要在 git submodule / editable 依赖 / 直接复制三选一中做决定。

## 决策

**选 C：直接复制，保留来源注释**。

每个文件头部加：
```
# 来源：dispatch-agent/agentkit/xxx.py
# 复用方式：直接复制（见 README）
```

## 理由

| 方案 | 评估 |
|------|------|
| A. git submodule | 绑死远端仓库可达性；clone 后还要 `git submodule update --init`；CI 必须配置 token |
| B. editable 依赖 | 绑死相对路径 `../dispatch-agent/`；换机器路径不同就 import 失败；沙箱 pip 受限也不能安装 |
| C. 直接复制 | 无外部依赖；import 直接可用；来源注释保证可追溯 |

## 后果

- dispatch-agent 侧如果改了 agentkit/，本仓库**不会**自动同步，需要手动 diff + 合并。
- 在 agentkit/common/config.py 做追加式适配（加 `image_max_side` / `ocr_conf_threshold`）时**不修改既有字段**。
- README "平台层来源与复用方式" 章节列出全部复制文件清单。
