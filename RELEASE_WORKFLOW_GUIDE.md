# 三分支构建与 Release 发布流程

> 仓库：`xxcccccccdswvbna/esp32-wroom-32e-2`
> 适用分支：`main`、`workbuuy`、`esp-idf`

## 1. 三个分支独立发布

| 分支 | 框架定位 | Release 类型 | Tag 命名 |
|---|---|---|---|
| `main` | Arduino 正式主线 | 正式版 | `main-v<运行编号>-<北京时间>` |
| `workbuuy` | Arduino 独立稳定线 | 稳定版 | `workbuuy-v<运行编号>-<北京时间>` |
| `esp-idf` | ESP-IDF 独立测试线 | GitHub Pre-release | `esp-idf-v<运行编号>-<北京时间>` |

每个分支的工作流只监听本分支。Tag 带分支前缀，不会因三个分支的 GitHub Actions run number 相同而冲突。ESP-IDF 预发布版使用 GitHub 的 Pre-release 标记，不会覆盖 main 正式版。

## 2. 三阶段构建流程

1. **prepare（准备）**：读取 `devices.yaml`，运行 `generate.py --emit-matrix` 生成板型矩阵，生成发布说明，并检查矩阵非空。
2. **build（编译）**：按板型分别生成配置、注入北京时间、运行中文实体身份补丁、编译固件、检查固件文件非空并上传 Artifact。
3. **release（发布）**：只有 prepare 和所有板型 build 全部成功才执行；下载全部固件，生成带分支、Commit、构建编号、北京时间的发布说明，再创建对应分支的 Release。

任意一个板型编译失败，Release 阶段不会运行。

## 3. 哪些改动会触发自动构建

Push 自动构建只监听对应分支，并采用 `paths-ignore`：

- 只修改 `.md` / `.MD` 文档、README、说明性 Markdown：**不构建**。
- 只修改 `docs/` 下的文档：**不构建**。
- 只修改 `.github/workflows/` 工作流配置：**不自动构建**，避免调整工作流本身时误触发固件构建。
- 修改其他文件（例如生成脚本、设备 YAML、Jinja 模板、C++ 组件、Python 补丁脚本）：触发对应分支构建。

注意：一个提交如果同时修改 Markdown 和固件源码，仍会构建，因为其中有非忽略文件变化。

## 4. 手动构建

三个分支均保留 `workflow_dispatch`。在 GitHub Actions 页面选择 `Build and Release`，并在分支选择器中明确选择要构建的分支：

- 选择 `main`：发布 main 正式版。
- 选择 `workbuuy`：发布 workbuuy 稳定版。
- 选择 `esp-idf`：发布 ESP-IDF 预发布版。

手动运行会执行完整的 prepare → build → release 流程；它不是“只编译不发布”的模式。

## 5. Release 内容和固件

每次 Release 记录：
- 分支名称；
- 完整 Commit SHA；
- Actions 构建编号；
- 北京时间（UTC+8）；
- 由 `devices.yaml` 生成的板型、设备名、Mesh 地址及用途；
- 本次构建成功生成的固件附件。

`.bin` 用于设备 OTA；`.factory.bin` 仅在 ESPHome 本次实际生成时附带，用于首次 USB/串口烧录。不同设备名对应的固件不能混刷。

## 6. 安全边界

- 三个分支的源码和发布相互独立，不会自动合并。
- Release Tag 采用分支前缀，不覆盖其他分支的 Tag。
- `esp-idf` 只标记为预发布版；`main` 与 `workbuuy` 发布为非预发布版。
- 仅修改说明文档或工作流文件不会触发 push 构建。
- 本说明只描述自动化流程，不代表某次固件已通过实机验证。
