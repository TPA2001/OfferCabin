# OfferCabin 文档中心

> 文档按「谁在什么场景下读」组织。从任一文档出发，都能在本页找到去向。
> 项目总览见根目录 [README.md](../README.md)。

---

## 📁 目录结构

```
docs/
├── product/    产品与需求（PRD、功能设计）
├── tech/       技术架构（架构设计、模块详解、Agent 指南）
├── deploy/     部署与运维（生产部署、备案、域名/HTTPS）
├── marketing/  市场与增长（宣传文案、投放素材）
├── guide/      用户指南（产品使用教程）
├── archive/    归档（已废弃功能、过时文档，仅存档不维护）
└── shots/      产品截图（宣传/文档共用素材）
```

---

## 🚀 部署 / 运维（operate）

| 文档 | 内容 |
|---|---|
| [deploy/部署文档.md](deploy/部署文档.md) | **生产部署核心文档**：服务器布局、双容器结构、docker cp 升级流程、备份、一键核对清单 |
| [deploy/ICP备案信息准备.md](deploy/ICP备案信息准备.md) | ICP 备案材料与流程记录 |
| [deploy/web-deployment-analysis.html](deploy/web-deployment-analysis.html) | 部署方案选型分析（决策存档） |

> ⚠️ 部署文档含服务器敏感信息，严禁提交到公开仓库或外传。

## 🏗 技术架构（develop）

| 文档 | 内容 |
|---|---|
| [tech/PROJECT_STRUCTURE.md](tech/PROJECT_STRUCTURE.md) | 项目结构详解：四层架构、模块职责、数据流 |
| [tech/AGENT_ARCHITECTURE.md](tech/AGENT_ARCHITECTURE.md) | Agent 系统设计：运行时、工具、技能、长期记忆 |
| [tech/AGENT_MVP_GUIDE.md](tech/AGENT_MVP_GUIDE.md) | Agent 使用与配置：启动、LLM 配置、API 参考 |

## 📦 产品（product）

| 文档 | 内容 |
|---|---|
| [product/商业化升级路线图.md](product/商业化升级路线图.md) | **商业化总纲**：盈利模式、技术改造 P0-P2、合规清单、里程碑 |
| [product/COMMUNITY_DESIGN.md](product/COMMUNITY_DESIGN.md) | 社区广场功能设计 |
| [product/prd-ops-analytics/](product/prd-ops-analytics/) | 运营分析 PRD（埋点、周指标） |

## 📖 用户指南（support）

| 文档 | 内容 |
|---|---|
| [guide/使用教程.md](guide/使用教程.md) | 面向最终用户的完整使用教程 |

## 📣 市场增长（grow）

| 文档 | 内容 |
|---|---|
| [marketing/小红书宣传文案.md](marketing/小红书宣传文案.md) | 小红书推广文案 |
| [marketing/xhs/](marketing/xhs/) | 小红书投放素材（封面图、正文） |

## 🗄 归档（不再维护）

| 文档 | 说明 |
|---|---|
| [archive/SMART_FILL_GUIDE.md](archive/SMART_FILL_GUIDE.md) | 智能填表设计（该功能已下线） |
| [archive/PROJECT_FRAMEWORK.md](archive/PROJECT_FRAMEWORK.md) | 旧版框架说明（含已删除的 Playwright/扩展/PyInstaller 描述，已被 README 取代） |
| [archive/quick-start.txt](archive/quick-start.txt) | 桌面端快速上手（桌面端+浏览器插件形态已废弃，现为网页服务） |

---

## 维护约定

- **新增文档先归位**：按上表放入对应目录，并在本页登记；跨域文档优先拆分而非混杂
- **部署文档是唯一运维事实源**：服务器操作记录一律更新到 `deploy/部署文档.md`，不另开新文件
- **废弃文档进 archive/ 而非删除**：保留决策上下文；归档时在文首加一行「已废弃，原因：…」
- **个人材料不入 docs/**：简历、投递记录等放仓库根 `personal/`（已 gitignore）
