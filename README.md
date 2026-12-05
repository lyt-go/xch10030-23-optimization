# 文物修复保护档案系统

文物修复师、检测分析师和保护规划师共同管理可移动文物的检测评估、修复方案和预防性保护记录，核验修复效果后按年度汇总保护成果报告。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 文物登记 | `artifact_register` | 藏品档案 | 藏品编号、藏品名称、年代 |
| 病害评估 | `damage_assess` | 评估记录 | 关联藏品、病害类型、病害程度 |
| 材料分析 | `material_analysis` | 分析报告 | 分析样品、分析方法、成分结果 |
| 修复方案 | `restore_plan` | 方案文档 | 关联藏品、修复目标、修复工艺 |
| 修复实施 | `restore_process` | 实施记录 | 关联方案、操作步骤、使用材料 |
| 修复验收 | `restore_accept` | 验收记录 | 关联方案、验收项目、验收标准 |
| 环境监控 | `env_monitor` | 环境记录 | 监测区域、温度、湿度 |
| 虫霉防治 | `pest_control` | 防治记录 | 监测区域、虫害种类、霉变程度 |
| 展览筹划 | `exhibit_plan` | 展览项目 | 展览名称、展览主题、借展文物 |
| 外借管理 | `loan_out` | 借展档案 | 藏品编号、借用单位、借展项目 |
| 运输记录 | `transport_record` | 运输档案 | 运输任务、文物清单、运输方式 |
| 保险管理 | `insurance_policy` | 保单档案 | 关联文物、保险公司、保险金额 |
| 数字化项目 | `digitize_project` | 采集任务 | 关联藏品、采集方式、分辨率 |
| 技艺培训 | `skill_training` | 培训记录 | 培训主题、培训对象、培训讲师 |
| 学术成果 | `research_pub` | 研究成果 | 成果标题、研究领域、作者 |
| 年度报告 | `annual_report` | 保护年报 | 报告年份、保护项目、完成数量 |
| 设备校准 | `equipment_calib` | 计量档案 | 设备名称、设备型号、校准参数 |
| 标准管理 | `standard_reg` | 标准文献 | 标准编号、标准名称、发布机构 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 修复实施中断恢复（工序恢复凭据）

修复实施影像上传中断后重开时，修复师可在「工序恢复」页面（`/recovery`）继续补齐前后影像，
并拿到与实际完成工序一致的恢复凭据。领域逻辑集中在
`backend/app/services/restore_recovery.py`，路由为 `backend/app/routers/recovery.py`。

凭据与不变量：

- **前图原案回查**：第一次上传即收件的前图记录影像引用、采集时间与批次；馆外复核员依前图
  实测后签收测量凭据（`MRC-{工序号}`），真实测量续验持续有效。
- **后图多来源逐笔收件**：同一工序的后图区分「原时候相机文件」与「现场重拍」两个来源，
  各发独立收件凭据（`RC-{工序号}-{序号}`）；传输中可登记，复核员重试原读数请求到达后转为
  已收件，已收件影像均可核对。同一来源、同一影像不得重复收件。
- **复核不指定采用**：复核员只给出「满足/不满足本次工序取证要求」的结论，不指定采用哪张。
- **唯一生效与唯一完工**：续验（继续原验收申请）按「原时候相机文件优先、其次现场重拍」的
  确定规则只采纳一张合格后图，发唯一生效收件凭据并登记一次完工凭据（`CMP-{工序号}`）；
  未采纳影像保留出处与采集时间，仅留存核对，不会被同时签作完成证明。重复续验幂等返回原凭据。
- **验收核对**：`restore_accept` 的「通过验收」按关联工序的恢复凭据核对，凭据未齐不予通过，
  通过后回填完工/测量/采纳凭据号；同一笔验收申请重复通过被拒，保证一次有效完工。

恢复接口（前缀 `/api/restore`）：

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/recoveries` | 列出所有恢复中工序及凭据状态 |
| GET | `/recoveries/{entry_id}` | 按原案回查单个工序全部凭据 |
| POST | `/recoveries/{entry_id}/open` | 重开建立恢复凭据并登记前图 |
| POST | `/recoveries/{entry_id}/front-measurement` | 馆外前图实测签收 |
| POST | `/recoveries/{entry_id}/back-intake` | 登记后图收件凭据（可标记传输中） |
| POST | `/recoveries/{entry_id}/back-retry` | 重试原读数请求，传输中转已收件 |
| POST | `/recoveries/{entry_id}/back-review` | 复核取证是否合格（不指定采用） |
| POST | `/recoveries/{entry_id}/continue-acceptance` | 继续原验收申请，唯一生效+一次完工 |

验证脚本（均使用独立临时库，不影响运行数据）：

```bash
cd backend
.venv/bin/python -I scripts/test_restore_recovery.py  # 15 个领域用例
.venv/bin/python -I scripts/smoke_http.py             # 真实 HTTP 端到端冒烟
.venv/bin/python -I scripts/demo_scenario.py          # 种子 ACC-6 全场景演示
```
