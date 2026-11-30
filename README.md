# 岩土工程勘察数据管理系统

岩土工程师、钻探技师和试验员共同管理勘察钻孔数据，记录岩土样品试验结果，核验地层分层后按勘察规范编制报告。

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
| 项目登记 | `project_register` | 勘察项目 | 项目编号、项目名称、工程地点 |
| 钻孔记录 | `borehole_record` | 钻孔档案 | 钻孔编号、所属项目、钻孔深度 |
| 地层划分 | `stratum_layer` | 地层记录 | 所属钻孔、层序编号、层底深度 |
| 土样采集 | `soil_sample` | 土样档案 | 样品编号、取样钻孔、取样深度 |
| 室内试验 | `lab_test` | 试验记录 | 试验编号、样品编号、试验项目 |
| 原位测试 | `in_situ_test` | 测试记录 | 测试编号、测试钻孔、测试类型 |
| 岩样鉴定 | `rock_sample` | 岩样档案 | 岩样编号、取样钻孔、岩石名称 |
| 水文观测 | `groundwater_obs` | 水文记录 | 钻孔编号、初见水位、稳定水位 |
| 钻探日志 | `drilling_log` | 钻探记录 | 钻孔编号、钻进回次、进尺深度 |
| 测绘布点 | `survey_point` | 测点档案 | 测点编号、所属项目、坐标X |
| 剖面图编绘 | `profile_section` | 剖面资料 | 剖面编号、所属项目、剖面起点 |
| 承载力分析 | `bearing_capacity` | 分析结果 | 分析对象、持力层深度、承载力特征值 |
| 物探测试 | `seismic_survey` | 物探数据 | 测线编号、测试方法、测线长度 |
| 参数统计 | `parameter_stat` | 统计成果 | 统计范围、参数名称、样本数量 |
| 勘察报告 | `survey_report` | 报告编制 | 报告编号、所属项目、报告章节 |
| 质量审查 | `quality_check` | 审查记录 | 审查对象、审查类型、审查标准 |
| 仪器标定 | `equipment_calib` | 标定记录 | 仪器名称、仪器编号、标定日期、登记时刻、停用时间 |
| 仪器使用核验回执 | `verification_receipt` | 核验回执 | 回执编号、测试编号、仪器编号、实测时刻、测量值、证书记录、停用记录、核验结论 |
| 数据归档 | `data_archive` | 归档档案 | 归档对象、归档类型、数据量 |

## 仪器使用核验回执

原位测试操作人提交「记录数据」时，系统按本次真实读数自动生成核验回执，规则如下：

- **证书只认本仪器编号**：按「仪器编号」精确匹配标定记录，编号相近的设备（如 E-4 与 E-40）不得互借有效期；读数时刻必须落在标定日期与有效期至之间。
- **停用即冻结新开测试**：仪器标定记录一旦执行「停用设备」即持久化停用时间；停用后该仪器不能登记或开始新的原位测试（T-19 在 10:01 新开被拦截）。
- **在途测试不凭迟到证书转正**：测试开测之后才补登进系统的证书（按「登记时刻」与「开测时刻」比较）对该次读数没有溯及力；已开测仪器被停用的，读数回执结论为「不予交付」，测试维持「已测试」，不会直接变成「已记录」。
- **回执留痕且不可改写**：回执持久保存实测日期/时刻、测量值、证书依据快照与停用记录，并给出原读数与待核证书的回查入口；回执不接受手工登记和任何动作，后录证书只影响之后的新回执，不能改写已生效回执。重启服务后重新打开测试，仍回查实际引用的那一张证书。
- 回执状态：`已交付`（读数写入测试结果、测试转为已记录）/ `不予交付`（原读数仅在回执留痕，等待人工补核）。

### 时间线验证

`backend/tests/` 提供规则测试与端到端时间线（T-17 证书不被后录证书改写、T-18 停用冲突、T-19 新开拦截等）。HTTP 端到端测试另需测试依赖 `requirements-test.txt`（httpx）：

```bash
cd backend
.venv/bin/pip install -r requirements-test.txt   # 仅 tests/ 下的 HTTP 用例需要
.venv/bin/python -I tests/test_verification_flow.py   # 领域规则（8 项）
.venv/bin/python -I tests/test_timeline_api.py        # HTTP 端到端时间线
.venv/bin/python -I tests/test_generic_regression.py  # 通用资源骨架回归
```

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
