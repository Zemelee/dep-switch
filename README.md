# dep-switch

`ds`：一条命令按依赖顺序切换多个项目的分支、构建上游依赖，最后启动目标项目。

## 安装（Windows）

需要 Python 3.8+、Git 和 Maven，均加入 PATH；无需编译或 `pip install`

将工具放到例如 `C:\tools\dep-switch`，把其中的 `bin` 目录加入 PATH，即可使用 `ds`

## 使用

1. 执行 `ds config`，输出配置文件完整路径；不存在时自动写入下方示例，不覆盖已有配置。
2. 在 VS Code 终端中 Ctrl+点击路径，修改项目和需求，保存后执行 `ds list` 检查格式、查看配置。
3. 执行 `ds use 40863`，切换到该需求并启动目标项目。

| 命令 | 作用 |
|---|---|
| `ds config` | 获取配置文件路径 |
| `ds list` | 查看项目、需求与配置路径 |
| `ds use <需求>` | 切分支、构建依赖（默认运行测试）、启动目标 |
| `ds use <需求> --skip-tests` | 默认 Maven 构建追加 `-DskipTests`；自定义 `build` 不变 |
| `ds use <需求> --pull` | 各项目切分支后拉取代码，再构建依赖、启动目标 |
| `ds use <需求> --no-run` | 只切分支、构建依赖，不启动 |
| `ds use <需求> --target <项目>` | 临时更换目标项目 |
| `ds help` | 查看命令及配置字段说明 |

## 配置示例

默认位置：`%USERPROFILE%\.dep-switch\config.json`，可用环境变量 `DEP_SWITCH_HOME` 更换目录。项目和需求的增删改都直接编辑此文件。

```json
{
    "projects": {
        "ui": {
            "path": "C:/code/ocp/ocp-clm-web-ui-app",
            "defaultBranch": "master",
            "deps": []
        },
        "common": {
            "path": "C:/code/ocp/ocp-clm-wb-common-data-model",
            "defaultBranch": "main",
            "deps": []
        },
        "ods": {
            "path": "C:/code/ocp-clm-ods-prc-api",
            "defaultBranch": "master",
            "deps": [
                "common"
            ]
        },
        "prc": {
            "path": "C:/code/ocp-clm-web-prc-api",
            "defaultBranch": "master",
            "deps": [
                "ods"
            ]
        },
        "exp": {
            "path": "C:/code/ocp-clm-web-exp-api",
            "defaultBranch": "master",
            "deps": [
                "prc"
            ]
        }
    },
    "reqs": {
        "40863": {
            "target": "prc",
            "branches": {
                "common": "feature/sprint47-40863",
                "ods": "feature/sprint47-40863",
                "prc": "feature/sprint47-40863"
            }
        },
        "OCP-34215": {
            "target": "exp",
            "branches": {
                "common": "main",
                "exp": "feature/sprint45-34215"
            }
        }
    }
}
```

| 字段 | 含义 |
|---|---|
| `projects.<项目>.path` | Git 仓库路径，必填 |
| `projects.<项目>.defaultBranch` | 需求未指定分支时使用的默认分支 |
| `projects.<项目>.deps` | 直接依赖的项目，无依赖可省略 |
| `projects.<项目>.build` | 默认 `mvn clean install`（运行测试），可自定义 |
| `projects.<项目>.run` | 默认 `mvn spring-boot:run`，可自定义 |
| `reqs.<需求>.target` | 要启动的项目 |
| `reqs.<需求>.branches` | 每个项目独立指定分支，未写的使用默认分支 |

JSON 使用 UTF-8，不能写注释或末尾逗号；Windows 路径用 `/` 或 `\\`。`deps`、`target`、`branches` 引用的项目须在 `projects` 中存在。

## 执行规则

- 只处理目标及其上游依赖；每次重新构建全部上游，目标只执行启动命令，构建失败立即中止。
- 切换前整体检查：仓库、分支不存在或需要切分支但有未提交改动（含新文件），均中止；未加 `--pull` 且已在目标分支时允许带改动构建。
- 默认不 `fetch` / `pull`；加 `--pull` 后，对目标及其上游逐个执行 `git pull --ff-only`（已在目标分支也拉取），要求工作区干净且分支有 upstream。分叉或拉取失败立即停止，不自动合并、变基或 stash；中途失败不回滚已完成的操作。
- `--pull` 可与 `--no-run`、`--target` 组合；远程新分支尚未 fetch 到本地时，仍需先自行 `git fetch`。
