# dep-switch

多个 Maven 项目存在依赖链（例如 prc 依赖 ods，ods 依赖 common）时，切换需求要逐个项目切分支、`mvn clean install`，最后才能启动服务。dep-switch 把这套流程变成一条命令（命令名是 `ds`）：

```
ds use 需求A
```

它会按依赖顺序切分支、构建上游项目，最后启动目标项目。

## 环境要求

- Python 3.8 或更高版本
- Git
- 各项目自己的构建工具（例如 Maven）

它们都需要在 PATH 里。工具本身是一个只用标准库的 Python 文件，不需要 `pip install`，Windows（cmd）和 Linux 都能用。

> 这是 Python 实现，在 `python` 分支上；`main` 分支是功能相同的 Java 实现。两者的配置文件格式相同。

## 安装

### Windows（cmd）

不需要编译。把项目放到任意目录（例如 `D:\tools\dep-switch`），通过 `D:\tools\dep-switch\bin\ds.cmd` 调用；把 `D:\tools\dep-switch\bin` 加进系统环境变量 PATH 后可以直接输入 `ds`。

`ds.cmd` 用 `python` 这个命令启动。如果工作机上只有 `py` 启动器，把 `bin\ds.cmd` 里的 `python` 改成 `py -3`。

### Linux

```
ln -s ~/code/dep-switch/bin/ds ~/.local/bin/ds
```

### 运行自带的测试

```
cd /d D:\tools\dep-switch
python -m unittest discover -s tests
```

测试会在临时目录里建几个 git 仓库来验证切换流程，不会碰你的项目和配置。装了 pytest 的话也可以用 `python -m pytest`。

## 快速开始

配置可以直接手写，不必一条条敲命令：

```
ds edit
```

它用 `$EDITOR`（Windows 上是记事本）打开配置文件。文件不存在时会先写入一份示例配置（内容见 [配置文件](#配置文件) 一节），并在终端打印各字段的含义；把示例里的项目路径、分支和需求改成自己的即可。保存退出后会自动校验，格式有错会指出行号。

需求里没写分支的项目会使用该项目的默认分支。然后一键切换：

```
ds use 40863
```

## 命令

| 命令 | 作用 |
|---|---|
| `edit` | 打开配置文件手动编辑，退出后自动校验 |
| `list` | 查看全部项目和需求，以及配置文件的位置 |
| `use <需求> [选项]` | 切分支、构建依赖、启动目标项目 |
| `help` | 显示用法 |

项目和需求的增删改都在配置文件里直接完成。

`use` 的选项：

| 选项 | 含义 |
|---|---|
| `--target 项目` | 临时指定启动项目，覆盖需求里的设置 |
| `--no-run` | 只切分支和构建，不启动 |

## use 的执行规则

1. **确定范围**：目标项目加上它的全部上游依赖，按“被依赖的在前”排序。
2. **整体检查**：以下任一情况出现就中止，并且不会切换任何项目。
   - 某个项目需要切分支，但有未提交改动（未跟踪的新文件也算）
   - 目标分支在本地和远程跟踪分支里都找不到
   - 项目目录不是 git 仓库
   - 项目既没有在需求里指定分支，也没有默认分支
3. **逐个处理上游项目**：切到目标分支，然后构建。每次都会重新构建全部上游项目，工具不记录上次构建的状态，所以手动切过分支或手动 `mvn install` 过也不会影响结果。
4. **启动目标项目**：切到目标分支后执行启动命令，目标项目本身不执行构建命令。

构建失败时立即中止，不会启动目标项目。

## 配置文件

| 系统 | 位置 |
|---|---|
| Windows | `%USERPROFILE%\.dep-switch\config.json` |
| Linux | `~/.dep-switch/config.json` |

设置环境变量 `DEP_SWITCH_HOME` 可以把这个目录换到别处。用 `ds edit` 打开这个文件，或者直接用编辑器改。首次 `ds edit` 写入的示例如下：

```json
{
    "projects": {
        "ui": {
            "path": "D:/code/ocp/ocp-clm-web-ui-app",
            "defaultBranch": "master",
            "deps": []
        },
        "common": {
            "path": "D:/code/ocp/ocp-clm-wb-common-data-model",
            "defaultBranch": "main",
            "deps": []
        },
        "ods": {
            "path": "D:/code/ocp-clm-ods-prc-api",
            "defaultBranch": "master",
            "deps": [
                "common"
            ]
        },
        "prc": {
            "path": "D:/code/ocp-clm-web-prc-api",
            "defaultBranch": "master",
            "deps": [
                "ods"
            ]
        },
        "exp": {
            "path": "D:/code/ocp-clm-web-exp-api",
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
| `projects.<项目>.path` | 项目的 git 仓库目录，必填 |
| `projects.<项目>.defaultBranch` | 需求没有给这个项目指定分支时使用的分支 |
| `projects.<项目>.deps` | 直接依赖的项目，没有就写 `[]` 或不写 |
| `projects.<项目>.build` | 构建命令，可不写，默认 `mvn clean install -DskipTests` |
| `projects.<项目>.run` | 启动命令，可不写，默认 `mvn spring-boot:run` |
| `reqs.<需求>.target` | 这个需求要启动的项目 |
| `reqs.<需求>.branches` | 这个需求里各项目用的分支，没写的项目用它的默认分支 |

手改时注意：

- Windows 路径写成 `D:/code/common` 或 `D:\\code\\common`，单个 `\` 会报错。
- 文件编码必须是 UTF-8，带不带 BOM 都可以。
- 不能有注释，最后一项后面不能有多余的逗号。
- `deps` 和 `branches` 里的项目名必须在 `projects` 里存在。
- `ds edit` 退出时会自动校验；手动改完也可以执行 `ds list` 检查，格式有问题会提示出错的行号。

## 注意事项

- 项目已经在目标分支上且有未提交改动时不会中止，会带着这些改动照常构建。
- 工具不会执行 `git pull` 或 `git fetch`，只切到本地已有的分支，或已经 fetch 下来的远程分支。
- 默认构建命令带 `-DskipTests`，需要跑测试的项目在配置里给该项目的 `build` 单独设置。
- 按 Ctrl+C 时，工具会等正在运行的构建或服务自己退出后再结束；在 Windows 上 cmd 可能会询问“终止批处理操作吗 (Y/N)”，输入 Y 即可。
