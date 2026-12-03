# dep-switch

多个 Maven 项目存在依赖链（例如 prc 依赖 ods，ods 依赖 common）时，切换需求要逐个项目切分支、`mvn clean install`，最后才能启动服务。dep-switch 把这套流程变成一条命令：

```
dep-switch use 需求A
```

它会按依赖顺序切分支、构建上游项目，最后启动目标项目。

## 环境要求

- JDK 8 或更高版本
- Maven
- Git

三者都需要在 PATH 里。工具本身没有第三方依赖，Windows（cmd）和 Linux 都能用。

## 安装

### Windows（cmd）

```
cd /d D:\tools\dep-switch
mvn package
```

生成 `target\dep-switch.jar`，同时会运行自带的测试。之后通过 `D:\tools\dep-switch\bin\dep-switch.cmd` 调用；把 `D:\tools\dep-switch\bin` 加进系统环境变量 PATH 后可以直接输入 `dep-switch`。

### Linux

```
cd ~/code/dep-switch
mvn package
ln -s ~/code/dep-switch/bin/dep-switch ~/.local/bin/dep-switch
```

如果只想打包、不跑测试，用 `mvn package -DskipTests`。

## 快速开始

先登记项目和它们的依赖关系：

```
dep-switch project set common --path D:\code\common --default-branch develop
dep-switch project set ods --path D:\code\ods --default-branch develop --deps common
dep-switch project set prc --path D:\code\prc --default-branch develop --deps ods
```

再登记需求，说明启动哪个项目、各项目用哪个分支：

```
dep-switch req set 需求A --target prc --branch common=feature/a --branch ods=feature/a --branch prc=feature/a
```

需求里没写分支的项目会使用该项目的默认分支。然后一键切换：

```
dep-switch use 需求A
```

## 命令

| 命令 | 作用 |
|---|---|
| `project set <项目> [选项]` | 新增或修改项目 |
| `project rm <项目>` | 删除项目，同时清理其他项目和需求里对它的引用 |
| `req set <需求> [选项]` | 新增或修改需求 |
| `req rm <需求>` | 删除需求 |
| `list` | 查看全部项目和需求，以及配置文件的位置 |
| `use <需求> [选项]` | 切分支、构建依赖、启动目标项目 |
| `help` | 显示用法 |

`project set` 的选项：

| 选项 | 含义 |
|---|---|
| `--path 目录` | 项目的 git 仓库目录，新增项目时必填 |
| `--deps 项目1,项目2` | 直接依赖的项目，逗号分隔 |
| `--default-branch 分支` | 需求没有给这个项目指定分支时使用的分支 |
| `--build "命令"` | 构建命令，默认 `mvn clean install -DskipTests` |
| `--run "命令"` | 启动命令，默认 `mvn spring-boot:run` |

`req set` 的选项：

| 选项 | 含义 |
|---|---|
| `--target 项目` | 要启动的项目 |
| `--branch 项目=分支` | 指定某个项目的分支，可以写多次 |

`set` 命令只改写出现的选项，其他设置保持不变。选项值传 `""` 表示清空，`--branch 项目=` 表示删除该项目的分支设置。

`use` 的选项：

| 选项 | 含义 |
|---|---|
| `--target 项目` | 临时指定启动项目，覆盖需求里的设置 |
| `--no-run` | 只切分支和构建，不启动 |
| `--force` | 忽略“无变化则跳过”的判断，全部重新构建 |

## use 的执行规则

1. **确定范围**：目标项目加上它的全部上游依赖，按“被依赖的在前”排序。
2. **整体检查**：以下任一情况出现就中止，并且不会切换任何项目。
   - 某个项目需要切分支，但有未提交改动（未跟踪的新文件也算）
   - 目标分支在本地和远程跟踪分支里都找不到
   - 项目目录不是 git 仓库
   - 项目既没有在需求里指定分支，也没有默认分支
3. **逐个处理上游项目**：切到目标分支，然后构建。项目的当前提交、构建命令和上游都与上次成功构建时相同则跳过构建；上游重新构建后，下游也会重新构建。
4. **启动目标项目**：切到目标分支后执行启动命令，目标项目本身不执行构建命令。

构建失败时立即中止，不会启动目标项目。

## 配置文件

| 系统 | 位置 |
|---|---|
| Windows | `%USERPROFILE%\.dep-switch\config.json` |
| Linux | `~/.dep-switch/config.json` |

设置环境变量 `DEP_SWITCH_HOME` 可以把这个目录换到别处。配置文件可以直接手改：

```json
{
  "projects": {
    "common": {
      "path": "D:/code/common",
      "defaultBranch": "develop"
    },
    "ods": {
      "path": "D:/code/ods",
      "defaultBranch": "develop",
      "deps": ["common"]
    },
    "prc": {
      "path": "D:/code/prc",
      "defaultBranch": "develop",
      "deps": ["ods"],
      "run": "mvn spring-boot:run"
    }
  },
  "reqs": {
    "需求A": {
      "target": "prc",
      "branches": {
        "common": "feature/a",
        "ods": "feature/a",
        "prc": "feature/a"
      }
    }
  }
}
```

手改时注意：

- Windows 路径写成 `D:/code/common` 或 `D:\\code\\common`，单个 `\` 会报错。
- 文件编码必须是 UTF-8，带不带 BOM 都可以。
- 不能有注释，最后一项后面不能有多余的逗号。
- `deps` 和 `branches` 里的项目名必须在 `projects` 里存在。
- 改完执行 `dep-switch list` 检查，格式有问题会提示出错的行号。

同目录下的 `state.json` 记录每个项目上次成功构建的状态，不需要手改。删掉它等于下次全部重新构建。

## 注意事项

- 跳过构建只依据工具自己的记录。绕开工具手动 `mvn install` 过别的分支后，下次请加 `--force`。
- 项目已经在目标分支上且有未提交改动时不会中止，而是每次都重新构建该项目和它的下游。
- 工具不会执行 `git pull` 或 `git fetch`，只切到本地已有的分支，或已经 fetch 下来的远程分支。
- 默认构建命令带 `-DskipTests`，需要跑测试的项目用 `--build` 单独设置。
- 在 Windows 上按 Ctrl+C 停止服务时，cmd 可能会询问“终止批处理操作吗 (Y/N)”，输入 Y 即可。
